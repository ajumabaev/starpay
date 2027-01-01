"""Inventory Telegram Premium redeem via Fragment (mirrors gift withdraw flow)."""

from __future__ import annotations

import logging
from typing import Any

from django.db import transaction
from django.utils import timezone

from .exceptions import ClientError
from .fragment_client import normalize_username
from .models import User, UserPremiumGrant, UserPremiumEvent

logger = logging.getLogger(__name__)

_RETRYABLE_FRAGMENT_CODES = frozenset(
    {
        "GIFT_ACCOUNT_NOT_READY",
        "OPERATION_BUSY",
        "TREASURY_NOT_FUNDED",
        "FRAGMENT_BUSY",
        "TELETHON_BUSY",
    }
)


@transaction.atomic
def start_premium_redeem(
    *,
    user: User,
    premium_months: int,
    recipient: str,
    quantity: int = 1,
) -> list[UserPremiumGrant]:
    if getattr(user, "is_blocked", False):
        raise ClientError("USER_BLOCKED", "Account is blocked", 403)

    months = int(premium_months or 0)
    if months not in {3, 6, 12}:
        raise ClientError("INVALID_AMOUNT", "Unsupported premium period", 400)
    qty = max(int(quantity or 1), 1)
    handle = normalize_username(recipient or "")
    if not handle:
        raise ClientError("INVALID_RECIPIENT", "Recipient is required", 400)

    grants = list(
        UserPremiumGrant.objects.select_for_update()
        .filter(
            user=user,
            premium_months=months,
            status=UserPremiumGrant.STATUS_IN_INVENTORY,
        )
        .order_by("created_at", "id")[:qty]
    )
    if len(grants) < qty:
        raise ClientError("INSUFFICIENT_INVENTORY", "Not enough Premium in inventory", 400)

    started_at = timezone.now().isoformat()
    started: list[UserPremiumGrant] = []
    for grant in grants:
        meta = dict(grant.metadata or {})
        meta["redeem"] = {
            "recipient": handle,
            "started_at": started_at,
        }
        grant.status = UserPremiumGrant.STATUS_REDEEMING
        grant.metadata = meta
        grant.save(update_fields=["status", "metadata", "updated_at"])
        try:
            from .inventory_tracking import record_premium_event

            record_premium_event(
                user=user,
                grant=grant,
                kind=UserPremiumEvent.KIND_REDEEM_STARTED,
                payload={
                    "status": "pending",
                    "recipient": handle,
                    "premium_months": months,
                },
            )
        except Exception:  # noqa: BLE001
            logger.exception("premium_redeem_start_event_failed id=%s", grant.id)
        try:
            from .domain_events import INVENTORY_CHANGED
            from .event_bus import publish_user_event

            publish_user_event(
                int(user.id),
                INVENTORY_CHANGED,
                data={"premium_grant_id": str(grant.id), "status": grant.status},
            )
        except Exception:  # noqa: BLE001
            logger.exception("premium_redeem_start_notify_failed id=%s", grant.id)
        started.append(grant)
    return started


def execute_premium_redeem(grant_id: str) -> dict[str, Any]:
    from .locks import try_named_lock

    with try_named_lock(f"premium_redeem:{grant_id}", ttl_seconds=900) as owned:
        if not owned:
            logger.info("premium_redeem_skipped_lock id=%s", grant_id)
            return {"ok": False, "error": "locked", "retry": True}
        return _execute_premium_redeem_locked(grant_id)


