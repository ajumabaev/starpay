"""Production secret validation — fail fast before serving traffic."""

from __future__ import annotations

from django.core.exceptions import ImproperlyConfigured

from config import env as envcfg

_INSECURE_MARKERS = ("change-me", "unsafe-dev", "password", "secret", "starpay")


def _looks_insecure(value: str) -> bool:
    raw = (value or "").strip().lower()
    if not raw or len(raw) < 16:
        return True
    return any(marker in raw for marker in _INSECURE_MARKERS)


def validate_production_secrets() -> None:
    if not envcfg.is_production():
        return
    checks = {
        "SECRET_KEY": envcfg.env("SECRET_KEY"),
        "FERNET_KEY": envcfg.env("FERNET_KEY"),
        "INTERNAL_SERVICE_TOKEN": envcfg.env("INTERNAL_SERVICE_TOKEN"),
        "POSTGRES_PASSWORD": envcfg.env("POSTGRES_PASSWORD"),
        "REDIS_PASSWORD": envcfg.env("REDIS_PASSWORD"),
    }
    bad = [name for name, value in checks.items() if _looks_insecure(value)]
    if bad:
        raise ImproperlyConfigured(f"Refusing to start in production — weak or missing secrets: {', '.join(bad)}")
