#!/usr/bin/env bash
# Docker stack smoke test — run after `docker compose up --wait`.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BASE_URL="${SMOKE_BASE_URL:-http://127.0.0.1}"
MAX_ATTEMPTS="${SMOKE_MAX_ATTEMPTS:-36}"
SLEEP_SEC="${SMOKE_SLEEP_SEC:-5}"

curl_check() {
  local path="$1"
  local expect="${2:-200}"
  local url="${BASE_URL}${path}"
  local attempt=1
  local code=""
  while [ "$attempt" -le "$MAX_ATTEMPTS" ]; do
    code="$(curl -s -o /dev/null -w '%{http_code}' "$url" || true)"
    if [ "$code" = "$expect" ]; then
      echo "[docker-smoke] OK ${code} ${path}"
      return 0
    fi
    echo "[docker-smoke] attempt ${attempt}/${MAX_ATTEMPTS}: ${path} → ${code} (want ${expect})"
    attempt=$((attempt + 1))
    sleep "$SLEEP_SEC"
  done
  echo "[docker-smoke] FAIL ${path} (last code ${code})"
  return 1
}

echo "[docker-smoke] Probing ${BASE_URL}"

curl_check "/.caddy-health" 200
curl_check "/api/health/" 200
curl_check "/" 200

echo "[docker-smoke] Running in-container domain smoke"
docker compose --env-file .env -f docker-compose.yml -f docker-compose.ci.yml \
  exec -T backend python manage.py smoke_e2e

echo "[docker-smoke] All checks passed"
