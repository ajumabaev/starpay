"""Cached system readiness for ops health + frontend maintenance gating.

Heavy checks are memoized briefly so /public/config and enforce_client_access
stay cheap under load.
"""

from __future__ import annotations

import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable

from django.conf import settings
from django.core.cache import cache
from django.db import connection

logger = logging.getLogger(__name__)

# Short TTL: recovers quickly, avoids per-request fan-out.
CACHE_KEY = "core:readiness:v5"
CACHE_TTL_SECONDS = 5
CELERY_TIMEOUT_SECONDS = 0.8


def _ok(detail: str = "") -> dict[str, Any]:
    return {"ok": True, "detail": detail}


def _fail(detail: str) -> dict[str, Any]:
    return {"ok": False, "detail": detail}


def _check_database() -> dict[str, Any]:
    try:
        connection.ensure_connection()
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        return _ok()
    except Exception as exc:  # noqa: BLE001
        return _fail(str(exc.__class__.__name__))


def _check_redis() -> dict[str, Any]:
    try:
        cache.set("core:readiness:ping", "1", timeout=5)
        if cache.get("core:readiness:ping") != "1":
            return _fail("ping_mismatch")
        return _ok()
    except Exception as exc:  # noqa: BLE001
        return _fail(str(exc.__class__.__name__))


def _check_celery() -> dict[str, Any]:
    try:
        from config.celery import app as celery_app

        inspector = celery_app.control.inspect(timeout=CELERY_TIMEOUT_SECONDS)
        pinged = inspector.ping() if inspector is not None else None
        if not pinged:
            return _fail("no_workers")
        return _ok(f"workers={len(pinged)}")
    except Exception as exc:  # noqa: BLE001
        return _fail(str(exc.__class__.__name__))


def _check_env() -> dict[str, Any]:
    missing: list[str] = []
    for key in ("SECRET_KEY", "FERNET_KEY", "INTERNAL_SERVICE_TOKEN", "PUBLIC_ORIGIN"):
        value = (getattr(settings, key, None) or "").strip()
        if not value:
            missing.append(key)
    if missing:
        return _fail("missing:" + ",".join(missing))
    return _ok()


def _check_fragment() -> dict[str, Any]:
    """Live fulfill provider: Fragment wallet seed + session + kill-switch.

    Zero/low balances must NOT fail readiness (unfunded is handled at fulfill time).
    Fulfill tries USDT first, then native TON on the same Fragment wallet.
    """
    try:
        from . import fragment_client
        from .services import execution_enabled

        if not fragment_client.is_configured():
            return _fail("wallet_not_configured")
        if not execution_enabled():
            return _fail("execution_disabled")
        if not fragment_client.has_session():
            return _fail("session_missing")
        try:
            balances = fragment_client.get_wallet_balances()
            usdt = balances.get("balance_usdt")
            ton = balances.get("balance_ton")
            detail = f"usdt={usdt} ton={ton}"
            usdt_empty = usdt is not None and usdt <= 0
            ton_empty = ton is not None and ton <= 0
            if usdt_empty and ton_empty:
                detail += " unfunded"
            elif usdt_empty:
                detail += " usdt_empty(ton_ok)"
            elif ton_empty:
                detail += " ton_empty(usdt_ok)"
            return _ok(detail)
        except Exception as exc:  # noqa: BLE001
            # Seed present + cookies present is enough for readiness; balance is best-effort.
            return _ok(f"session_ok balance_probe={exc.__class__.__name__}")
    except Exception as exc:  # noqa: BLE001
        return _fail(str(exc.__class__.__name__))


def _check_payment_card() -> dict[str, Any]:
    try:
        from .models import PaymentCard

        card = PaymentCard.objects.order_by("id").first()
        if card is None:
            return _fail("not_configured")
        if not (card.number_encrypted or "").strip() and not (card.number or "").strip():
            return _fail("empty_number")
        return _ok()
    except Exception as exc:  # noqa: BLE001
        return _fail(str(exc.__class__.__name__))


