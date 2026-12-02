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

if [[ ! -f deploy/images.env ]]; then
  echo "[vps-deploy] Missing deploy/images.env (written by GitHub Actions deploy)." >&2
  echo "[vps-deploy] Refusing compose up — no local image builds on VPS." >&2
  exit 1
fi

require_var STARPAY_BACKEND_IMAGE
require_var STARPAY_FRONTEND_IMAGE
require_var STARPAY_BOT_IMAGE

require_ghcr() {
  local name="$1"
  local value="${!name}"
  if [[ "${value}" != ghcr.io/* ]]; then
    echo "[vps-deploy] ${name} must be a ghcr.io image (got: ${value})" >&2
    echo "[vps-deploy] Refusing local/build tags on production VPS." >&2
    exit 1
  fi
}
require_ghcr STARPAY_BACKEND_IMAGE
require_ghcr STARPAY_FRONTEND_IMAGE
require_ghcr STARPAY_BOT_IMAGE

echo "[vps-deploy] Backend  → ${STARPAY_BACKEND_IMAGE}"
echo "[vps-deploy] Frontend → ${STARPAY_FRONTEND_IMAGE}"
echo "[vps-deploy] Bot      → ${STARPAY_BOT_IMAGE}"

if [[ -n "${GHCR_TOKEN:-}" && -n "${GHCR_USER:-}" ]]; then
  echo "${GHCR_TOKEN}" | docker login ghcr.io -u "${GHCR_USER}" --password-stdin
elif [[ -n "${GH_TOKEN:-}" && -n "${GH_USER:-}" ]]; then
  echo "${GH_TOKEN}" | docker login ghcr.io -u "${GH_USER}" --password-stdin
fi

# shellcheck disable=SC1091
source "${ROOT}/scripts/docker-pull-retry.sh"

docker network inspect web-proxy >/dev/null 2>&1 || docker network create web-proxy

MEDIA_DIR="${STARPAY_MEDIA_DIR:-$ROOT/data/media}"
mkdir -p "$MEDIA_DIR"
if [[ -z "$(ls -A "$MEDIA_DIR" 2>/dev/null || true)" ]]; then
  if docker volume inspect starpay_backend_media >/dev/null 2>&1; then
    echo "[vps-deploy] Migrating media from docker volume starpay_backend_media → ${MEDIA_DIR}"
    docker run --rm \
      -v starpay_backend_media:/from:ro \
      -v "$MEDIA_DIR":/to \
      alpine:3.20 sh -c "cp -a /from/. /to/ 2>/dev/null || true"
  fi
fi

dc() {
  docker compose "${COMPOSE_ENV[@]}" "${COMPOSE_FILES[@]}" "$@"
}

echo "[vps-deploy] ensure db is up"
dc pull db
dc up -d --no-build --pull missing db
for _ in $(seq 1 40); do
  if dc exec -T db sh -c 'pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"' >/dev/null 2>&1; then
    break
  fi
  sleep 2
done
dc exec -T db sh -c 'pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"'

if [[ "${VPS_DEPLOY_SKIP_PULL:-}" == "1" ]]; then
  echo "[vps-deploy] Using local app images only (--pull never)"
  dc up -d --no-build --pull never --force-recreate caddy
  dc up -d --no-build --pull never --wait
else
  docker_pull_retry "${STARPAY_BACKEND_IMAGE}"
  docker_pull_retry "${STARPAY_FRONTEND_IMAGE}"
  docker_pull_retry "${STARPAY_BOT_IMAGE}"
  dc up -d --no-build --pull never --force-recreate caddy
  dc up -d --no-build --pull never --wait
fi

BACKEND_CID="$(dc ps -q backend | head -1)"
if [[ -n "${BACKEND_CID}" ]]; then
  APP_NET="$(docker inspect "${BACKEND_CID}" --format '{{range $k,$v := .NetworkSettings.Networks}}{{println $k}}{{end}}' | grep -v '^web-proxy$' | head -1 || true)"
  if [[ -n "${APP_NET}" ]]; then
    echo "[vps-deploy] ensure starpay-caddy on ${APP_NET}"
    docker network connect "${APP_NET}" starpay-caddy 2>/dev/null || true
  fi
fi

PROXY_DIR="${CADDY_PROXY_DIR:-/opt/caddy-proxy}"
SITE_SRC="${ROOT}/deploy/caddy-proxy/sites/starpay.caddy"
if [[ -f "$SITE_SRC" && -d "${PROXY_DIR}/sites" ]]; then
  install -m 0644 "$SITE_SRC" "${PROXY_DIR}/sites/starpay.caddy"
  if docker ps --format '{{.Names}}' | grep -qx caddy-proxy; then
    echo "[vps-deploy] restart edge caddy-proxy"
    docker restart caddy-proxy
    sleep 3
  fi
fi

dc exec -T caddy wget -qO- http://127.0.0.1/.caddy-health >/dev/null
dc exec -T backend python manage.py smoke_e2e
echo "[vps-deploy] Done."