#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

NAME=library_obs_check
PROM_IMAGE=$(grep -oE 'prom/prometheus:[^ ]+' observability/compose.yml | head -n 1)
cleanup() { docker rm -f "$NAME" >/dev/null 2>&1 || true; }
trap cleanup EXIT

command -v docker >/dev/null || { echo "FAIL: не найдена утилита docker" >&2; exit 1; }
[ -n "$PROM_IMAGE" ] || { echo "FAIL: в observability/compose.yml нет образа Prometheus" >&2; exit 1; }

echo "== 1. Compose-файл мониторинга =="
MONITORING_BIND=127.0.0.1 PROMETHEUS_PORT=9090 GRAFANA_PORT=3000 \
  GRAFANA_ADMIN_PASSWORD=check APP_NETWORK=check_backend \
  docker compose -f observability/compose.yml config -q
echo "OK:   observability/compose.yml разобран без ошибок"

echo "== 2. Настройки Prometheus, правила тревог и их тесты ($PROM_IMAGE) =="
cleanup
docker create --name "$NAME" --entrypoint /bin/sh "$PROM_IMAGE" -c \
  "promtool check config /cfg/prometheus.yml && promtool test rules /cfg/alerts_test.yml" >/dev/null
docker cp observability/prometheus/. "$NAME:/cfg"
docker start -a "$NAME" || true
code=$(docker inspect -f '{{.State.ExitCode}}' "$NAME")
if [ "$code" != "0" ]; then
  echo "FAIL: promtool нашел ошибки в настройках или тестах правил (код $code)" >&2
  exit 1
fi
echo "OK:   promtool: настройки и тесты правил проходят"
