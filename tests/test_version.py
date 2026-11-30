from app.config import Settings, settings


def test_version_endpoint_reports_configured_version(client, monkeypatch):
    monkeypatch.setattr(settings, "app_version", "sha-abc1234")
    response = client.get("/version")
    assert response.status_code == 200
    assert response.json() == {"version": "sha-abc1234"}


def test_version_defaults_to_dev_when_not_configured(monkeypatch):
    monkeypatch.delenv("APP_VERSION", raising=False)
    assert Settings(_env_file=None).app_version == "dev"


def test_version_is_read_from_environment(monkeypatch):
    monkeypatch.setenv("APP_VERSION", "sha-1a2b3c4")
    assert Settings(_env_file=None).app_version == "sha-1a2b3c4"
