#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
ENV_FILE=${ENV_FILE:-/opt/library-staging/staging.env}
STATE_DIR=${STATE_DIR:-/opt/library-staging/state}
COMPOSE_FILE="$ROOT/deploy/compose.staging.yml"
PROJECT=${PROJECT:-library-staging}
REQUIRED_VARS="POSTGRES_USER POSTGRES_PASSWORD POSTGRES_DB APP_PORT"

log() { echo "[deploy] $*"; }
fail() { echo "[deploy] ОШИБКА: $*" >&2; exit 1; }

dc() { docker compose -p "$PROJECT" --env-file "$ENV_FILE" -f "$COMPOSE_FILE" "$@"; }

smoke() {
  if [ -n "${SMOKE_CMD:-}" ]; then
    $SMOKE_CMD "$@"
  else
    python3 "$ROOT/scripts/smoke_test.py" "$@"
  fi
}

running_tag() { cat "$STATE_DIR/running" 2>/dev/null || echo none; }

check_tag() {
  local tag=$1
  [ -n "$tag" ] || fail "не указан тег образа"
  [ "$tag" != "latest" ] || fail "тег latest запрещен: нужен конкретный тег, например sha-1a2b3c4"
  [[ "$tag" =~ ^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$ ]] || fail "некорректный тег: $tag"
}

check_env() {
  [ -n "${IMAGE_REPO:-}" ] || fail "не задан IMAGE_REPO (например ghcr.io/владелец/library-api)"
  [ -f "$ENV_FILE" ] || fail "нет файла настроек окружения $ENV_FILE"
  local var
  for var in $REQUIRED_VARS; do
    grep -qE "^${var}=.+" "$ENV_FILE" || fail "в $ENV_FILE нет переменной $var"
  done
}

acquire_lock() {
  mkdir -p "$STATE_DIR"
  exec 9>"$STATE_DIR/deploy.lock"
  flock -n 9 || fail "другое развертывание уже выполняется"
}

# $1 - тег, $2 - режим (deploy или rollback).
ensure_image() {
  local image="$IMAGE_REPO:$1"
  if [ "$2" = "rollback" ] && docker image inspect "$image" >/dev/null 2>&1; then
    log "образ $image уже есть на сервере"
    return 0
  fi
  log "получаю образ $image из registry"
  docker pull "$image" >/dev/null ||
    fail "не удалось получить образ $image: неверный тег или registry недоступен. Работающая версия не изменена"
}

verify_release() {
  local tag=$1 port service cid health
  port=$(grep -E '^APP_PORT=' "$ENV_FILE" | head -n 1 | cut -d= -f2- | tr -d '\r')
  log "проверка контейнеров"
  for service in db api; do
    cid=$(dc ps -q "$service")
    [ -n "$cid" ] || { log "контейнер $service не запущен"; return 1; }
    health=$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$cid")
    [ "$health" = "healthy" ] || { log "healthcheck у $service: $health"; return 1; }
  done
  log "проверка /health, /version и основного пользовательского сценария"
  smoke --base-url "http://127.0.0.1:$port" --expect-version "$tag"
}

release() {
  local tag=$1 mode=$2 previous
  check_tag "$tag"
  check_env
  acquire_lock
  previous=$(running_tag)
  ensure_image "$tag" "$mode"
  export IMAGE_REPO IMAGE_TAG="$tag"
  log "развертываю $tag (до этого работала версия $previous)"
  echo "$tag" > "$STATE_DIR/running"
  if ! dc up -d --no-build --pull never --wait; then
    dc logs --tail 30 || true
    fail "контейнеры не стали healthy. ВЫПУСК $tag НЕ ПРИНЯТ. Вернуть версию: scripts/deploy.sh rollback"
  fi
  if ! dc exec -T api alembic upgrade head; then
    fail "миграции не применились. ВЫПУСК $tag НЕ ПРИНЯТ. Вернуть версию: scripts/deploy.sh rollback"
  fi
  if ! verify_release "$tag"; then
    dc logs --tail 30 api || true
    fail "проверка после развертывания не пройдена. ВЫПУСК $tag НЕ ПРИНЯТ. Вернуть версию: scripts/deploy.sh rollback"
  fi
  echo "$tag" >> "$STATE_DIR/history"
  log "ВЫПУСК ПРИНЯТ: $tag"
}

rollback() {
  local target=${1:-} current
  current=$(running_tag)
  if [ -z "$target" ]; then
    [ -f "$STATE_DIR/history" ] || fail "нет истории проверенных версий, возвращаться некуда"
    target=$(grep -vxF "$current" "$STATE_DIR/history" | tail -n 1 || true)
    [ -n "$target" ] || fail "нет проверенной версии, отличной от текущей ($current)"
  fi
  log "возврат: $current -> $target"
  release "$target" rollback
}

status() {
  local current
  current=$(running_tag)
  echo "Работает версия: $current"
  echo "Принятые выпуски (последние 5):"
  tail -n 5 "$STATE_DIR/history" 2>/dev/null || echo "  нет"
  if [ -f "$ENV_FILE" ]; then
    IMAGE_REPO=${IMAGE_REPO:-none} IMAGE_TAG=$current dc ps || true
  fi
}

case "${1:-}" in
  deploy) release "${2:-}" deploy ;;
  rollback) rollback "${2:-}" ;;
  status) status ;;
  *)
    echo "Использование: $0 deploy <тег> | rollback [тег] | status" >&2
    exit 2
    ;;
esac
