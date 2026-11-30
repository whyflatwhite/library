import pytest

from app.config import settings
from scripts import smoke_test
from scripts.smoke_test import SmokeError


@pytest.fixture()
def request_fn(client):
    def request(method, path, body=None):
        response = client.request(method, path, json=body)
        return response.status_code, response.json()

    return request


def test_health_check_passes_on_running_app(request_fn):
    smoke_test.wait_for_health(request_fn, timeout=0, pause=0)


def test_health_check_fails_when_app_does_not_answer():
    def broken(method, path, body=None):
        raise SmokeError("нет ответа")

    with pytest.raises(SmokeError, match="/health"):
        smoke_test.wait_for_health(broken, timeout=0, pause=0)


def test_version_check_accepts_matching_version(request_fn):
    assert smoke_test.check_version(request_fn, settings.app_version) == settings.app_version


def test_version_check_rejects_wrong_version(request_fn):
    with pytest.raises(SmokeError, match="ожидалась"):
        smoke_test.check_version(request_fn, "sha-0000000")


def test_main_scenario_passes_on_healthy_app(request_fn):
    smoke_test.check_scenario(request_fn, "t1")


def test_main_scenario_fails_when_loan_cannot_be_created(request_fn):
    def broken_loans(method, path, body=None):
        if path == "/loans":
            return 500, {"detail": "ошибка"}
        return request_fn(method, path, body)

    with pytest.raises(SmokeError, match="/loans"):
        smoke_test.check_scenario(broken_loans, "t2")


def test_main_returns_zero_for_good_release(request_fn, monkeypatch):
    monkeypatch.setattr(smoke_test, "http_request", lambda base_url: request_fn)
    args = ["--base-url", "http://x", "--expect-version", settings.app_version, "--wait", "0"]
    assert smoke_test.main(args) == 0


def test_main_returns_one_for_wrong_version(request_fn, monkeypatch, capsys):
    monkeypatch.setattr(smoke_test, "http_request", lambda base_url: request_fn)
    args = ["--base-url", "http://x", "--expect-version", "sha-0000000", "--wait", "0"]
    assert smoke_test.main(args) == 1
    assert "FAIL" in capsys.readouterr().err


def test_http_request_rejects_unsupported_scheme():
    with pytest.raises(SmokeError):
        smoke_test.http_request("ftp://example.org")