def _check_asset() -> dict[str, Any]:
    try:
        from .models import Asset

        if not Asset.objects.filter(symbol="STARS", is_enabled=True).exists():
            return _fail("stars_disabled")
        return _ok()
    except Exception as exc:  # noqa: BLE001
        return _fail(str(exc.__class__.__name__))


def _safe_check(name: str, fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    try:
        return fn()
    except Exception as exc:  # noqa: BLE001
        return _fail(str(exc.__class__.__name__))


def _run_checkers_sequential(
    checkers: dict[str, Callable[[], dict[str, Any]]],
) -> dict[str, dict[str, Any]]:
    return {name: _safe_check(name, fn) for name, fn in checkers.items()}


def _is_executor_unavailable(exc: BaseException) -> bool:
    msg = str(exc).lower()
    return (
        "interpreter shutdown" in msg
        or "cannot schedule new futures" in msg
        or "cannot schedule new futures after" in msg
    )


def _run_checkers(
    checkers: dict[str, Callable[[], dict[str, Any]]],
) -> dict[str, dict[str, Any]]:
    """Parallel when possible; sequential during reload/shutdown (Django autoreload)."""
    if sys.is_finalizing():
        return _run_checkers_sequential(checkers)

    try:
        with ThreadPoolExecutor(max_workers=min(6, max(1, len(checkers)))) as pool:
            futures = {}
            for name, fn in checkers.items():
                futures[pool.submit(fn)] = name

            checks: dict[str, dict[str, Any]] = {}
            for future in as_completed(futures):
                name = futures[future]
                try:
                    checks[name] = future.result()
                except Exception as exc:  # noqa: BLE001
                    if _is_executor_unavailable(exc):
                        checks[name] = _safe_check(name, checkers[name])
                    else:
                        checks[name] = _fail(str(exc.__class__.__name__))
            return checks
    except RuntimeError as exc:
        if _is_executor_unavailable(exc):
            logger.warning("readiness_executor_unavailable — running checks sequentially")
            return _run_checkers_sequential(checkers)
        raise


def _cached_report() -> dict[str, Any] | None:
    try:
        cached = cache.get(CACHE_KEY)
    except Exception:  # noqa: BLE001
        return None
    if isinstance(cached, dict) and "ready" in cached:
        return cached
    return None


def evaluate_readiness(*, force: bool = False) -> dict[str, Any]:
    if not force:
        cached = _cached_report()
        if cached is not None:
            return cached

    # During process teardown (runserver autoreload), prefer last cache over a false
    # maintenance flip from a failed ThreadPoolExecutor.
    if sys.is_finalizing():
        cached = _cached_report()
        if cached is not None:
            return cached

    started = time.monotonic()
    checkers = {
        "database": _check_database,
        "redis": _check_redis,
        "celery": _check_celery,
        "env": _check_env,
        "fragment": _check_fragment,
        "payment_card": _check_payment_card,
        "asset": _check_asset,
    }

    try:
        checks = _run_checkers(checkers)
    except RuntimeError as exc:
        if _is_executor_unavailable(exc):
            cached = _cached_report()
            if cached is not None:
                return cached
            checks = _run_checkers_sequential(checkers)
        else:
            raise

    ready = all(bool(item.get("ok")) for item in checks.values())
    report = {
        "ready": ready,
        "checks": checks,
        "checked_at": time.time(),
        "duration_ms": int((time.monotonic() - started) * 1000),
    }
    try:
        cache.set(CACHE_KEY, report, timeout=CACHE_TTL_SECONDS)
    except Exception:  # noqa: BLE001
        logger.debug("readiness_cache_set_failed", exc_info=True)
    return report


def is_system_ready(*, force: bool = False) -> bool:
    return bool(evaluate_readiness(force=force).get("ready"))


def evaluate_infra() -> dict[str, Any]:
    """Cheap liveness subset for Docker/Caddy (DB + Redis only)."""
    checks = {"database": _check_database(), "redis": _check_redis()}
    ready = all(bool(item.get("ok")) for item in checks.values())
    return {"ready": ready, "checks": checks}


def invalidate_readiness_cache() -> None:
    try:
        cache.delete(CACHE_KEY)
    except Exception:  # noqa: BLE001
        pass
