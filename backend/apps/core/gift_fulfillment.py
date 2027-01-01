"""Fulfill gift BuyOrders: Fragment Stars top-up (min 50) + Telethon SendStarsForm."""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any

from django.db import transaction
from django.utils import timezone

from .exceptions import ClientError
from .fragment_client import purchase_stars
from .models import BuyOrder, OnChainTransfer, RewardLedgerEntry
from .telethon_gifts import (
    MAX_FRAGMENT_TOPUP_ATTEMPTS,
    fragment_purchase_amount,
    get_telethon_star_balance,
    refresh_account_identity,
    send_telegram_gift_via_telethon,
    wait_for_star_balance,
)

logger = logging.getLogger(__name__)

# Errors where the gift almost certainly was not delivered — safe to cancel + credit Stars.
GIFT_SAFE_REFUND_CODES = frozenset(
    {
        "GIFT_SEND_FAILED",
        "GIFT_RECIPIENT_DISALLOWED",
        "INVALID_RECIPIENT",
        "GIFT_STARS_TOPUP_TIMEOUT",
        "GIFT_SNAPSHOT_INVALID",
        "GIFT_USERNAME_MISSING",
    }
)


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
            from .partner_signer import main_wallet

            with main_wallet():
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


@transaction.atomic
def cancel_gift_order_with_star_refund(
    order: BuyOrder,
    *,
    code: str,
    reason: str = "",
) -> dict[str, Any]:
    """Cancel a paid gift order and credit the gift's star price to the user balance.

    Idempotent via ledger key ``gift_order_refund:{order_id}``.
    """
    from .domain_events import ORDER_STATUS_CHANGED
    from .event_bus import publish_user_event
    from .rewards import apply_reward_ledger_entry

    order = (
        BuyOrder.objects.select_for_update()
        .select_related("user")
        .filter(id=order.id)
        .first()
    )
    if order is None:
        return {"ok": False, "error": "not_found"}
    if order.status == BuyOrder.STATUS_COMPLETED:
        return {"ok": False, "error": "already_completed"}
    if order.status == BuyOrder.STATUS_CANCELLED and (order.metadata or {}).get(
        "gift_star_refunded"
    ):
        return {"ok": True, "already": True}

    fields = _order_gift_fields(order)
    stars = Decimal(int(fields["star_count"] or order.amount_crypto or 0))
    if stars <= 0:
        stars = Decimal(int(order.amount_crypto or 0))

    # Empty SUBMITTED claims are safe to drop — gift was not delivered.
    OnChainTransfer.objects.filter(
        order=order,
        tx_hash="",
        status=OnChainTransfer.STATUS_SUBMITTED,
    ).update(status=OnChainTransfer.STATUS_FAILED, updated_at=timezone.now())

    if stars > 0:
        apply_reward_ledger_entry(
            user=order.user,
            entry_type=RewardLedgerEntry.CREDIT,
            amount=stars,
            reason=RewardLedgerEntry.REASON_GIFT_ORDER_REFUND,
            idempotency_key=f"gift_order_refund:{order.id}",
            metadata={
                "order_id": str(order.id),
                "order_number": order.number,
                "code": (code or "")[:64],
                "star_count": str(stars),
            },
        )

    meta = dict(order.metadata or {})
    meta["gift_star_refunded"] = True
    meta["gift_star_refund_amount"] = str(stars)
    meta["gift_star_refund_code"] = (code or "")[:64]
    meta["gift_star_refund_at"] = timezone.now().isoformat()
    order.metadata = meta
    order.status = BuyOrder.STATUS_CANCELLED
    order.failure_code = (code or "")[:64]
    order.failure_reason = (reason or code or "Gift could not be delivered")[:500]
    order.failed_at = timezone.now()
    order.frozen_at = None
    order.freeze_code = ""
    order.freeze_reason = ""
    order.freeze_source = ""
    order.save(
        update_fields=[
            "status",
            "metadata",
            "failure_code",
            "failure_reason",
            "failed_at",
            "frozen_at",
            "freeze_code",
            "freeze_reason",
            "freeze_source",
            "updated_at",
        ]
    )
    publish_user_event(
        order.user_id,
        ORDER_STATUS_CHANGED,
        data={"order_id": str(order.id), "status": order.status},
    )
    from .event_bus import schedule_ops_order_changed

    schedule_ops_order_changed(order.id, order.status, customer_id=order.user_id)
    logger.warning(
        "gift_order_refunded order=%s number=%s stars=%s code=%s",
        order.id,
        order.number,
        stars,
        code,
    )
    return {"ok": True, "refunded_stars": str(stars), "status": order.status}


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

    # Final privacy gate before spending Stars (no send).
    from .telethon_gifts import assert_recipient_accepts_gifts

    assert_recipient_accepts_gifts(
        telegram_id=recipient_id,
        gift_id=gift_id,
        gift_kind="unlimited",
        account=account,
    )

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
        if balance_like and exc.code not in GIFT_SAFE_REFUND_CODES:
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
