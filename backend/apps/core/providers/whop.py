"""Whop checkout (international card) adapter."""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any

import httpx
from django.conf import settings

from apps.core.exceptions import ClientError
from apps.core.payment_methods import resolve_whop_api_key, resolve_whop_company_id

logger = logging.getLogger(__name__)


def _headers() -> dict[str, str]:
    key = resolve_whop_api_key()
    if not key:
        raise ClientError("PAYMENT_UNAVAILABLE", "Whop not configured", 503)
    return {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }


def _base() -> str:
    return getattr(settings, "WHOP_API_BASE", "https://api.whop.com/api/v1").rstrip("/")


def create_checkout(
    *,
    amount_usd: Decimal,
    metadata: dict[str, str],
    redirect_url: str,
) -> dict[str, Any]:
    company_id = resolve_whop_company_id()
    if not company_id:
        raise ClientError("PAYMENT_UNAVAILABLE", "Whop not configured", 503)

    price = float(amount_usd.quantize(Decimal("0.01")))
    if price < 0.5:
        raise ClientError("AMOUNT_TOO_LOW", "Minimum card payment is $0.50", 400)

    body = {
        "company_id": company_id,
        "mode": "payment",
        "redirect_url": redirect_url,
        "metadata": metadata,
        "plan": {
            "company_id": company_id,
            "initial_price": price,
            "plan_type": "one_time",
            "currency": "usd",
        },
    }

    with httpx.Client(timeout=30.0) as client:
        resp = client.post(
            f"{_base()}/checkout_configurations",
            headers=_headers(),
            json=body,
        )
    if resp.status_code >= 400:
        logger.warning("whop_checkout_failed status=%s body=%s", resp.status_code, resp.text[:400])
        raise ClientError("PAYMENT_UNAVAILABLE", "Could not create Whop checkout", 503)

    data = resp.json() if resp.content else {}
    pay_url = data.get("purchase_url") or ""
    if not pay_url and data.get("plan", {}).get("id"):
        pay_url = f"https://whop.com/checkout/{data['plan']['id']}"
    provider_ref = str(data.get("id") or "")
    if not pay_url:
        raise ClientError("PAYMENT_UNAVAILABLE", "Whop did not return a checkout URL", 503)
    return {"pay_url": str(pay_url), "provider_ref": provider_ref, "raw": data}
