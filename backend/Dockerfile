# ── Stage 1: install Python deps ──────────────────────────────────────────────
FROM python:3.12-slim AS builder

WORKDIR /app

# System libraries needed for psycopg2, cryptography compilation, and i18n
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    libpq-dev \
    gettext \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

# ── Stage 2: runtime image ────────────────────────────────────────────────────
FROM python:3.12-slim

WORKDIR /app

# Runtime system deps (libpq5 for psycopg2, gosu for entrypoint, gettext for compilemessages)
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    gosu \
    gettext \
    && rm -rf /var/lib/apt/lists/*

# Create a non-root user that will run the application
RUN addgroup --system --gid 1001 app \
    && adduser --system --uid 1001 --ingroup app --no-create-home app

# Copy installed packages from builder
COPY --from=builder /install /usr/local

# Copy application source
COPY . .

# Copy and register entrypoint
COPY scripts/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

# Create writable directories and give only those to the app user.
# Avoid `chown -R app:app /app` — it recursively walks every file in the
# image (source code, Python stdlib, etc.) and adds tens of seconds.
RUN mkdir -p logs sessions staticfiles locales \
    && chown -R app:app logs sessions staticfiles locales

EXPOSE 8000

ENTRYPOINT ["/entrypoint.sh"]
