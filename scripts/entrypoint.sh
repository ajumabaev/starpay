#!/bin/bash
# Docker entrypoint for the Django/Daphne backend service.
# Runs migrations, collects static files, then starts the ASGI server.

set -e

echo "==> Running database migrations..."
python manage.py migrate --noinput

echo "==> Collecting static files..."
python manage.py collectstatic --noinput --clear

echo "==> Starting Daphne ASGI server on 0.0.0.0:8000..."
export DAPHNE_RUNNING=true
exec daphne \
    -b 0.0.0.0 \
    -p 8000 \
    --proxy-headers \
    core.asgi:application
