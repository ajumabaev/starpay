"""inPAY (Click / Payme) HTTP adapter."""

from __future__ import annotations

import hashlib
import hmac
import logging
from typing import Any

import httpx
from django.conf import settings
from django.core.cache import cache

from apps.core.exceptions import ClientError
from apps.core.payment_methods import resolve_inpay_merchant_id, resolve_inpay_merchant_token, resolve_inpay_webhook_secret

logger = logging.getLogger(__name__)

BEARER_CACHE_TTL = 600
PROBE_CACHE_KEY = "inpay:probe:v1"
# Positive: remember "up" across sheet opens without re-probing.
PROBE_CACHE_TTL = 300
# Negative: brief cool-down after real failure, then UI becomes optimistic again.
PROBE_NEGATIVE_TTL = 60
INVOICE_TTL_SECONDS = 25 * 60

# Create/auth failures that mean Click/Payme should be treated as down.
_DOWN_ERROR_CODES = frozenset(
    {
        "MERCHANT_INACTIVE",
        "MERCHANT_BLOCKED",
        "MERCHANT_DISABLED",
        "UNAUTHORIZED",
        "AUTH_FAILED",
        "FORBIDDEN",
    }
)

# inPAY error_code → (ClientError code, http status)
_CREATE_ERROR_MAP: dict[str, tuple[str, int]] = {
    "AMOUNT_TOO_LOW": ("AMOUNT_TOO_LOW", 400),
    "CALLBACK_NOT_WHITELISTED": ("PAYMENT_CALLBACK_BLOCKED", 503),
    "MERCHANT_INACTIVE": ("PAYMENT_UNAVAILABLE", 503),
    "MERCHANT_BLOCKED": ("PAYMENT_UNAVAILABLE", 503),
    "MERCHANT_DISABLED": ("PAYMENT_UNAVAILABLE", 503),
    "UNAUTHORIZED": ("PAYMENT_UNAVAILABLE", 503),
    "AUTH_FAILED": ("PAYMENT_UNAVAILABLE", 503),
    "FORBIDDEN": ("PAYMENT_UNAVAILABLE", 503),
    "INVALID_PAYMENT_METHOD": ("INVALID_PAYMENT_METHOD", 400),
    "PAYMENT_METHOD_DISABLED": ("PAYMENT_UNAVAILABLE", 503),
}


def _alert_inpay(*, kind: str, text: str, ttl_sec: int = 30 * 60) -> None:
    """Throttled ops ping for inPAY misconfig / money risk. Never raises."""
    try:
        from apps.core.ops_alerts import enqueue_ops_loss_alert

        enqueue_ops_loss_alert(kind=f"inpay:{kind}"[:160], text=text, ttl_sec=ttl_sec)
    except Exception:  # noqa: BLE001
        logger.exception("inpay_ops_alert_failed kind=%s", kind)


def _base() -> str:
    return getattr(settings, "INPAY_BASE_URL", "https://inpay.uz/api/v1").rstrip("/")


def _merchant_id() -> str:
    """inPAY treats merchant_id as a string — leading zeros matter (e.g. 00876 ≠ 876)."""
    raw = (resolve_inpay_merchant_id() or "").strip()
    if not raw:
        raise ClientError("PAYMENT_UNAVAILABLE", "inPAY merchant not configured", 503)
    return raw


def _merchant_token() -> str:
    token = resolve_inpay_merchant_token()
    if not token:
        raise ClientError("PAYMENT_UNAVAILABLE", "inPAY merchant not configured", 503)
    return token


def _bearer_cache_key(mid: str) -> str:
    return f"inpay:bearer:{mid}"


def invalidate_bearer_cache() -> None:
    mid = (resolve_inpay_merchant_id() or "").strip()
    if mid:
        cache.delete(_bearer_cache_key(mid))


