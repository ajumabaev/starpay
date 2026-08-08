"""Fulfill gift BuyOrders: Fragment Stars top-up (min 50) + Telethon SendStarsForm."""

from __future__ import annotations

import logging
from typing import Any

from .exceptions import ClientError
from .fragment_client import purchase_stars
from .models import BuyOrder
from .telethon_gifts import (
    MAX_FRAGMENT_TOPUP_ATTEMPTS,
    fragment_purchase_amount,
    get_telethon_star_balance,
    refresh_account_identity,
    send_telegram_gift_via_telethon,
    wait_for_star_balance,
)

logger = logging.getLogger(__name__)


def _gift_ops_account():
    from .services import get_gift_ops_account

    return get_gift_ops_account()


def _order_gift_fields(order: BuyOrder) -> dict[str, Any]:
    meta = order.metadata or {}
    snap = order.stonfi_raw or {}
    gift = dict(snap.get("gift") or {})
    return {
        "gift_id": str(gift.get("telegram_gift_id") or meta.get("telegram_gift_id") or ""),
        "star_count": int(gift.get("star_count") or meta.get("star_count") or order.amount_crypto or 0),
        "anonymous": bool(gift.get("anonymous") if "anonymous" in gift else meta.get("gift_anonymous")),
        "message": str(gift.get("message") or meta.get("gift_message") or "")[:200],
        "recipient_telegram_id": int(
            gift.get("recipient_telegram_id") or meta.get("recipient_telegram_id") or 0
        ),
    }


def ensure_gift_account_star_balance(*, required: int) -> dict[str, Any]:
    account = _gift_ops_account()
    if not account:
        raise ClientError("GIFT_ACCOUNT_NOT_READY", "Gift Telethon account is not configured", 503)
    refresh_account_identity(account)
    username = (account.telegram_username or "").strip().lstrip("@")
    if not username:
        raise ClientError(
            "GIFT_USERNAME_MISSING",
            "Gift account has no Telegram username — Auth the session and set a @username",
            503,
        )
    balance = get_telethon_star_balance(account)
    if balance >= required:
        return {"ok": True, "balance": balance, "topups": 0}
    topups = 0
    for _ in range(MAX_FRAGMENT_TOPUP_ATTEMPTS):
        shortfall = required - balance
        if shortfall <= 0:
            break
        amount = fragment_purchase_amount(shortfall)
        try:
            purchase_stars(username=username, quantity=amount)
        except ClientError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ClientError("FRAGMENT_FULFILL_FAILED", str(exc)[:200], 502) from exc
        topups += 1
        balance = wait_for_star_balance(account, minimum=required)
        if balance >= required:
            return {"ok": True, "balance": balance, "topups": topups}
    if balance < required:
        raise ClientError(
            "GIFT_STARS_TOPUP_TIMEOUT",
            f"Gift account Stars balance still {balance} after top-up (need {required})",
            502,
        )
    return {"ok": True, "balance": balance, "topups": topups}


def fulfill_gift_order(order: BuyOrder) -> dict[str, Any]:
    fields = _order_gift_fields(order)
    gift_id = fields["gift_id"]
    star_cost = int(fields["star_count"])
    recipient_id = int(fields["recipient_telegram_id"])
    if not gift_id or star_cost <= 0:
        raise ClientError("GIFT_SNAPSHOT_INVALID", "Order is missing gift snapshot", 400)
    if recipient_id <= 0:
        raise ClientError("INVALID_RECIPIENT", "Order is missing recipient telegram id", 400)

    account = _gift_ops_account()
    if not account:
        raise ClientError("GIFT_ACCOUNT_NOT_READY", "Gift Telethon account is not configured", 503)

    topup = ensure_gift_account_star_balance(required=star_cost)
    try:
        send_telegram_gift_via_telethon(
            account,
            recipient_telegram_id=recipient_id,
            gift_id=gift_id,
            hide_name=bool(fields["anonymous"]),
            message=fields["message"] or None,
        )
    except ClientError as exc:
        # Retry only when low Stars balance is the likely cause — never on a
        # generic GIFT_SEND_FAILED (SendStarsFormRequest may already have succeeded).
        msg = (exc.client_message or "").lower()
        balance_like = "balance" in msg or exc.code == "FRAGMENT_FULFILL_FAILED"
        if balance_like:
            ensure_gift_account_star_balance(required=star_cost)
            send_telegram_gift_via_telethon(
                account,
                recipient_telegram_id=recipient_id,
                gift_id=gift_id,
                hide_name=bool(fields["anonymous"]),
                message=fields["message"] or None,
            )
        else:
            raise
    return {"ok": True, "gift_id": gift_id, "topup": topup}
