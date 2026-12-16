import argparse
import json
import re
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Optional

TIMEOUT = 5
SAMPLE = re.compile(
    r"^(?P<name>[a-zA-Z_:][a-zA-Z0-9_:]*)(?:\{(?P<labels>[^}]*)\})?\s+(?P<value>\S+)$"
)
LABEL = re.compile(r'(\w+)="([^"]*)"')


def fetch(url: str) -> tuple[Optional[int], str]:
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT) as response:  # nosec B310
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError) as error:
        return None, str(error)


def parse_samples(text: str) -> list[tuple[str, dict[str, str], float]]:
    samples = []
    for line in text.splitlines():
        match = SAMPLE.match(line.strip())
        if match is None or line.startswith("#"):
            continue
        labels = dict(LABEL.findall(match.group("labels") or ""))
        samples.append((match.group("name"), labels, float(match.group("value"))))
    return samples


def app_section(app: str) -> list[str]:
    lines = ["== Приложение =="]
    for path in ("/health", "/version"):
        status, body = fetch(app + path)
        lines.append(f"GET {path}: {status if status is not None else 'нет ответа'} {body.strip()}")
    status, body = fetch(app + "/metrics")
    if status != 200:
        lines.append(f"GET /metrics: {status if status is not None else 'нет ответа'}")
        return lines
    classes: dict[str, float] = defaultdict(float)
    operations: dict[str, float] = {}
    database_up = None
    for name, labels, value in parse_samples(body):
        if name == "library_http_requests_total":
            classes[labels.get("status", "?")[:1] + "xx"] += value
        elif name == "library_loan_operations_total":
            operations[labels.get("operation", "?")] = value
        elif name == "library_database_up":
            database_up = value
    lines.append(f"library_database_up: {database_up}")
    for status_class in sorted(classes):
        lines.append(f"запросов {status_class}: {classes[status_class]:.0f}")
    for operation in sorted(operations):
        lines.append(f"выдачи, операция {operation}: {operations[operation]:.0f}")
    return lines


def prometheus_section(prometheus: str) -> list[str]:
    lines = ["== Мониторинг =="]
    status, body = fetch(prometheus + "/api/v1/query?query=up")
    if status != 200:
        lines.append(f"Prometheus недоступен: {status if status is not None else body}")
        return lines
    results: list[Any] = json.loads(body)["data"]["result"]
    for item in sorted(results, key=lambda entry: entry["metric"].get("job", "")):
        state = "up" if item["value"][1] == "1" else "DOWN"
        lines.append(f"цель {item['metric'].get('job', '?')}: {state}")
    status, body = fetch(prometheus + "/api/v1/alerts")
    alerts: list[Any] = json.loads(body)["data"]["alerts"] if status == 200 else []
    firing = [alert for alert in alerts if alert.get("state") == "firing"]
    lines.append(f"сработавших тревог: {len(firing)}")
    for alert in firing:
        lines.append(f"тревога {alert['labels'].get('alertname', '?')}")
    return lines


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Снимок состояния сервиса")
    parser.add_argument("--app", required=True, help="адрес приложения, например http://host:8082")
    parser.add_argument("--prometheus", required=True, help="адрес Prometheus")
    parser.add_argument("--label", default="state", help="подпись снимка: before, after и т.д.")
    args = parser.parse_args(argv)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    lines = [f"Снимок состояния: {args.label}, {stamp}", ""]
    lines += app_section(args.app.rstrip("/")) + [""]
    lines += prometheus_section(args.prometheus.rstrip("/"))
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