def get_bearer_token(*, force_refresh: bool = False) -> str:
    mid = _merchant_id()
    cache_key = _bearer_cache_key(mid)
    if not force_refresh:
        cached = cache.get(cache_key)
        if cached:
            return str(cached)

    token = _merchant_token()
    url = f"{_base()}/authorization/"
    try:
        with httpx.Client(timeout=12.0) as client:
            resp = client.get(url, params={"merchant_id": mid, "merchant_token": token})
    except httpx.TimeoutException as exc:
        invalidate_bearer_cache()
        mark_probe_down(reason="auth_timeout")
        _alert_inpay(
            kind="auth_timeout",
            text=(
                "🔐 inPAY authorization timed out\n"
                f"Merchant: {mid}\n"
                "Click/Payme checkout will fail until inPAY responds."
            ),
            ttl_sec=10 * 60,
        )
        raise ClientError("PAYMENT_UNAVAILABLE", "inPAY authorization timed out", 503) from exc
    except httpx.HTTPError as exc:
        invalidate_bearer_cache()
        mark_probe_down(reason="auth_network")
        _alert_inpay(
            kind="auth_network",
            text=(
                "🔐 inPAY authorization network error\n"
                f"Merchant: {mid}\n"
                f"Error: {str(exc)[:200]}"
            ),
            ttl_sec=10 * 60,
        )
        raise ClientError("PAYMENT_UNAVAILABLE", "inPAY authorization failed", 503) from exc

    if resp.status_code >= 400:
        logger.warning("inpay_auth_failed status=%s body=%s", resp.status_code, resp.text[:300])
        invalidate_bearer_cache()
        mark_probe_down(reason=f"auth_http_{resp.status_code}")
        _alert_inpay(
            kind=f"auth_http_{resp.status_code}",
            text=(
                "🔐 inPAY authorization failed\n"
                f"Merchant: {mid}\n"
                f"HTTP: {resp.status_code}\n"
                f"Body: {(resp.text or '')[:240]}\n"
                "Check merchant_id / merchant_token in admin or .env."
            ),
            ttl_sec=15 * 60,
        )
        raise ClientError("PAYMENT_UNAVAILABLE", "inPAY authorization failed", 503)
    data = resp.json() if resp.content else {}
    bearer = (
        data.get("bearer_token")
        or data.get("token")
        or (data.get("data") or {}).get("bearer_token")
        or ""
    )
    if not bearer:
        invalidate_bearer_cache()
        mark_probe_down(reason="auth_empty_token")
        _alert_inpay(
            kind="auth_empty_token",
            text=(
                "🔐 inPAY auth returned empty bearer token\n"
                f"Merchant: {mid}\n"
                "Check inPAY credentials / account status."
            ),
            ttl_sec=15 * 60,
        )
        raise ClientError("PAYMENT_UNAVAILABLE", "inPAY authorization failed", 503)
    cache.set(cache_key, str(bearer), BEARER_CACHE_TTL)
    # Live auth succeeded — lazy health: mark up without a separate probe job.
    mark_probe_ok(reason="auth_ok")
    return str(bearer)


def _unwrap_payload(data: dict[str, Any]) -> dict[str, Any]:
    nested = data.get("data")
    if isinstance(nested, dict):
        return nested
    return data


