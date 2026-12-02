#!/bin/bash
# Generate /opt/apps/starpay/.env for production (idempotent if file exists).
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/apps/starpay}"
ENV_FILE="${APP_DIR}/.env"

if [[ -f "$ENV_FILE" ]]; then
  echo "[env] exists: $ENV_FILE (not overwriting)"
  exit 0
fi

rand() { openssl rand -base64 "$1" | tr -d '/+=\n' | head -c "$2"; }

SECRET_KEY="$(rand 48 50)"
INTERNAL_SERVICE_TOKEN="$(rand 32 40)"
FERNET_KEY="$(openssl rand -base64 32 | tr '+/' '-_')"
POSTGRES_PASSWORD="$(rand 24 32)"
REDIS_PASSWORD="$(rand 24 32)"
ADMIN_PATH="admin-$(rand 16 12)"

mkdir -p "$APP_DIR"
umask 077
cat >"$ENV_FILE" <<EOF
ENVIRONMENT=production
PUBLIC_ORIGIN=https://market.jumabaev.com
SECRET_KEY=${SECRET_KEY}
FERNET_KEY=${FERNET_KEY}
INTERNAL_SERVICE_TOKEN=${INTERNAL_SERVICE_TOKEN}
POSTGRES_DB=starpay
POSTGRES_USER=starpay
POSTGRES_PASSWORD=${POSTGRES_PASSWORD}
REDIS_PASSWORD=${REDIS_PASSWORD}
CADDY_SITE_ADDRESS=:80
DJANGO_ADMIN_URL_PATH=${ADMIN_PATH}
EOF
chmod 600 "$ENV_FILE"
echo "[env] wrote $ENV_FILE (DJANGO_ADMIN_URL_PATH=${ADMIN_PATH})"