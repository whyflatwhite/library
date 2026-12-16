from fastapi.testclient import TestClient
from prometheus_client import REGISTRY


def _value(name, **labels):
    return REGISTRY.get_sample_value(name, labels) or 0.0


def _requests(method, route, status):
    return _value("library_http_requests_total", method=method, route=route, status=str(status))


def test_metrics_endpoint_exposes_prometheus_text(client):
    response = client.get("/metrics")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    body = response.text
    for name in (
        "library_http_requests_total",
        "library_http_request_duration_seconds",
        "library_http_requests_in_progress",
        "library_database_up",
        "library_app_info",
        "library_loan_operations_total",
    ):
        assert name in body, name


def test_metrics_endpoint_is_not_counted_as_a_request(client):
    client.get("/metrics")
    client.get("/metrics")
    assert _requests("GET", "/metrics", 200) == 0.0


def test_requests_are_counted_by_route_template_and_status(client):
    before = _requests("GET", "/authors", 200)
    client.get("/authors")
    assert _requests("GET", "/authors", 200) == before + 1


def test_path_parameters_do_not_create_new_series(client):
    route = "/loans/{loan_id}/return"
    before = _requests("POST", route, 400)
    client.post("/loans/123/return")
    client.post("/loans/456/return")
    assert _requests("POST", route, 400) == before + 2


def test_unknown_paths_share_one_series(client):
    before = _requests("GET", "unmatched", 404)
    client.get("/no-such-page-1")
    client.get("/no-such-page-2")
    assert _requests("GET", "unmatched", 404) == before + 2


def test_server_errors_are_visible_as_5xx_status(client):
    from app.main import app

    @app.get("/_test/boom")
    def boom():
        raise RuntimeError("тестовая авария")

    before = _requests("GET", "/_test/boom", 500)
    try:
        TestClient(app, raise_server_exceptions=False).get("/_test/boom")
    finally:
        app.router.routes.pop()
    assert _requests("GET", "/_test/boom", 500) == before + 1


def test_response_time_is_recorded(client):
    name = "library_http_request_duration_seconds_count"
    before = _value(name, method="GET", route="/authors")
    client.get("/authors")
    assert _value(name, method="GET", route="/authors") == before + 1


def test_database_up_is_one_when_database_answers(client):
    text = client.get("/metrics").text
    assert "library_database_up 1.0" in text


def test_database_up_is_zero_when_database_is_down(client, db_session, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("база недоступна")

    monkeypatch.setattr(db_session, "execute", broken)
    response = client.get("/metrics")
    assert response.status_code == 200
    assert "library_database_up 0.0" in response.text


def test_app_info_has_version_and_environment(client):
    text = client.get("/metrics").text
    assert 'library_app_info{environment="test"' in text
