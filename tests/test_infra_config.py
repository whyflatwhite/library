"""Проверки инфраструктурного кода (Ansible): секреты, порты, права, повторяемость, защита."""

import json
import re
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
ANSIBLE = ROOT / "ansible"
ENVIRONMENTS = ("dev", "prod")
VAULT_HEADER = "$ANSIBLE_VAULT;1.1;AES256"
SECRET_KEY = re.compile(r"password|token|secret|private", re.IGNORECASE)
# Ключи задачи, которые не являются именем модуля
TASK_KEYWORDS = {
    "name",
    "when",
    "register",
    "loop",
    "become",
    "become_user",
    "delegate_to",
    "changed_when",
    "failed_when",
    "no_log",
    "notify",
    "until",
    "retries",
    "delay",
    "environment",
    "tags",
    "check_mode",
    "vars",
    "args",
}
FORBIDDEN_MODULES = {"shell", "ansible.builtin.shell", "raw", "ansible.builtin.raw"}


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _load(path: Path) -> Any:
    return yaml.safe_load(_read(path))


def _flatten(tasks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for task in tasks:
        for section in ("block", "rescue", "always"):
            result.extend(_flatten(task.get(section, [])))
        if "block" not in task:
            result.append(task)
    return result


def _module(task: dict[str, Any]) -> str:
    return next(key for key in task if key not in TASK_KEYWORDS)


def _args(task: dict[str, Any]) -> Any:
    return task[_module(task)]


def _role_tasks(role: str) -> list[dict[str, Any]]:
    return _flatten(_load(ANSIBLE / "roles" / role / "tasks" / "main.yml"))


ROLES = ("common", "docker", "users", "ssh", "firewall", "app", "monitoring", "check")
TASKS = [task for role in ROLES for task in _role_tasks(role)]
HANDLERS = _load(ANSIBLE / "roles" / "ssh" / "handlers" / "main.yml")
COMMON = _load(ANSIBLE / "group_vars" / "all.yml")
SETTINGS = {
    env: _load(ANSIBLE / "inventories" / env / "group_vars" / env / "main.yml")
    for env in ENVIRONMENTS
}
NODES = {
    env: _load(ANSIBLE / "inventories" / env / "host_vars" / f"library-{env}.yml")
    for env in ENVIRONMENTS
}
VARIABLE_FILES = [COMMON, *SETTINGS.values(), *NODES.values()]
WORKFLOW_TEXT = _read(ROOT / ".github" / "workflows" / "infra.yml")
WORKFLOW = yaml.safe_load(WORKFLOW_TEXT)
TRIGGERS = WORKFLOW.get("on", WORKFLOW.get(True))
JOBS = WORKFLOW["jobs"]
CODEOWNERS = _read(ROOT / ".github" / "CODEOWNERS")


def test_two_environments_have_separate_settings():
    for key in ("env_name", "app_env", "app_port", "log_level", "db_name"):
        assert SETTINGS["dev"][key] != SETTINGS["prod"][key], key
    for env in ENVIRONMENTS:
        hosts = _load(ANSIBLE / "inventories" / env / "hosts.yml")
        assert f"library-{env}" in hosts["all"]["children"][env]["hosts"]


def test_every_node_has_its_own_address():
    assert NODES["dev"]["ansible_host"] != NODES["prod"]["ansible_host"]
    for node in NODES.values():
        assert re.fullmatch(r"\d+\.\d+\.\d+\.\d+", node["ansible_host"])


def test_common_settings_do_not_contain_environment_values():
    for key in ("app_port", "app_env", "log_level", "db_name", "app_image_tag"):
        assert key not in COMMON, key


def test_secret_values_are_references_to_vault():
    for variables in VARIABLE_FILES:
        for key, value in variables.items():
            if SECRET_KEY.search(key):
                assert isinstance(value, str), key
                assert re.fullmatch(r"\{\{ vault_\w+ \}\}", value), key


def test_vault_files_are_encrypted():
    for path in ANSIBLE.glob("inventories/*/group_vars/*/vault.yml"):
        assert _read(path).startswith(VAULT_HEADER), path


def test_no_private_keys_or_tokens_in_infrastructure_files():
    for path in ANSIBLE.rglob("*"):
        if path.is_file() and path.name != "vault.yml":
            text = _read(path)
            assert "PRIVATE KEY" not in text, path
            assert not re.search(r"ghp_|github_pat_", text), path


def test_ssh_keys_are_public_and_exist_for_every_account():
    names = [user["name"] for user in COMMON["admin_users"]] + [COMMON["automation_user"]]
    for name in names:
        key = _read(ANSIBLE / "files" / "ssh" / f"{name}.pub").strip()
        assert re.match(r"(ssh-ed25519|ssh-rsa|ecdsa-sha2-\S+) \S+", key), name
        assert "\n" not in key, name


def test_ssh_is_hardened_and_checked_before_it_is_applied():
    template = _read(ANSIBLE / "roles" / "ssh" / "templates" / "10-hardening.conf.j2")
    assert "PermitRootLogin no" in template
    assert "PasswordAuthentication no" in template
    assert "AllowUsers" in template
    task = next(t for t in _role_tasks("ssh") if _module(t) == "ansible.builtin.template")
    assert "sshd -t" in _args(task)["validate"]
    assert task["notify"] == HANDLERS[0]["name"]


def test_firewall_denies_incoming_and_opens_only_needed_ports():
    rules = [_args(task) for task in _role_tasks("firewall")]
    assert any(r.get("default") == "deny" and r.get("direction") == "incoming" for r in rules)
    allowed = [r for r in rules if r.get("rule") == "allow"]
    assert {str(r["port"]) for r in allowed} == {
        "22",
        "{{ app_port }}",
        "{{ grafana_port }}",
        "{{ prometheus_port }}",
    }
    assert all(r["from_ip"] == "{{ admin_net }}" for r in allowed)
    assert rules[-1] == {"state": "enabled"}
    assert 5432 in COMMON["closed_ports"]


def test_no_shell_and_every_command_is_explained():
    for task in TASKS:
        module = _module(task)
        assert module not in FORBIDDEN_MODULES, task["name"]
        if module.endswith("command"):
            assert "changed_when" in task, task["name"]


def test_every_task_is_named_and_uses_full_module_names():
    for task in TASKS + HANDLERS:
        assert task.get("name"), task
        assert "." in _module(task), task["name"]


def test_versions_are_pinned():
    for settings in SETTINGS.values():
        assert re.fullmatch(r"sha-[0-9a-f]{7}", settings["app_image_tag"])
    assert ":" in COMMON["postgres_image"]
    assert not COMMON["postgres_image"].endswith(":latest")
    compose = _load(ROOT / "deploy" / "compose.staging.yml")
    assert compose["services"]["db"]["image"] == COMMON["postgres_image"]
    for task in TASKS:
        args = _args(task)
        assert not (isinstance(args, dict) and args.get("state") == "latest"), task["name"]


def test_tasks_with_secrets_hide_their_output():
    for task in TASKS:
        text = json.dumps(task, ensure_ascii=False)
        secrets = ("registry_token", "db_password", "app.env.j2", "grafana_admin_password")
        if any(word in text for word in secrets + ("monitoring.env.j2",)):
            assert task.get("no_log") is True, task["name"]


def test_service_user_cannot_log_in_and_has_no_sudo():
    users = [_args(t) for t in _role_tasks("users") if _module(t) == "ansible.builtin.user"]
    service = next(user for user in users if user["name"] == "{{ app_user }}")
    assert service["shell"] == "/usr/sbin/nologin"
    assert service["groups"] == "docker"
    assert service["password_lock"] is True
    assert COMMON["app_user"] not in COMMON["ssh_allowed_users"]


def test_settings_file_is_not_readable_by_others():
    templates = [_args(t) for t in _role_tasks("app") if _module(t) == "ansible.builtin.template"]
    args = next(template for template in templates if template["src"] == "app.env.j2")
    assert args["owner"] == "root"
    assert args["group"] == "{{ app_user }}"
    assert args["mode"] == "0640"
    assert "change_me" not in _read(ANSIBLE / "roles" / "app" / "templates" / "app.env.j2")


def test_node_gets_release_files_from_repository_and_never_builds_the_image():
    text = _read(ANSIBLE / "roles" / "app" / "tasks" / "main.yml")
    for path in ("scripts/deploy.sh", "scripts/smoke_test.py", "deploy/compose.staging.yml"):
        assert path in text, path
        assert (ROOT / path).is_file(), path
    assert "docker build" not in text
    assert "deploy.sh deploy {{ app_image_tag }}" in text
    assert "docker logout" in text


def test_playbook_applies_roles_in_a_safe_order():
    play = _load(ANSIBLE / "site.yml")[0]
    assert play["become"] is True
    roles = [role["role"] for role in play["roles"]]
    # ключи пользователей добавляются раньше, чем SSH запрещает пароли; проверка - в самом конце
    assert roles == list(ROLES)


def test_availability_is_checked_after_configuration():
    tasks = _role_tasks("check")
    text = json.dumps(tasks, ensure_ascii=False)
    assert "/health" in text
    assert "/version" in text
    assert "app_image_tag" in text
    waits = [_args(t) for t in tasks if _module(t) == "ansible.builtin.wait_for"]
    assert waits
    assert all(wait["state"] == "stopped" for wait in waits)
    assert all(task.get("delegate_to") == "localhost" for task in tasks)


def test_infrastructure_pipeline_validates_every_change():
    for trigger in ("pull_request", "push", "workflow_dispatch"):
        assert trigger in TRIGGERS, trigger
    run = " ".join(step.get("run", "") for step in JOBS["validate"]["steps"])
    assert "--syntax-check" in run
    assert "for env in dev prod" in run
    assert "continue-on-error" not in WORKFLOW_TEXT


def test_apply_is_manual_from_main_on_the_target_server_with_approval():
    job = JOBS["apply"]
    assert job["needs"] == ["validate"]
    assert "workflow_dispatch" in job["if"]
    assert "github.ref == 'refs/heads/main'" in job["if"]
    assert "self-hosted" in job["runs-on"]
    assert job["environment"] == "infrastructure"
    assert "secrets.ANSIBLE_VAULT_PASSWORD" in WORKFLOW_TEXT
    assert set(TRIGGERS["workflow_dispatch"]["inputs"]["mode"]["options"]) == {"check", "apply"}
    assert WORKFLOW["concurrency"]["cancel-in-progress"] is False


def test_critical_infrastructure_files_need_owner_approval():
    paths = {
        line.split()[0]
        for line in CODEOWNERS.splitlines()
        if line.strip() and not line.startswith("#")
    }
    required = {
        "/ansible/roles/",
        "/ansible/inventories/",
        "/ansible/group_vars/",
        "/ansible/files/",
        "/ansible/site.yml",
        "/ansible/ansible.cfg",
        "/.github/",
    }
    assert required <= paths


def test_ansible_config_keeps_host_key_checking_and_has_no_passwords():
    config = _read(ANSIBLE / "ansible.cfg")
    assert "pipelining = True" in config
    assert "StrictHostKeyChecking=no" not in config
    assert "host_key_checking" not in config
    assert "password" not in config.lower()
