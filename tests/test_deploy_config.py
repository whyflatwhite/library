"""Проверки правил развертывания: образ из registry, настройки отдельно, откат, один деплой."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_TEXT = (ROOT / ".github" / "workflows" / "deploy.yml").read_text(encoding="utf-8")
WORKFLOW = yaml.safe_load(WORKFLOW_TEXT)
# В YAML 1.1 ключ on читается как True
TRIGGERS = WORKFLOW.get("on", WORKFLOW.get(True))
JOB = WORKFLOW["jobs"]["deploy"]
SCRIPT = (ROOT / "scripts" / "deploy.sh").read_text(encoding="utf-8")
COMPOSE_TEXT = (ROOT / "deploy" / "compose.staging.yml").read_text(encoding="utf-8")
COMPOSE = yaml.safe_load(COMPOSE_TEXT)
ENV_EXAMPLE = (ROOT / "deploy" / "staging.env.example").read_text(encoding="utf-8")


def test_deploy_starts_after_successful_ci_on_main():
    assert TRIGGERS["workflow_run"]["workflows"] == ["CI"]
    assert TRIGGERS["workflow_run"]["branches"] == ["main"]
    assert "conclusion == 'success'" in JOB["if"]


def test_manual_deploy_is_allowed_only_from_main_and_takes_a_tag():
    assert "workflow_dispatch" in TRIGGERS
    assert "github.ref == 'refs/heads/main'" in JOB["if"]
    inputs = TRIGGERS["workflow_dispatch"]["inputs"]
    assert set(inputs["action"]["options"]) == {"deploy", "rollback"}
    assert "tag" in inputs


def test_concurrent_deployments_are_not_allowed():
    assert WORKFLOW["concurrency"]["group"] == "deploy-staging"
    assert WORKFLOW["concurrency"]["cancel-in-progress"] is False
    assert "flock" in SCRIPT


def test_deployment_runs_on_the_target_server():
    assert "self-hosted" in JOB["runs-on"]
    assert JOB["environment"] == "staging"


def test_registry_token_comes_from_secrets_and_is_not_kept():
    assert "secrets.GITHUB_TOKEN" in WORKFLOW_TEXT
    assert "docker logout" in WORKFLOW_TEXT
    assert WORKFLOW["permissions"]["packages"] == "read"


def test_image_is_not_built_on_the_server():
    assert "docker build" not in WORKFLOW_TEXT
    assert "docker build" not in SCRIPT
    assert "--no-build" in SCRIPT
    assert "--pull never" in SCRIPT
    assert "build" not in COMPOSE["services"]["api"]


def test_latest_tag_is_forbidden():
    assert ":latest" not in COMPOSE_TEXT
    assert '"$tag" != "latest"' in SCRIPT
    assert "${IMAGE_TAG:?" in COMPOSE["services"]["api"]["image"]


def test_environment_settings_are_kept_outside_the_image():
    assert "ENV_FILE" in SCRIPT
    assert "/opt/library-staging/staging.env" in SCRIPT
    assert "--env-file" in SCRIPT
    assert "change_me" in ENV_EXAMPLE


def test_release_is_accepted_only_after_verification():
    assert "scripts/smoke_test.py" in SCRIPT
    assert "--expect-version" in SCRIPT
    assert "ВЫПУСК ПРИНЯТ" in SCRIPT
    assert "НЕ ПРИНЯТ" in SCRIPT
    assert 'echo "$tag" >> "$STATE_DIR/history"' in SCRIPT


def test_rollback_is_available():
    assert "rollback" in SCRIPT
    assert "rollback" in WORKFLOW_TEXT


def test_staging_database_is_not_published_and_has_healthchecks():
    assert "ports" not in COMPOSE["services"]["db"]
    for name, service in COMPOSE["services"].items():
        assert service.get("healthcheck"), name
        assert service.get("mem_limit"), name
