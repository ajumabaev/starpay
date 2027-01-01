from __future__ import annotations

import os
from urllib.parse import urlparse


def env(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


def environment_name() -> str:
    value = env("ENVIRONMENT", "development").lower()
    return value if value in {"development", "production"} else "development"


def is_production() -> bool:
    return environment_name() == "production"


def debug_enabled() -> bool:
    return not is_production()


def public_origin() -> str:
    return env("PUBLIC_ORIGIN", "http://127.0.0.1").rstrip("/")


def webapp_entry_url() -> str:
    """Mini App entry — locale-less /shop; the frontend proxy resolves the locale."""
    origin = public_origin()
    # Drop any trailing /{locale} or /{locale}/shop already present in PUBLIC_ORIGIN.
    for tail in ("/en/shop", "/ru/shop", "/uz/shop", "/en", "/ru", "/uz"):
        if origin.endswith(tail):
            origin = origin[: -len(tail)]
            break
    return f"{origin.rstrip('/')}/shop"


def allowed_hosts() -> list[str]:
    host = urlparse(public_origin()).hostname or "127.0.0.1"
    hosts = ["127.0.0.1", "localhost", "backend", host]
    # Parent Caddy serves www. on the same site block. Without this, www returns 400.
    if host and not host.startswith("www."):
        hosts.append(f"www.{host}")
    extra = env("ALLOWED_HOSTS_EXTRA", "")
    if extra:
        hosts.extend(part.strip() for part in extra.split(",") if part.strip())
    if not is_production():
        # Dev tunnels (cloudflared, ngrok, …) — set PUBLIC_ORIGIN to the tunnel URL when possible.
        hosts.extend([".trycloudflare.com", ".ngrok-free.app", ".ngrok.io", ".loca.lt"])
    return list(dict.fromkeys(hosts))


def csrf_trusted_origins() -> list[str]:
    origin = public_origin()
    parsed = urlparse(origin)
    hosts: set[str] = set()
    hostname = parsed.hostname
    if not hostname:
        return sorted(hosts)

    hosts.add(origin)
    # Cloudflare (and other TLS terminators) serve https while origin may be http.
    hosts.add(f"https://{hostname}")
    if not is_production():
        hosts.add(f"http://{hostname}")

    if parsed.port and parsed.port not in (80, 443):
        hosts.add(f"{parsed.scheme}://{hostname}:{parsed.port}")
        hosts.add(f"https://{hostname}:{parsed.port}")
        if not is_production():
            hosts.add(f"http://{hostname}:{parsed.port}")

    if hostname == "127.0.0.1":
        hosts.add(origin.replace("127.0.0.1", "localhost"))
        hosts.add(f"https://localhost")
        if not is_production():
            hosts.add(f"http://localhost")
    elif hostname == "localhost":
        hosts.add(origin.replace("localhost", "127.0.0.1"))
        hosts.add(f"https://127.0.0.1")
        if not is_production():
            hosts.add(f"http://127.0.0.1")

    return sorted(hosts)


def redis_url() -> str:
    explicit = env("REDIS_URL")
    if explicit:
        return explicit
    password = env("REDIS_PASSWORD")
    if password:
        return f"redis://:{password}@redis:6379/0"
    return "redis://redis:6379/0"


def database_settings() -> dict:
    # CONN_MAX_AGE: reuse sockets under gthread/celery without holding forever.
    # Keep pool small — default Postgres max_connections is ~100 and we run
    # gunicorn + celery + beat + monitor + bot against the same instance.
    try:
        conn_max_age = int(env("DJANGO_CONN_MAX_AGE", "60") or "60")
    except ValueError:
        conn_max_age = 60
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("POSTGRES_DB", "starpay"),
        "USER": env("POSTGRES_USER", "starpay"),
        "PASSWORD": env("POSTGRES_PASSWORD", "starpay"),
        "HOST": env("POSTGRES_HOST", "db"),
        "PORT": env("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": max(0, conn_max_age),
        "CONN_HEALTH_CHECKS": True,
        "OPTIONS": {
            "connect_timeout": 5,
        },
    }


def admin_url_path() -> str:
    """Single path segment for Django admin, e.g. admin or admin-x7k2."""
    raw = env("DJANGO_ADMIN_URL_PATH", "admin").strip().strip("/")
    if not raw or "/" in raw or raw.startswith("."):
        return "admin"
    return raw


# Hardcoded product defaults (not .env).
TIME_ZONE = "UTC"
DEFAULT_CURRENCY = "USD"
TELEGRAM_INIT_DATA_TTL_SECONDS = 300
