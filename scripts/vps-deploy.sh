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
docker network inspect admin_net >/dev/null 2>&1 || docker network create admin_net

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

compose_prune_stale() {
  echo "[vps-deploy] prune stale / ghost compose containers"
  local created_exited
  created_exited="$(dc ps -aq --status=created --status=exited 2>/dev/null || true)"
  if [[ -n "${created_exited}" ]]; then
    # shellcheck disable=SC2086
    docker rm -f ${created_exited} || true
  fi
  local cid name
  while IFS= read -r cid; do
    [[ -z "${cid}" ]] && continue
    name="$(docker inspect -f '{{.Name}}' "${cid}" 2>/dev/null | sed 's#^/##' || true)"
    [[ -z "${name}" ]] && continue
    # Interrupted recreate leaves hash-prefixed duplicates, not starpay-backend-1.
    if [[ "${name}" == *_starpay-backend-* ]] || [[ "${name}" == *_starpay-bot-* ]]; then
      echo "[vps-deploy] removing ghost container ${name}"
      docker rm -f "${cid}" || true
    fi
  done < <(docker ps -aq --filter "status=created" --filter "status=exited" 2>/dev/null || true)
}

wait_for_stack() {
  echo "[vps-deploy] waiting for backend + edge health (no compose --wait — avoids stale container id)"
  local deadline=$((SECONDS + 360))
  while (( SECONDS < deadline )); do
    if dc exec -T backend python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health/', timeout=2)" >/dev/null 2>&1 \
      && dc exec -T caddy wget -qO- http://127.0.0.1/.caddy-health >/dev/null 2>&1; then
      return 0
    fi
    sleep 3
  done
  echo "[vps-deploy] stack health wait timed out" >&2
  dc ps || true
  return 1
}

ensure_caddy_on_app_network() {
  local backend_name app_net
  backend_name="$(dc ps --status running --format '{{.Names}}' 2>/dev/null | grep -E 'backend' | head -1 || true)"
  if [[ -z "${backend_name}" ]]; then
    echo "[vps-deploy] skip caddy network connect — backend not running yet" >&2
    return 0
  fi
  # Never admin_net: Console's container is also aliased `backend` there, so Caddy
  # would proxy starpay.com.uz at the wrong app (HTTP 400 DisallowedHost).
  app_net="$(docker inspect "${backend_name}" --format '{{range $k,$v := .NetworkSettings.Networks}}{{println $k}}{{end}}' 2>/dev/null \
    | grep -v -E '^(web-proxy|admin_net)$' | head -1 || true)"
  if [[ -n "${app_net}" ]]; then
    echo "[vps-deploy] ensure starpay-caddy on ${app_net}"
    docker network connect "${app_net}" starpay-caddy 2>/dev/null || true
  fi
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
  dc up -d --no-build --pull never --remove-orphans
  wait_for_stack
else
  docker_pull_retry "${STARPAY_BACKEND_IMAGE}"
  docker_pull_retry "${STARPAY_FRONTEND_IMAGE}"
  docker_pull_retry "${STARPAY_BOT_IMAGE}"
  compose_prune_stale
  dc up -d --no-build --pull never --remove-orphans --force-recreate caddy
  compose_prune_stale
  dc up -d --no-build --pull never --remove-orphans
  wait_for_stack
fi

ensure_caddy_on_app_network

PROXY_DIR="${CADDY_PROXY_DIR:-/opt/caddy-proxy}"
SITE_SRC="${ROOT}/deploy/caddy-proxy/sites/starpay.caddy"
MARKET_SRC="${ROOT}/deploy/caddy-proxy/sites/market.caddy"
if [[ -f "$SITE_SRC" && -d "${PROXY_DIR}/sites" ]]; then
  install -m 0644 "$SITE_SRC" "${PROXY_DIR}/sites/starpay.caddy"
  if [[ -f "$MARKET_SRC" ]]; then
    install -m 0644 "$MARKET_SRC" "${PROXY_DIR}/sites/market.caddy"
  fi
  if docker ps --format '{{.Names}}' | grep -qx caddy-proxy; then
    echo "[vps-deploy] restart edge caddy-proxy"
    docker restart caddy-proxy
    sleep 3
  fi
fi

dc exec -T backend python manage.py smoke_e2e
echo "[vps-deploy] Done."