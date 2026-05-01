#!/bin/bash
# Docker entrypoint for the Django/Daphne backend service.
# Runs migrations, collects static files, then starts the ASGI server.
#
# Privilege model:
#   - The entrypoint starts as root only to fix bind-mount ownership (chown).
#   - All Django operations (migrate, collectstatic, daphne) run as the 'app'
#     user via gosu.  This avoids needing DAC_OVERRIDE when cap_drop: ALL is set.
#
# When extra arguments are passed (e.g. `command:` in docker-compose), the
# command is exec'd as 'app' directly.

set -e

# Fix ownership of bind-mounted host directories
chown -R app:app /app/sessions /app/logs /app/staticfiles /app/locales 2>/dev/null || true

# Setup and fix ownership of isolated volumes
mkdir -p /vault && chown -R app:app /vault 2>/dev/null || true
chmod 700 /vault 2>/dev/null || true

mkdir -p /app/sessions && chown -R app:app /app/sessions 2>/dev/null || true
chmod 700 /app/sessions 2>/dev/null || true

# Always compile translation .mo files — even when a custom command is passed
# (e.g. the bot container runs `python manage.py runbot` and would skip this
# otherwise because of the early-exit branch below).
echo "==> Compiling translation messages..."
gosu app python manage.py compilemessages --verbosity 0 || true

# If extra arguments were passed, exec them as the app user directly.
# The backend service will have already applied migrations before this runs.
if [ $# -gt 0 ]; then
    echo "==> Executing as app: $*"
    exec gosu app "$@"
fi

echo "==> Self-initializing Vault..."
gosu app python manage.py initvault

echo "==> Running database migrations..."
gosu app python manage.py migrate --noinput

echo "==> Collecting static files..."
gosu app python manage.py collectstatic --noinput --clear


echo "==> Starting Daphne ASGI server on 0.0.0.0:8000 (as app user)..."
export DAPHNE_RUNNING=true
exec gosu app daphne \
    -b 0.0.0.0 \
    -p 8000 \
    --proxy-headers \
    core.asgi:application
