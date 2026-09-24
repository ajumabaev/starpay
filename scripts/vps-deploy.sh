#!/usr/bin/env bash
# Pull pre-built images and restart the stack on VPS (no docker build on server).
# Always merges proxy overlay (container_name starpay-caddy → web-proxy).
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

COMPOSE_ENV=(--env-file .env)
COMPOSE_FILES=(-f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.proxy.yml)

if [[ -f deploy/images.env ]]; then
  COMPOSE_ENV+=(--env-file deploy/images.env)
  set -a
  # shellcheck disable=SC1091
  source deploy/images.env
  set +a
fi

require_var() {
  local name="$1"
  if [[ -z "${!name:-}" ]]; then
    echo "[vps-deploy] Missing required image variable: ${name}" >&2
    echo "[vps-deploy] Set it in deploy/images.env or export before running." >&2
    exit 1
  fi
}

require_var STARPAY_BACKEND_IMAGE
require_var STARPAY_FRONTEND_IMAGE
require_var STARPAY_BOT_IMAGE

echo "[vps-deploy] Backend  → ${STARPAY_BACKEND_IMAGE}"
echo "[vps-deploy] Frontend → ${STARPAY_FRONTEND_IMAGE}"
echo "[vps-deploy] Bot      → ${STARPAY_BOT_IMAGE}"

if [[ -n "${GHCR_TOKEN:-}" && -n "${GHCR_USER:-}" ]]; then
  echo "${GHCR_TOKEN}" | docker login ghcr.io -u "${GHCR_USER}" --password-stdin
elif [[ -n "${GH_TOKEN:-}" && -n "${GH_USER:-}" ]]; then
  echo "${GH_TOKEN}" | docker login ghcr.io -u "${GH_USER}" --password-stdin
fi

docker network inspect web-proxy >/dev/null 2>&1 || docker network create web-proxy

# Persist uploaded media on the host (survives image recreate / down -v).
MEDIA_DIR="${STARPAY_MEDIA_DIR:-$ROOT/data/media}"
mkdir -p "$MEDIA_DIR"
# One-time migrate from legacy named volume if host dir is empty.
if [[ -z "$(ls -A "$MEDIA_DIR" 2>/dev/null || true)" ]]; then
  if docker volume inspect starpay_backend_media >/dev/null 2>&1; then
    echo "[vps-deploy] Migrating media from docker volume starpay_backend_media → ${MEDIA_DIR}"
    docker run --rm \
      -v starpay_backend_media:/from:ro \
      -v "$MEDIA_DIR":/to \
      alpine:3.20 sh -c "cp -a /from/. /to/ 2>/dev/null || true"
  fi
fi

if [[ "${VPS_DEPLOY_SKIP_PULL:-}" == "1" ]]; then
  echo "[vps-deploy] Using local images only (--pull never)"
  docker compose "${COMPOSE_ENV[@]}" "${COMPOSE_FILES[@]}" up -d --no-build --pull never --wait
else
  docker compose "${COMPOSE_ENV[@]}" "${COMPOSE_FILES[@]}" pull
  docker compose "${COMPOSE_ENV[@]}" "${COMPOSE_FILES[@]}" up -d --no-build --wait
fi

docker compose "${COMPOSE_ENV[@]}" "${COMPOSE_FILES[@]}" \
  exec -T caddy wget -qO- http://127.0.0.1/.caddy-health >/dev/null
docker compose "${COMPOSE_ENV[@]}" "${COMPOSE_FILES[@]}" \
  exec -T backend python manage.py smoke_e2e
echo "[vps-deploy] in-container smoke ok"

echo "[vps-deploy] Done."
