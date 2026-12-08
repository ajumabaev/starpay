#!/usr/bin/env bash
# Append or update Cloudflare R2 vars in StarPay VPS .env (run on server as actions user).
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/apps/starpay}"
ENV_FILE="${APP_DIR}/.env"
MARKER="# --- StarPay R2 (Cloudflare) ---"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "[r2-env] missing $ENV_FILE — run deploy/gen-prod-env.sh first" >&2
  exit 1
fi

if grep -qF "$MARKER" "$ENV_FILE" 2>/dev/null; then
  echo "[r2-env] block already present in $ENV_FILE"
  echo "[r2-env] Edit manually: nano $ENV_FILE"
  exit 0
fi

umask 077
cat >>"$ENV_FILE" <<'EOF'

# --- StarPay R2 (Cloudflare) ---
# Fill in AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY from a new R2 token
# (Read+Write+List on starpay-store-public-prod AND starpay-store-private-prod).
# Enable only after media.market.jumabaev.com is Active + CORS on public bucket.
AWS_PUBLIC_BUCKET_NAME=starpay-store-public-prod
AWS_PRIVATE_BUCKET_NAME=starpay-store-private-prod
AWS_S3_ENDPOINT_URL=https://59339571fa88e666757d4df01de7f35e.r2.cloudflarestorage.com
AWS_ACCESS_KEY_ID=
AWS_SECRET_ACCESS_KEY=
AWS_S3_PUBLIC_CUSTOM_DOMAIN=media.market.jumabaev.com
AWS_S3_REGION_NAME=auto
LIBRARY_MEDIA_VIA_ORIGIN=0
NEXT_PUBLIC_MEDIA_CDN_HOST=media.market.jumabaev.com
EOF

chmod 600 "$ENV_FILE"
echo "[r2-env] appended R2 block to $ENV_FILE"
echo "[r2-env] Set AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY, then:"
echo "  cd $APP_DIR && bash scripts/vps-deploy.sh"
echo "  # or: docker compose ... restart backend celery_worker celery_beat"
echo "[r2-env] Also set GitHub repository variable NEXT_PUBLIC_MEDIA_CDN_HOST and redeploy frontend image."