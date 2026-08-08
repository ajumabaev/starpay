"""Central-bank FX rates: CBU (USD→UZS) and CBR (USD→RUB), Redis-cached."""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation

from django.core.cache import cache

logger = logging.getLogger(__name__)

CBU_USD_URL = "https://cbu.uz/uz/arkhiv-kursov-valyut/json/USD/"
CBR_DAILY_URL = "https://www.cbr.ru/scripts/XML_daily.asp"

CACHE_KEY_USD_UZS = "fx:cbu:usd_uzs"
CACHE_KEY_USD_RUB = "fx:cbr:usd_rub"
# Banks publish once per business day; hourly refresh catches the new print quickly.
CACHE_TTL_SECONDS = 60 * 60
FETCH_TIMEOUT_SECONDS = 8


def _as_decimal(value: object) -> Decimal | None:
    try:
        raw = str(value or "").strip().replace(",", ".")
        if not raw:
            return None
        return Decimal(raw)
    except (InvalidOperation, TypeError, ValueError):
        return None


def _parse_cbu_usd_rate(payload: object) -> Decimal | None:
    rows = payload if isinstance(payload, list) else [payload] if isinstance(payload, dict) else []
    for row in rows:
        if not isinstance(row, dict):
            continue
        if str(row.get("Ccy") or "").upper() != "USD":
            continue
        nominal = _as_decimal(row.get("Nominal") or "1") or Decimal("0")
        rate = _as_decimal(row.get("Rate") or "0") or Decimal("0")
        if nominal <= 0 or rate <= 0:
            return None
        return (rate / nominal).quantize(Decimal("0.0001"))
    return None


def _parse_cbr_usd_rub(xml_text: str) -> Decimal | None:
    """Parse CBR XML_daily.asp — Value/Nominal for CharCode=USD (RUB per 1 USD)."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return None
    for valute in root.findall("Valute"):
        code = (valute.findtext("CharCode") or "").strip().upper()
        if code != "USD":
            continue
        nominal = _as_decimal(valute.findtext("Nominal") or "1") or Decimal("0")
        # Prefer VunitRate (per 1 unit) when present; else Value / Nominal.
        unit = _as_decimal(valute.findtext("VunitRate") or "")
        if unit is not None and unit > 0:
            return unit.quantize(Decimal("0.0001"))
        value = _as_decimal(valute.findtext("Value") or "0") or Decimal("0")
        if nominal <= 0 or value <= 0:
            return None
        return (value / nominal).quantize(Decimal("0.0001"))
    return None


def _http_get(url: str, *, accept: str = "application/json") -> str | None:
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "starpay-fx/1.1",
                "Accept": accept,
            },
        )
        with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT_SECONDS) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        logger.warning("fx_fetch_failed url=%s err=%s", url, exc)
        return None


def fetch_cbu_usd_uzs_rate() -> Decimal | None:
    raw = _http_get(CBU_USD_URL, accept="application/json")
    if not raw:
        return None
    try:
        return _parse_cbu_usd_rate(json.loads(raw))
    except json.JSONDecodeError as exc:
        logger.warning("cbu usd/uzs json failed: %s", exc)
        return None


def fetch_cbr_usd_rub_rate() -> Decimal | None:
    # CBR serves windows-1251; ElementTree needs unicode — decode carefully.
    try:
        req = urllib.request.Request(
            CBR_DAILY_URL,
            headers={"User-Agent": "starpay-fx/1.1", "Accept": "application/xml,text/xml,*/*"},
        )
        with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT_SECONDS) as resp:
            raw_bytes = resp.read()
        for encoding in ("windows-1251", "utf-8", "cp1251"):
            try:
                text = raw_bytes.decode(encoding)
                break
            except UnicodeDecodeError:
                text = None
        else:
            text = raw_bytes.decode("utf-8", errors="replace")
        return _parse_cbr_usd_rub(text)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        logger.warning("cbr usd/rub fetch failed: %s", exc)
        return None


def _persist_rates(*, usd_uzs: Decimal | None = None, usd_rub: Decimal | None = None) -> None:
    try:
        from .models import AppConfigSingleton

        cfg = AppConfigSingleton.objects.filter(singleton_key="default").first()
        if cfg is None:
            return
        fields: list[str] = []
        if usd_uzs is not None and Decimal(cfg.usd_uzs_rate) != usd_uzs:
            cfg.usd_uzs_rate = usd_uzs
            fields.append("usd_uzs_rate")
        if usd_rub is not None and Decimal(cfg.usd_rub_rate) != usd_rub:
            cfg.usd_rub_rate = usd_rub
            fields.append("usd_rub_rate")
        if fields:
            fields.append("updated_at")
            cfg.save(update_fields=fields)
    except Exception:  # noqa: BLE001
        logger.debug("could not persist fx rates", exc_info=True)


def refresh_usd_uzs_rate(*, force: bool = False) -> Decimal | None:
    if not force:
        cached = cache.get(CACHE_KEY_USD_UZS)
        if cached is not None:
            try:
                return Decimal(str(cached))
            except (InvalidOperation, TypeError, ValueError):
                pass
    rate = fetch_cbu_usd_uzs_rate()
    if rate is None:
        return None
    cache.set(CACHE_KEY_USD_UZS, str(rate), CACHE_TTL_SECONDS)
    _persist_rates(usd_uzs=rate)
    return rate


def refresh_usd_rub_rate(*, force: bool = False) -> Decimal | None:
    if not force:
        cached = cache.get(CACHE_KEY_USD_RUB)
        if cached is not None:
            try:
                return Decimal(str(cached))
            except (InvalidOperation, TypeError, ValueError):
                pass
    rate = fetch_cbr_usd_rub_rate()
    if rate is None:
        return None
    cache.set(CACHE_KEY_USD_RUB, str(rate), CACHE_TTL_SECONDS)
    _persist_rates(usd_rub=rate)
    return rate


def refresh_all_fx_rates(*, force: bool = True) -> dict[str, str | None]:
    """Force-refresh both central-bank rates (Celery beat)."""
    uzs = refresh_usd_uzs_rate(force=force)
    rub = refresh_usd_rub_rate(force=force)
    return {
        "usd_uzs": str(uzs) if uzs is not None else None,
        "usd_rub": str(rub) if rub is not None else None,
    }


def get_usd_uzs_rate(fallback: Decimal | None = None) -> Decimal:
    """Cached CBU USD→UZS; fetch on miss; fall back to DB/default."""
    cached = cache.get(CACHE_KEY_USD_UZS)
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


def get_usd_rub_rate(fallback: Decimal | None = None) -> Decimal:
    """Cached CBR USD→RUB; fetch on miss; fall back to DB/default."""
    cached = cache.get(CACHE_KEY_USD_RUB)
    if cached is not None:
        try:
            return Decimal(str(cached))
        except (InvalidOperation, TypeError, ValueError):
            pass

    rate = refresh_usd_rub_rate(force=True)
    if rate is not None:
        return rate

    if fallback is not None and Decimal(fallback) > 0:
        return Decimal(fallback)

    from .models import AppConfigSingleton

    cfg = AppConfigSingleton.objects.filter(singleton_key="default").first()
    if cfg and Decimal(cfg.usd_rub_rate) > 0:
        return Decimal(cfg.usd_rub_rate)
    return Decimal("90")


# Back-compat alias used by older imports.
CACHE_KEY = CACHE_KEY_USD_UZS
