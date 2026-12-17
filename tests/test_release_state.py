import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from scripts import release_state

METRICS = """# HELP library_database_up test
# TYPE library_database_up gauge
library_database_up 1.0
library_http_requests_total{method="GET",route="/authors",status="200"} 7.0
library_http_requests_total{method="POST",route="/loans",status="400"} 2.0
library_http_requests_total{method="GET",route="/x",status="500"} 1.0
library_http_requests_total{method="POST",route="/loans/{loan_id}/renew",status="400"} 4.0
library_loan_operations_total{operation="issued"} 3.0
library_loan_operations_total{operation="renewed"} 1.0
"""
UP = {
    "data": {
        "result": [
            {"metric": {"job": "node"}, "value": [0, "1"]},
            {"metric": {"job": "library-api"}, "value": [0, "0"]},
        ]
    }
}
ALERTS = {"data": {"alerts": [{"state": "firing", "labels": {"alertname": "ApiDown"}}]}}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        routes = {
            "/health": (200, '{"status":"ok"}'),
            "/version": (200, '{"version":"sha-1234567"}'),
            "/metrics": (200, METRICS),
            "/api/v1/query": (200, json.dumps(UP)),
            "/api/v1/alerts": (200, json.dumps(ALERTS)),
        }
        status, body = routes.get(self.path.split("?")[0], (404, "{}"))
        self.send_response(status)
        self.end_headers()
        self.wfile.write(body.encode("utf-8"))

    def log_message(self, *args):
        return


@pytest.fixture()
def server():
    httpd = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()


def test_state_contains_version_health_metrics_targets_and_alerts(server, capsys):
    code = release_state.main(["--app", server, "--prometheus", server, "--label", "before"])
    out = capsys.readouterr().out
    assert code == 0
    assert "before" in out
    assert '{"version":"sha-1234567"}' in out
    assert "GET /health: 200" in out
    assert "library_database_up: 1.0" in out
    assert "запросов 2xx: 7" in out
    assert "запросов 4xx: 6" in out
    assert "запросов 5xx: 1" in out
    assert "выдачи, операция issued: 3" in out
    assert "цель library-api: DOWN" in out
    assert "цель node: up" in out
    assert "тревога ApiDown" in out


def test_state_is_recorded_even_when_nothing_answers(capsys):
    code = release_state.main(["--app", "http://127.0.0.1:1", "--prometheus", "http://127.0.0.1:1"])
    out = capsys.readouterr().out
    assert code == 0
    assert "GET /health: нет ответа" in out
    assert "Prometheus недоступен" in out


def test_parse_samples_ignores_comments_and_reads_labels():
    samples = release_state.parse_samples('# HELP a b\na{x="1",y="2"} 3.5\nb 4\n')
    assert samples == [("a", {"x": "1", "y": "2"}, 3.5), ("b", {}, 4.0)]


def test_parse_samples_reads_labels_with_braces_in_route():
    line = 'a{route="/loans/{loan_id}/renew",status="400"} 2.0\n'
    assert release_state.parse_samples(line) == [
        ("a", {"route": "/loans/{loan_id}/renew", "status": "400"}, 2.0)
    ]