@transaction.atomic
def _execute_premium_redeem_locked(grant_id: str) -> dict[str, Any]:
    grant = (
        UserPremiumGrant.objects.select_for_update()
        .select_related("user")
        .filter(id=grant_id)
        .first()
    )
    if not grant:
        return {"ok": False, "error": "not_found"}
    if grant.status == UserPremiumGrant.STATUS_REDEEMED:
        return {"ok": True, "status": grant.status, "already_done": True}
    if grant.status != UserPremiumGrant.STATUS_REDEEMING:
        return {"ok": False, "error": "bad_status", "status": grant.status}

    meta = dict(grant.metadata or {})
    redeem = meta.get("redeem") if isinstance(meta.get("redeem"), dict) else {}
    if (redeem.get("provider_ref") or "").strip():
        grant.status = UserPremiumGrant.STATUS_REDEEMED
        grant.save(update_fields=["status", "updated_at"])
        return {"ok": True, "status": grant.status, "resumed": True}

    recipient = (redeem.get("recipient") or "").strip()
    if not recipient:
        return {"ok": False, "error": "missing_recipient"}

    from . import fragment_client

    try:
        from .partner_signer import main_wallet

        with main_wallet():
            result = fragment_client.purchase_premium(
                username=recipient,
                months=int(grant.premium_months or 0),
            )
    except ClientError as exc:
        if exc.code in _RETRYABLE_FRAGMENT_CODES:
            logger.warning("premium_redeem_retry id=%s code=%s", grant_id, exc.code)
            return {"ok": False, "error": exc.code, "retry": True}
        redeem["failure_code"] = exc.code
        redeem["failure_reason"] = (exc.client_message or str(exc))[:255]
        meta["redeem"] = redeem
        grant.metadata = meta
        grant.status = UserPremiumGrant.STATUS_IN_INVENTORY
        grant.save(update_fields=["metadata", "status", "updated_at"])
        _record_redeem_failed(grant, redeem=redeem, exc=exc)
        logger.warning("premium_redeem_failed id=%s code=%s", grant_id, exc.code)
        return {"ok": False, "error": exc.code}

    tx_id = (result.get("transaction_id") or "").strip() or f"premium:{timezone.now().isoformat()}"
    redeem["provider_ref"] = tx_id
    redeem["completed_at"] = timezone.now().isoformat()
    redeem["payment_method"] = result.get("payment_method")
    meta["redeem"] = redeem
    grant.metadata = meta
    grant.status = UserPremiumGrant.STATUS_REDEEMED
    grant.save(update_fields=["metadata", "status", "updated_at"])
    try:
        from .inventory_tracking import record_premium_event

        record_premium_event(
            user=grant.user,
            grant=grant,
            kind=UserPremiumEvent.KIND_REDEEMED,
            payload={
                "status": "completed",
                "recipient": recipient,
                "provider_ref": tx_id,
                "premium_months": int(grant.premium_months or 0),
            },
        )
    except Exception:  # noqa: BLE001
        logger.exception("premium_redeem_event_redeemed id=%s", grant_id)
    try:
        from .domain_events import INVENTORY_CHANGED
        from .event_bus import publish_user_event

        publish_user_event(
            int(grant.user_id),
            INVENTORY_CHANGED,
            data={"premium_grant_id": str(grant.id), "status": grant.status},
        )
    except Exception:  # noqa: BLE001
        logger.exception("premium_redeem_notify_redeemed id=%s", grant_id)
    return {"ok": True, "status": grant.status}


def _record_redeem_failed(grant: UserPremiumGrant, *, redeem: dict, exc: ClientError) -> None:
    try:
        from .inventory_tracking import record_premium_event

        record_premium_event(
            user=grant.user,
            grant=grant,
            kind=UserPremiumEvent.KIND_REDEEM_FAILED,
            payload={
                "status": "failed",
                "failure_code": exc.code,
                "failure_reason": (exc.client_message or str(exc))[:255],
                "recipient": (redeem.get("recipient") or ""),
                "premium_months": int(grant.premium_months or 0),
            },
        )
    except Exception:  # noqa: BLE001
        logger.exception("premium_redeem_event_failed id=%s", grant.id)
    try:
        from .domain_events import INVENTORY_CHANGED
        from .event_bus import publish_user_event

        publish_user_event(
            int(grant.user_id),
            INVENTORY_CHANGED,
            data={"premium_grant_id": str(grant.id), "status": grant.status},
        )
    except Exception:  # noqa: BLE001
        logger.exception("premium_redeem_notify_failed id=%s", grant.id)