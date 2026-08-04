"""USD→UZS rate from the Central Bank of Uzbekistan, with Redis/local cache."""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from decimal import Decimal, InvalidOperation

from django.core.cache import cache

logger = logging.getLogger(__name__)

CBU_USD_URL = "https://cbu.uz/uz/arkhiv-kursov-valyut/json/USD/"
CACHE_KEY = "fx:cbu:usd_uzs"
# CBU updates once per business day — refresh a few times a day is enough.
CACHE_TTL_SECONDS = 6 * 60 * 60
FETCH_TIMEOUT_SECONDS = 5


def _parse_cbu_usd_rate(payload: object) -> Decimal | None:
    rows = payload if isinstance(payload, list) else [payload] if isinstance(payload, dict) else []
    for row in rows:
        if not isinstance(row, dict):
            continue
        if str(row.get("Ccy") or "").upper() != "USD":
            continue
        try:
            nominal = Decimal(str(row.get("Nominal") or "1"))
            rate = Decimal(str(row.get("Rate") or "0"))
        except (InvalidOperation, TypeError, ValueError):
            return None
        if nominal <= 0 or rate <= 0:
            return None
        return (rate / nominal).quantize(Decimal("0.0001"))
    return None


def fetch_cbu_usd_uzs_rate() -> Decimal | None:
    try:
        req = urllib.request.Request(
            CBU_USD_URL,
            headers={"User-Agent": "starpay-fx/1.0", "Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT_SECONDS) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
        return _parse_cbu_usd_rate(json.loads(raw))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        logger.warning("cbu usd/uzs fetch failed: %s", exc)
        return None


def _persist_rate(rate: Decimal) -> None:
    try:
        from .models import AppConfigSingleton

        cfg = AppConfigSingleton.objects.filter(singleton_key="default").first()
        if cfg is None:
            return
        if Decimal(cfg.usd_uzs_rate) == rate:
            return
        cfg.usd_uzs_rate = rate
        cfg.save(update_fields=["usd_uzs_rate", "updated_at"])
    except Exception:  # noqa: BLE001
        logger.debug("could not persist usd_uzs_rate", exc_info=True)


def refresh_usd_uzs_rate(*, force: bool = False) -> Decimal | None:
    """Fetch from CBU and cache. Returns None on failure (keeps previous cache)."""
    if not force:
        cached = cache.get(CACHE_KEY)
        if cached is not None:
            try:
                return Decimal(str(cached))
            except (InvalidOperation, TypeError, ValueError):
                pass
    rate = fetch_cbu_usd_uzs_rate()
    if rate is None:
        return None
    cache.set(CACHE_KEY, str(rate), CACHE_TTL_SECONDS)
    _persist_rate(rate)
    return rate


def get_usd_uzs_rate(fallback: Decimal | None = None) -> Decimal:
    """
    Return cached CBU rate; fetch on miss. Falls back to DB/default without hammering CBU.
    """
    cached = cache.get(CACHE_KEY)
    if cached is not None:
        try:
            return Decimal(str(cached))
        except (InvalidOperation, TypeError, ValueError):
            pass

    rate = refresh_usd_uzs_rate(force=True)
    if rate is not None:
        return rate

    if fallback is not None and Decimal(fallback) > 0:
        return Decimal(fallback)

    from .models import AppConfigSingleton

    cfg = AppConfigSingleton.objects.filter(singleton_key="default").first()
    if cfg and Decimal(cfg.usd_uzs_rate) > 0:
        return Decimal(cfg.usd_uzs_rate)
    return Decimal("12500")
