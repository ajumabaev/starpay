"""inPAY (Click / Payme) HTTP adapter."""

from __future__ import annotations

import hashlib
import hmac
import logging
from typing import Any

import httpx
from django.conf import settings

from apps.core.exceptions import ClientError
from apps.core.payment_methods import resolve_inpay_merchant_id, resolve_inpay_merchant_token, resolve_inpay_webhook_secret

logger = logging.getLogger(__name__)


def _base() -> str:
    return getattr(settings, "INPAY_BASE_URL", "https://inpay.uz/api/v1").rstrip("/")


def _merchant_id() -> int:
    raw = resolve_inpay_merchant_id()
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise ClientError("PAYMENT_UNAVAILABLE", "inPAY merchant not configured", 503) from exc


def _merchant_token() -> str:
    token = resolve_inpay_merchant_token()
    if not token:
        raise ClientError("PAYMENT_UNAVAILABLE", "inPAY merchant not configured", 503)
    return token


def get_bearer_token() -> str:
    mid = _merchant_id()
    token = _merchant_token()
    url = f"{_base()}/authorization/"
    with httpx.Client(timeout=20.0) as client:
        resp = client.get(url, params={"merchant_id": mid, "merchant_token": token})
    if resp.status_code >= 400:
        logger.warning("inpay_auth_failed status=%s body=%s", resp.status_code, resp.text[:300])
        raise ClientError("PAYMENT_UNAVAILABLE", "inPAY authorization failed", 503)
    data = resp.json() if resp.content else {}
    bearer = (
        data.get("bearer_token")
        or data.get("token")
        or (data.get("data") or {}).get("bearer_token")
        or ""
    )
    if not bearer:
        raise ClientError("PAYMENT_UNAVAILABLE", "inPAY authorization failed", 503)
    return str(bearer)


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

    bearer = get_bearer_token()
    mid = _merchant_id()
    token = _merchant_token()
    body: dict[str, Any] = {
        "merchant_id": mid,
        "token": token,
        "amount": int(amount_uzs),
        "description": (description or "StarPay")[:200],
        "payment_method": method,
        "callback_url": callback_url,
    }
    if order_id:
        body["order_id"] = order_id

    with httpx.Client(timeout=30.0) as client:
        resp = client.post(
            f"{_base()}/create/",
            headers={"Authorization": f"Bearer {bearer}", "Content-Type": "application/json"},
            json=body,
        )
    if resp.status_code >= 400:
        logger.warning("inpay_create_failed status=%s body=%s", resp.status_code, resp.text[:400])
        raise ClientError("PAYMENT_UNAVAILABLE", "Could not create inPAY payment", 503)

    data = resp.json() if resp.content else {}
    payload = data.get("data") if isinstance(data.get("data"), dict) else data
    pay_url = (
        payload.get("pay_url_link")
        or payload.get("pay_url")
        or (payload.get("pay_links") or {}).get(method)
        or ""
    )
    provider_order_id = str(payload.get("order_id") or payload.get("id") or "")
    if not pay_url:
        raise ClientError("PAYMENT_UNAVAILABLE", "inPAY did not return a pay URL", 503)
    return {
        "pay_url": str(pay_url),
        "provider_ref": provider_order_id,
        "raw": payload,
    }


def verify_webhook_signature(raw_body: str, signature: str) -> bool:
    secret = resolve_inpay_webhook_secret()
    if not secret:
        # If no secret configured, reject (safer than accepting all).
        return False
    digest = hmac.new(secret.encode("utf-8"), raw_body.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(digest, (signature or "").strip())