def _raise_create_error(resp: httpx.Response) -> None:
    body_text = resp.text[:400] if resp.text else ""
    error_code = ""
    message = "Could not create inPAY payment"
    details: dict[str, Any] = {}
    try:
        data = resp.json() if resp.content else {}
        if isinstance(data, dict):
            error_code = str(data.get("error_code") or data.get("code") or "").upper()
            message = str(data.get("message") or message)
            details = data.get("details") if isinstance(data.get("details"), dict) else {}
    except Exception:  # noqa: BLE001
        pass

    if error_code in _DOWN_ERROR_CODES:
        mark_probe_down(reason=error_code.lower())

    if error_code == "CALLBACK_NOT_WHITELISTED":
        mark_probe_down(reason="callback_not_whitelisted")
        _alert_inpay(
            kind="callback_not_whitelisted",
            text=(
                "🚨 inPAY callback domain not whitelisted\n"
                f"Domain: {details.get('callback_domain') or '—'}\n"
                f"Merchant domain: {details.get('merchant_domain') or '—'}\n"
                f"Add URL: {details.get('add_url') or 'https://inpay.uz/merchant/whitelist/'}\n"
                f"PUBLIC_ORIGIN callback must be allowed or Click/Payme webhooks will never settle."
            ),
            ttl_sec=60 * 60,
        )
    elif error_code in _DOWN_ERROR_CODES or resp.status_code >= 500:
        _alert_inpay(
            kind=f"create_{error_code or resp.status_code}",
            text=(
                "💳 inPAY create payment failed\n"
                f"HTTP: {resp.status_code}\n"
                f"Code: {error_code or '—'}\n"
                f"Message: {message[:240]}\n"
                f"Body: {body_text[:240]}"
            ),
            ttl_sec=15 * 60,
        )

    logger.warning(
        "inpay_create_failed status=%s code=%s body=%s",
        resp.status_code,
        error_code or "-",
        body_text,
    )
    mapped_code, mapped_status = _CREATE_ERROR_MAP.get(error_code, ("PAYMENT_UNAVAILABLE", 503))
    # Keep user-facing copy generic for infra failures; surface amount/method issues.
    if mapped_code in {"AMOUNT_TOO_LOW", "INVALID_PAYMENT_METHOD"}:
        client_msg = message[:180] or mapped_code
    elif mapped_code == "PAYMENT_CALLBACK_BLOCKED":
        client_msg = "Payments are temporarily unavailable"
    else:
        client_msg = "Could not create inPAY payment"
    raise ClientError(mapped_code, client_msg, mapped_status)


def create_payment(
    *,
    amount_uzs: int,
    payment_method: str,
    callback_url: str,
    description: str,
    order_id: str | None = None,
) -> dict[str, Any]:
    """Create inPAY invoice. payment_method: click | payme."""
    if amount_uzs < 1000:
        raise ClientError("AMOUNT_TOO_LOW", "Minimum amount for Click/Payme is 1000 UZS", 400)
    method = payment_method.strip().lower()
    if method not in {"click", "payme"}:
        raise ClientError("INVALID_PAYMENT_METHOD", "Unsupported inPAY method", 400)

    callback = (callback_url or "").strip()
    if not callback.startswith("https://") and not callback.startswith("http://"):
        _alert_inpay(
            kind="callback_url_invalid",
            text=(
                "🚨 inPAY create blocked: invalid callback_url\n"
                f"Value: {(callback_url or '')[:200] or '—'}\n"
                "Set PUBLIC_ORIGIN to a public https origin so webhooks can settle."
            ),
            ttl_sec=60 * 60,
        )
        raise ClientError("PAYMENT_UNAVAILABLE", "Payment callback is not configured", 503)

    bearer = get_bearer_token()
    mid = _merchant_id()
    token = _merchant_token()
    body: dict[str, Any] = {
        "merchant_id": mid,
        "token": token,
        "amount": int(amount_uzs),
        "description": (description or "StarPay")[:200],
        "payment_method": method,
        "callback_url": callback,
    }
    if order_id:
        body["order_id"] = order_id

    try:
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(
                f"{_base()}/create/",
                headers={"Authorization": f"Bearer {bearer}", "Content-Type": "application/json"},
                json=body,
            )
            # Stale bearer → refresh once and retry.
            if resp.status_code in {401, 403}:
                bearer = get_bearer_token(force_refresh=True)
                resp = client.post(
                    f"{_base()}/create/",
                    headers={"Authorization": f"Bearer {bearer}", "Content-Type": "application/json"},
                    json=body,
                )
    except httpx.TimeoutException as exc:
        mark_probe_down(reason="create_timeout")
        _alert_inpay(
            kind="create_timeout",
            text=(
                "💳 inPAY create timed out\n"
                f"Method: {method}\n"
                f"Amount: {amount_uzs} UZS\n"
                f"Order: {(order_id or '')[:40] or '—'}"
            ),
            ttl_sec=10 * 60,
        )
        raise ClientError("PAYMENT_UNAVAILABLE", "inPAY create timed out", 503) from exc
    except httpx.HTTPError as exc:
        mark_probe_down(reason="create_network")
        _alert_inpay(
            kind="create_network",
            text=(
                "💳 inPAY create network error\n"
                f"Method: {method}\n"
                f"Error: {str(exc)[:200]}"
            ),
            ttl_sec=10 * 60,
        )
        raise ClientError("PAYMENT_UNAVAILABLE", "Could not create inPAY payment", 503) from exc

    if resp.status_code >= 400:
        _raise_create_error(resp)

    data = resp.json() if resp.content else {}
    if isinstance(data, dict) and data.get("success") is False:
        _raise_create_error(resp)

    payload = _unwrap_payload(data) if isinstance(data, dict) else {}
    pay_url = (
        payload.get("pay_url_link")
        or payload.get("pay_url")
        or (payload.get("pay_links") or {}).get(method)
        or ""
    )
    provider_order_id = str(payload.get("order_id") or payload.get("id") or "")
    if not pay_url:
        _alert_inpay(
            kind="create_empty_pay_url",
            text=(
                "💳 inPAY create returned no pay_url\n"
                f"Method: {method}\n"
                f"Amount: {amount_uzs} UZS\n"
                f"Order: {(order_id or '')[:40] or '—'}\n"
                f"Payload keys: {list(payload.keys())[:20]}"
            ),
            ttl_sec=15 * 60,
        )
        raise ClientError("PAYMENT_UNAVAILABLE", "inPAY did not return a pay URL", 503)
    mark_probe_ok(reason="create_ok", click=(method == "click"), payme=(method == "payme"))
    return {
        "pay_url": str(pay_url),
        "provider_ref": provider_order_id,
        "raw": payload,
        "ttl_seconds": INVOICE_TTL_SECONDS,
    }


