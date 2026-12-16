import json
import logging

import pytest
from fastapi.testclient import TestClient

from app.logging_config import JsonFormatter, redact_text, redact_value

REQUIRED_FIELDS = ("time", "level", "event", "path", "status", "result", "request_id")


def _entries(capsys):
    lines = capsys.readouterr().out.splitlines()
    return [json.loads(line) for line in lines if line.startswith("{")]


def _requests(capsys):
    return [entry for entry in _entries(capsys) if entry["event"] == "http_request"]


def test_request_log_has_all_required_fields(client, caplog, capsys):
    caplog.set_level(logging.INFO)
    response = client.get("/authors")
    entry = _requests(capsys)[-1]
    for field in REQUIRED_FIELDS:
        assert field in entry, field
    assert entry["path"] == "/authors"
    assert entry["status"] == 200
    assert entry["result"] == "success"
    assert entry["request_id"] == response.headers["x-request-id"]


def test_log_time_is_utc_iso8601(client, caplog, capsys):
    caplog.set_level(logging.INFO)
    client.get("/authors")
    assert _requests(capsys)[-1]["time"].endswith("+00:00")


def test_request_id_from_client_is_reused(client, caplog, capsys):
    caplog.set_level(logging.INFO)
    response = client.get("/authors", headers={"X-Request-ID": "trace-12345678"})
    assert response.headers["x-request-id"] == "trace-12345678"
    assert _requests(capsys)[-1]["request_id"] == "trace-12345678"


def test_invalid_request_id_is_replaced(client):
    response = client.get("/authors", headers={"X-Request-ID": "bad id\twith spaces"})
    assert response.headers["x-request-id"] != "bad id\twith spaces"
    assert len(response.headers["x-request-id"]) == 32


def test_every_request_gets_its_own_request_id(client):
    first = client.get("/authors").headers["x-request-id"]
    second = client.get("/authors").headers["x-request-id"]
    assert first != second


def test_client_error_is_logged_as_warning_with_result(client, caplog, capsys):
    caplog.set_level(logging.INFO)
    response = client.post("/loans/9999/return")
    assert response.status_code == 400
    entry = _requests(capsys)[-1]
    assert entry["level"] == "WARNING"
    assert entry["status"] == 400
    assert entry["result"] == "client_error"


def test_domain_events_carry_request_id(client, caplog, capsys):
    caplog.set_level(logging.INFO)
    client.post("/auth/register", json={"username": "reader1", "password": "Passw0rd-1"})
    events = {entry["event"]: entry for entry in _entries(capsys)}
    assert events["user_registered"]["request_id"] == events["http_request"]["request_id"]


def test_unhandled_error_is_logged_and_returns_request_id(client, caplog, capsys):
    from app.main import app

    @app.get("/_test/boom")
    def boom():
        raise RuntimeError("тестовая авария")

    try:
        caplog.set_level(logging.INFO)
        broken_client = TestClient(app, raise_server_exceptions=False)
        response = broken_client.get("/_test/boom")
    finally:
        app.router.routes.pop()
    assert response.status_code == 500
    assert response.json() == {"detail": "Внутренняя ошибка сервера"}
    entries = _entries(capsys)
    error = [entry for entry in entries if entry["event"] == "unhandled_error"][0]
    assert error["level"] == "ERROR"
    assert "RuntimeError" in error["exception"]
    assert error["request_id"] == response.headers["x-request-id"]


def test_login_password_and_token_never_reach_the_log(client, caplog, capsys):
    caplog.set_level(logging.INFO)
    password = "test-password-aaa"
    client.post("/auth/register", json={"username": "reader2", "password": password})
    wrong_password = "wrong-test-bbb"
    client.post("/auth/login", json={"username": "reader2", "password": wrong_password})
    login = client.post("/auth/login", json={"username": "reader2", "password": password})
    token = login.json()["access_token"]
    client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    output = capsys.readouterr().out
    assert "login_ok" in output and "login_failed" in output
    for secret in (password, wrong_password, token):
        assert secret not in output, secret


@pytest.mark.parametrize(
    "text",
    [
        "password=hunter2",
        'пароль в теле: {"password": "hunter2"}',
        "token: hunter2",
        "Authorization: Bearer hunter2",
        "access_token=hunter2&x=1",
        "secret = hunter2",
    ],
)
def test_redact_text_hides_secret_values(text):
    assert "hunter2" not in redact_text(text)


def test_redact_value_masks_nested_sensitive_keys():
    value = {"user": "ivan", "password": "hunter2", "nested": {"api_key": "hunter2", "ok": 1}}
    result = redact_value(value)
    assert "hunter2" not in json.dumps(result)
    assert result["user"] == "ivan"
    assert result["nested"]["ok"] == 1


def test_formatter_masks_sensitive_extra_fields_and_message():
    record = logging.LogRecord("t", logging.INFO, __file__, 1, "token=hunter2 done", (), None)
    record.password = "hunter2"
    record.event = "custom_event"
    entry = json.loads(JsonFormatter().format(record))
    assert "hunter2" not in json.dumps(entry)
    assert entry["event"] == "custom_event"
    assert entry["level"] == "INFO"
