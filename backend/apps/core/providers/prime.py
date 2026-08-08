"""PrimePayments API v2 adapter (RUB cards / SBP)."""

from __future__ import annotations

import hashlib
import hmac
import logging
from decimal import Decimal
from typing import Any
from urllib.parse import urlencode

import httpx
from django.conf import settings

from apps.core.exceptions import ClientError
from apps.core.payment_methods import resolve_prime_project_id, resolve_prime_secret1, resolve_prime_secret2

logger = logging.getLogger(__name__)


def _api_url() -> str:
    return getattr(settings, "PRIME_API_URL", "https://pay.primepayments.io/API/v2/")


def _project() -> str:
    project = resolve_prime_project_id()
    if not project:
        raise ClientError("PAYMENT_UNAVAILABLE", "PrimePayments not configured", 503)
    return project


def _secret1() -> str:
    secret = resolve_prime_secret1()
    if not secret:
        raise ClientError("PAYMENT_UNAVAILABLE", "PrimePayments not configured", 503)
    return secret


def _secret2() -> str:
    return resolve_prime_secret2()


def _sign(*parts: str) -> str:
    raw = "".join(parts)
    return hashlib.md5(raw.encode("utf-8")).hexdigest()


def init_payment(
    *,
    sum_rub: Decimal,
    inner_id: str,
    email: str,
    comment: str = "StarPay",
    pay_way: str = "1",
) -> dict[str, Any]:
    project = _project()
    secret1 = _secret1()
    action = "initPayment"
    sum_str = f"{sum_rub.quantize(Decimal('0.01'))}"
    currency = "RUB"
    email = (email or "").strip() or "noreply@starpay.local"
    inner_id = (inner_id or "1")[:500]
    pay_way = str(pay_way or "1")

    sign = _sign(secret1, action, project, sum_str, currency, inner_id, email, pay_way)
    form = {
        "action": action,
        "project": project,
        "sum": sum_str,
        "currency": currency,
        "innerID": inner_id,
        "email": email,
        "payWay": pay_way,
        "comment": (comment or "StarPay")[:50],
        "needFailNotice": "1",
        "sign": sign,
    }

    with httpx.Client(timeout=30.0) as client:
        resp = client.post(
            _api_url(),
            content=urlencode(form),
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
    if resp.status_code >= 400:
        logger.warning("prime_init_failed status=%s body=%s", resp.status_code, resp.text[:400])
        raise ClientError("PAYMENT_UNAVAILABLE", "Could not create PrimePayments order", 503)

    try:
        data = resp.json()
    except Exception as exc:
        raise ClientError("PAYMENT_UNAVAILABLE", "Invalid PrimePayments response", 503) from exc

    if str(data.get("status", "")).upper() != "OK":
        msg = str(data.get("result") or "PrimePayments error")
        logger.warning("prime_init_error result=%s", msg[:200])
        raise ClientError("PAYMENT_UNAVAILABLE", msg[:180], 503)

    pay_url = str(data.get("result") or "")
    provider_ref = str(data.get("order_id") or "")
    if not pay_url:
        raise ClientError("PAYMENT_UNAVAILABLE", "PrimePayments did not return a pay URL", 503)
    return {"pay_url": pay_url, "provider_ref": provider_ref, "raw": data}


def verify_payed_sign(
    *,
    order_id: str,
    pay_way: str,
    inner_id: str,
    sum_value: str,
    webmaster_profit: str,
    sign: str,
) -> bool:
    secret2 = _secret2()
    if not secret2:
        return False
    expected = _sign(
        secret2,
        str(order_id),
        str(pay_way),
        str(inner_id),
        str(sum_value),
        str(webmaster_profit),
    )
    return hmac.compare_digest(expected, (sign or "").strip().lower())
