#!/usr/bin/env bash
# Emergency: Redis MISCONF / Postgres recovery / disk pressure on shared VPS.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

COMPOSE=(docker compose --env-file .env --env-file deploy/images.env
  -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.proxy.yml)

echo "=== disk ==="
df -h / /var/lib/docker 2>/dev/null || df -h

echo "=== free disk (images/logs) ==="
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
if [[ -f "${SCRIPT_DIR}/emergency-free-disk.sh" ]]; then
  bash "${SCRIPT_DIR}/emergency-free-disk.sh"
else
  docker image prune -af 2>/dev/null || true
  docker builder prune -af 2>/dev/null || true
  find /var/lib/docker/containers -name '*-json.log' -size +5M -exec truncate -s 2M {} \; 2>/dev/null || true
  journalctl --vacuum-size=80M 2>/dev/null || true
fi

if "${COMPOSE[@]}" ps redis 2>/dev/null | grep -q Up; then
  echo "=== redis emergency config ==="
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
  "${COMPOSE[@]}" exec -T redis redis-cli -a "${REDIS_PASSWORD}" CONFIG SET stop-writes-on-bgsave-error no || true
  "${COMPOSE[@]}" exec -T redis redis-cli -a "${REDIS_PASSWORD}" CONFIG SET save "" || true
fi

echo "=== restart data tier ==="
"${COMPOSE[@]}" up -d --force-recreate redis
sleep 2
"${COMPOSE[@]}" up -d --force-recreate db

echo "=== wait postgres ==="
for _ in $(seq 1 45); do
  if "${COMPOSE[@]}" exec -T db pg_isready -U "${POSTGRES_USER:-starpay}" -d "${POSTGRES_DB:-starpay}" 2>/dev/null; then
    break
  fi
  sleep 2
done

echo "=== restart app tier (pre-built images only; no compose build) ==="
"${COMPOSE[@]}" up -d --no-build --pull never backend celery_worker celery_beat frontend caddy

echo "=== restart gh runner (if installed) ==="
if systemctl list-units --type=service 2>/dev/null | grep -q actions.runner; then
  sudo systemctl restart 'actions.runner.*' 2>/dev/null || true
fi

echo RECOVER_OK