import json
import re
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
OBS = ROOT / "observability"
REQUIRED_ALERTS = {
    "ApiDown",
    "DatabaseDown",
    "HighErrorRate",
    "SlowResponses",
    "AppContainerMissing",
    "ContainerRestarted",
    "ContainerMemoryHigh",
    "DiskAlmostFull",
}
DEFENSE_SCENARIOS = (
    "Остановка БД",
    "Неверная конфигурация",
    "Диск заполнен",
    "Перезапуск контейнера",
    "Превышение лимита памяти",
    "Ошибка новой версии",
    "Нарушение прав доступа",
    "Недоступный порт",
    "Ошибка проверки сервиса",
    "Утечка секрета в журнал",
)


def _load(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


COMPOSE = _load(OBS / "compose.yml")
SERVICES = COMPOSE["services"]
PROMETHEUS = _load(OBS / "prometheus" / "prometheus.yml")
ALERT_GROUPS = _load(OBS / "prometheus" / "alerts.yml")["groups"]
ALERTS = [rule for group in ALERT_GROUPS for rule in group["rules"]]
DASHBOARD = json.loads((OBS / "grafana" / "dashboards" / "library.json").read_text("utf-8"))
RUNBOOK = (ROOT / "docs" / "RUNBOOK.md").read_text(encoding="utf-8")
APP_METRICS = (ROOT / "app" / "metrics.py").read_text(encoding="utf-8")
ALL_EXPRESSIONS = " ".join(
    [rule["expr"] for rule in ALERTS]
    + [target["expr"] for panel in DASHBOARD["panels"] for target in panel["targets"]]
)


def test_every_image_is_pinned_to_a_version():
    for name, service in SERVICES.items():
        image = service["image"]
        assert ":" in image, name
        assert not image.endswith(":latest"), name


def test_every_service_has_limits_and_restarts_itself():
    for name, service in SERVICES.items():
        assert service["restart"] == "unless-stopped", name
        assert service["mem_limit"], name
        assert service["cpus"], name


def test_only_grafana_and_prometheus_are_published_and_only_on_the_admin_address():
    for name, service in SERVICES.items():
        ports = service.get("ports", [])
        if name in ("grafana", "prometheus"):
            assert len(ports) == 1, name
            assert ports[0].startswith("${MONITORING_BIND"), name
        else:
            assert not ports, name


def test_prometheus_reaches_the_application_through_its_network():
    assert COMPOSE["networks"]["app"]["external"] is True
    assert "app" in SERVICES["prometheus"]["networks"]
    assert "app" not in SERVICES["grafana"]["networks"]
    assert "${APP_NETWORK" in COMPOSE["networks"]["app"]["name"]


def test_grafana_password_comes_from_environment_and_signup_is_closed():
    environment = SERVICES["grafana"]["environment"]
    assert environment["GF_SECURITY_ADMIN_PASSWORD"].startswith("${GRAFANA_ADMIN_PASSWORD")
    assert environment["GF_USERS_ALLOW_SIGN_UP"] == "false"
    for path in OBS.rglob("*"):
        if path.is_file():
            text = path.read_text(encoding="utf-8")
            assert not re.search(r"admin_password\s*[:=]\s*[A-Za-z0-9]", text, re.IGNORECASE), path


def test_compose_variables_are_provided_by_the_ansible_template():
    compose_text = (OBS / "compose.yml").read_text(encoding="utf-8")
    template = (ROOT / "ansible/roles/monitoring/templates/monitoring.env.j2").read_text("utf-8")
    for variable in set(re.findall(r"\$\{(\w+)", compose_text)):
        assert re.search(rf"^{variable}=", template, re.MULTILINE), variable


def test_prometheus_collects_application_host_and_containers():
    jobs = {job["job_name"]: job for job in PROMETHEUS["scrape_configs"]}
    assert {"library-api", "node", "cadvisor"} <= set(jobs)
    assert jobs["library-api"]["metrics_path"] == "/metrics"
    assert jobs["library-api"]["static_configs"][0]["targets"] == ["api:8000"]
    for rule_file in PROMETHEUS["rule_files"]:
        assert (OBS / "prometheus" / rule_file).is_file(), rule_file


def test_alert_rules_are_complete_and_documented():
    names = {rule["alert"] for rule in ALERTS}
    assert REQUIRED_ALERTS <= names
    assert len(names) == len(ALERTS)
    for rule in ALERTS:
        assert rule["labels"]["severity"] in ("warning", "critical"), rule["alert"]
        assert rule["labels"]["component"], rule["alert"]
        assert rule["annotations"]["summary"], rule["alert"]
        anchor = rule["annotations"]["runbook"].split("#")[1]
        assert anchor == rule["alert"].lower(), rule["alert"]
        assert f"## {rule['alert']}" in RUNBOOK, rule["alert"]


def test_every_alert_rule_group_is_covered_by_rule_tests():
    tests = _load(OBS / "prometheus" / "alerts_test.yml")["tests"]
    tested = {case["alertname"] for test in tests for case in test["alert_rule_test"]}
    assert {"ApiDown", "DatabaseDown", "HighErrorRate", "DiskAlmostFull"} <= tested


def test_metrics_used_by_rules_and_dashboard_are_defined_by_the_application():
    defined = set(re.findall(r'"(library_[a-z_]+)"', APP_METRICS))
    names = re.findall(r"library_\w+", ALL_EXPRESSIONS)
    used = {re.sub(r"_(bucket|count|sum)$", "", name) for name in names}
    assert used
    assert used <= defined, used - defined


def test_dashboard_covers_availability_load_errors_time_resources_and_domain():
    for expression in (
        'up{job="library-api"}',
        "library_database_up",
        "library_http_requests_total",
        'status=~"5.."',
        "library_http_request_duration_seconds_bucket",
        "node_cpu_seconds_total",
        "node_memory_MemAvailable_bytes",
        "node_filesystem_avail_bytes",
        "container_memory_working_set_bytes",
        "container_start_time_seconds",
        "library_loan_operations_total",
    ):
        assert expression in ALL_EXPRESSIONS, expression


def test_dashboard_uses_the_provisioned_datasource():
    datasource = _load(OBS / "grafana" / "provisioning" / "datasources" / "prometheus.yml")
    uid = datasource["datasources"][0]["uid"]
    assert DASHBOARD["uid"]
    for panel in DASHBOARD["panels"]:
        assert panel["datasource"]["uid"] == uid, panel["title"]
        assert panel["targets"], panel["title"]
    provider = _load(OBS / "grafana" / "provisioning" / "dashboards" / "dashboards.yml")
    assert provider["providers"][0]["options"]["path"] == "/etc/grafana/dashboards"


def test_ansible_copies_exactly_the_files_that_exist_in_the_repository():
    common = _load(ROOT / "ansible" / "group_vars" / "all.yml")
    for path in common["monitoring_files"]:
        assert (OBS / path).is_file(), path
    assert "prometheus/alerts_test.yml" not in common["monitoring_files"]
    assert common["grafana_admin_password"] == "{{ vault_grafana_admin_password }}"


def test_runbook_covers_every_defense_scenario_and_the_before_after_state():
    for scenario in DEFENSE_SCENARIOS:
        assert scenario in RUNBOOK, scenario
    assert "release_state.py" in RUNBOOK