def get_transaction(order_id: str) -> dict[str, Any] | None:
    """Fetch transaction by inPAY order_id. None on network/parse failure."""
    cleaned = (order_id or "").strip()
    if not cleaned:
        return None
    try:
        bearer = get_bearer_token()
        with httpx.Client(timeout=10.0) as client:
            resp = client.get(
                f"{_base()}/transactions/",
                params={"order_id": cleaned},
                headers={"Authorization": f"Bearer {bearer}", "Accept": "application/json"},
            )
        if resp.status_code >= 400:
            logger.info("inpay_tx_status_http status=%s order=%s", resp.status_code, cleaned[:40])
            return None
        data = resp.json() if resp.content else {}
        if not isinstance(data, dict):
            return None
        if data.get("success") is False:
            return None
        payload = _unwrap_payload(data)
        observe_transaction_result(ok=True, reason="tx_ok")
        return payload
    except Exception:  # noqa: BLE001
        logger.info("inpay_tx_status_failed order=%s", cleaned[:40], exc_info=True)
        return None


def transaction_status(order_id: str) -> str | None:
    """Return normalized status: pending | success | failed | None if unknown."""
    payload = get_transaction(order_id)
    if not payload:
        return None
    status = str(payload.get("status") or "").strip().lower()
    if status in {"success", "paid", "succeeded"} or payload.get("is_paid"):
        return "success"
    if status in {"failed", "cancelled", "canceled", "expired", "error"}:
        return "failed"
    if status in {"pending", "waiting", "created", "active", "new"}:
        return "pending"
    if status:
        return status
    return None


def invoice_still_payable(*, provider_ref: str, local_payment_id: str | None = None) -> bool | None:
    """
    True = still open for payment.
    False = dead (paid/failed/expired at provider).
    None = could not verify remotely.
    """
    for candidate in (provider_ref, local_payment_id or ""):
        status = transaction_status(candidate)
        if status == "pending":
            return True
        if status in {"success", "failed"}:
            return False
    return None


def fetch_merchant() -> dict[str, Any] | None:
    try:
        bearer = get_bearer_token()
        with httpx.Client(timeout=10.0) as client:
            resp = client.get(
                f"{_base()}/merchant/",
                headers={"Authorization": f"Bearer {bearer}", "Accept": "application/json"},
            )
        if resp.status_code >= 400:
            return None
        data = resp.json() if resp.content else {}
        if not isinstance(data, dict) or data.get("success") is False:
            return None
        return _unwrap_payload(data)
    except Exception:  # noqa: BLE001
        logger.info("inpay_merchant_fetch_failed", exc_info=True)
        return None


def _methods_from_merchant(merchant: dict[str, Any] | None) -> tuple[bool, bool]:
    """Parse merchant payload for Click/Payme enablement. Default both on if unclear."""
    if not merchant:
        return True, True

    enabled: set[str] = set()
    disabled: set[str] = set()

    def _consider(name: str, on: bool) -> None:
        key = name.strip().lower()
        if key in {"click", "payme"}:
            (enabled if on else disabled).add(key)

    for key in ("payment_methods", "methods", "enabled_methods", "available_methods"):
        raw = merchant.get(key)
        if isinstance(raw, list):
            for item in raw:
                if isinstance(item, str):
                    _consider(item, True)
                elif isinstance(item, dict):
                    name = str(item.get("id") or item.get("method") or item.get("name") or "")
                    active = item.get("enabled", item.get("active", item.get("available", True)))
                    _consider(name, bool(active))
        elif isinstance(raw, dict):
            for name, val in raw.items():
                if isinstance(val, bool):
                    _consider(str(name), val)
                elif isinstance(val, dict):
                    active = val.get("enabled", val.get("active", val.get("available", True)))
                    _consider(str(name), bool(active))

    for flag_key, method in (
        ("click_enabled", "click"),
        ("payme_enabled", "payme"),
        ("is_click_enabled", "click"),
        ("is_payme_enabled", "payme"),
    ):
        if flag_key in merchant:
            _consider(method, bool(merchant.get(flag_key)))

    click = "click" not in disabled and (not enabled or "click" in enabled)
    payme = "payme" not in disabled and (not enabled or "payme" in enabled)
    return click, payme


def default_probe(*, ok: bool, click: bool, payme: bool, reason: str = "") -> dict[str, Any]:
    return {"ok": ok, "click": click, "payme": payme, "reason": reason}


def get_cached_probe() -> dict[str, Any] | None:
    cached = cache.get(PROBE_CACHE_KEY)
    return cached if isinstance(cached, dict) else None


def set_probe(result: dict[str, Any], *, ttl: int | None = None) -> dict[str, Any]:
    payload = {
        "ok": bool(result.get("ok")),
        "click": bool(result.get("click")),
        "payme": bool(result.get("payme")),
        "reason": str(result.get("reason") or "")[:120],
    }
    expire = PROBE_CACHE_TTL if payload["ok"] else PROBE_NEGATIVE_TTL
    if ttl is not None:
        expire = ttl
    cache.set(PROBE_CACHE_KEY, payload, expire)
    return payload


def mark_probe_down(*, reason: str) -> None:
    set_probe(default_probe(ok=False, click=False, payme=False, reason=reason), ttl=PROBE_NEGATIVE_TTL)


def mark_probe_ok(
    *,
    reason: str = "ok",
    click: bool | None = None,
    payme: bool | None = None,
) -> None:
    """Lazy health from a real successful inPAY call (auth/create/status)."""
    prev = get_cached_probe() or {}
    click_on = bool(prev.get("click", True))
    payme_on = bool(prev.get("payme", True))
    if click is None and payme is None:
        click_on = True
        payme_on = True
    else:
        if click is True:
            click_on = True
        if payme is True:
            payme_on = True
    set_probe(default_probe(ok=True, click=click_on, payme=payme_on, reason=reason))


def observe_transaction_result(*, ok: bool, reason: str = "") -> None:
    """Update lazy health after GET /transactions (reuse path)."""
    if ok:
        mark_probe_ok(reason=reason or "tx_ok")


def probe_health(*, force: bool = False) -> dict[str, Any]:
    """Return cached lazy health only. No periodic live probe.

    Health is updated by real auth/create outcomes via mark_probe_ok/down.
    ``force`` kept for call-site compat (ignored — no extra HTTP).
    """
    del force  # unused; health is lazy from real requests
    cached = get_cached_probe()
    if cached is not None:
        return cached
    from apps.core.payment_methods import inpay_configured

    if not inpay_configured():
        return default_probe(ok=False, click=False, payme=False, reason="not_configured")
    # No cache yet → optimistic; next real checkout will confirm.
    return default_probe(ok=True, click=True, payme=True, reason="optimistic")


def verify_hmac_body_signature(raw_body: str, signature: str, *, secret: str) -> bool:
    """SDK-style: HMAC-SHA256(raw body) in X-InPAY-Signature."""
    candidate = (signature or "").strip()
    if not candidate or not secret:
        return False
    if candidate.lower().startswith("sha256="):
        candidate = candidate[7:].strip()
    digest = hmac.new(secret.encode("utf-8"), raw_body.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(digest, candidate)


def verify_cabinet_salt_signature(payload: dict[str, Any], *, secret: str) -> bool:
    """Cabinet docs: sha256(order_id + amount + status + SALT) in JSON ``signature``."""
    if not secret or not isinstance(payload, dict):
        return False
    received = str(payload.get("signature") or "").strip()
    if not received:
        return False
    if received.lower().startswith("sha256="):
        received = received[7:].strip()
    order_id = str(payload.get("order_id") or payload.get("merchant_order_id") or "")
    status = str(payload.get("status") or "")
    amount = payload.get("amount")
    if amount is None:
        amount = payload.get("sum") or payload.get("paid_amount")
    amount_forms: list[str] = []
    if amount is None:
        amount_forms.append("")
    else:
        amount_forms.append(str(amount))
        try:
            from decimal import Decimal

            dec = Decimal(str(amount))
            if dec == dec.to_integral_value():
                amount_forms.append(str(int(dec)))
            normalized = format(dec, "f")
            if normalized not in amount_forms:
                amount_forms.append(normalized)
        except Exception:  # noqa: BLE001
            pass
    for amount_s in dict.fromkeys(amount_forms):
        digest = hashlib.sha256(f"{order_id}{amount_s}{status}{secret}".encode("utf-8")).hexdigest()
        if hmac.compare_digest(digest, received):
            return True
    return False


def verify_webhook_signature(
    raw_body: str,
    signature: str,
    *,
    payload: dict[str, Any] | None = None,
) -> bool:
    """True when configured secret matches HMAC header and/or cabinet body SALT signature."""
    secret = resolve_inpay_webhook_secret()
    if not secret:
        return False
    if verify_hmac_body_signature(raw_body, signature, secret=secret):
        return True
    if payload and verify_cabinet_salt_signature(payload, secret=secret):
        return True
    # Body may nest fields under ``data``.
    if payload and isinstance(payload.get("data"), dict):
        return verify_cabinet_salt_signature(payload["data"], secret=secret)
    return False


def remote_paid_payload(*order_ids: str) -> dict[str, Any] | None:
    """Return transaction payload only when inPAY API reports paid (merchant auth)."""
    for candidate in order_ids:
        cleaned = (candidate or "").strip()
        if not cleaned:
            continue
        payload = get_transaction(cleaned)
        if not payload:
            continue
        status = str(payload.get("status") or "").strip().lower()
        if status in {"success", "paid", "succeeded"} or payload.get("is_paid"):
            return payload
    return None
