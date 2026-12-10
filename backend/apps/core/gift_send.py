"""Shared unlimited Telegram gift send — used by inventory withdraw (and spend-gift delivery)."""

from __future__ import annotations

import logging
from typing import Any

from django.db import transaction
from django.utils import timezone

from .exceptions import ClientError
from .models import User, UserGift

logger = logging.getLogger(__name__)

MESSAGE_MAX = 200


def resolve_gift_recipient(username: str, *, gift_id: str) -> tuple[str, int]:
    from .services import validate_recipient_username
    from .telethon_gifts import resolve_gift_recipient as resolve_tg

    handle = validate_recipient_username(username, live=False)
    info = resolve_tg(handle, gift_id=gift_id, gift_kind="unlimited", check_privacy=True)
    tid = int((info or {}).get("telegram_id") or 0)
    if tid <= 0:
        raise ClientError("INVALID_RECIPIENT", "Could not resolve Telegram user", 400)
    return handle, tid


def deliver_unlimited_gift(
    *,
    gift_id: str,
    star_count: int,
    recipient_telegram_id: int,
    anonymous: bool,
    message: str | None,
) -> None:
    from .gift_fulfillment import ensure_gift_account_star_balance, _gift_ops_account
    from .telethon_gifts import assert_recipient_accepts_gifts, send_telegram_gift_via_telethon

    if star_count <= 0 or recipient_telegram_id <= 0:
        raise ClientError("GIFT_SNAPSHOT_INVALID", "Gift snapshot invalid", 400)

    account = _gift_ops_account()
    if not account:
        raise ClientError("GIFT_ACCOUNT_NOT_READY", "Gift Telethon account is not configured", 503)

    assert_recipient_accepts_gifts(
        telegram_id=recipient_telegram_id,
        gift_id=gift_id,
        gift_kind="unlimited",
        account=account,
    )
    ensure_gift_account_star_balance(required=star_count)
    send_telegram_gift_via_telethon(
        account,
        recipient_telegram_id=recipient_telegram_id,
        gift_id=gift_id,
        hide_name=bool(anonymous),
        message=message or None,
    )


@transaction.atomic
def start_user_gift_withdraw(
    *,
    user: User,
    user_gift_id: str,
    recipient: str,
    anonymous: bool = False,
    message: str = "",
) -> UserGift:
    """Mark inventory gift withdrawing and store recipient snapshot in metadata."""
    if getattr(user, "is_blocked", False):
        raise ClientError("USER_BLOCKED", "Account is blocked", 403)

    row = (
        UserGift.objects.select_for_update()
        .select_related("telegram_gift")
        .filter(id=user_gift_id, user=user)
        .first()
    )
    if not row:
        raise ClientError("USER_GIFT_NOT_FOUND", "Gift not found", 404)
    if row.status != UserGift.STATUS_IN_INVENTORY:
        raise ClientError("USER_GIFT_NOT_AVAILABLE", "Gift is not available to withdraw", 409)

    gift = row.telegram_gift
    handle, recipient_id = resolve_gift_recipient(recipient, gift_id=gift.gift_id)
    msg = (message or "").strip()[:MESSAGE_MAX]
    meta = dict(row.metadata or {})
    meta["withdraw"] = {
        "recipient": handle,
        "recipient_telegram_id": recipient_id,
        "anonymous": bool(anonymous),
        "message": msg,
        "started_at": timezone.now().isoformat(),
    }
    row.status = UserGift.STATUS_WITHDRAWING
    row.metadata = meta
    row.save(update_fields=["status", "metadata", "updated_at"])
    try:
        from .inventory_tracking import record_gift_event
        from .models import UserGiftEvent

        record_gift_event(
            user=user,
            user_gift=row,
            kind=UserGiftEvent.KIND_WITHDRAW_STARTED,
            payload={
                "status": "pending",
                "recipient": handle,
            },
            locale=(getattr(user, "locale", None) or "en").lower()[:2],
        )
    except Exception:  # noqa: BLE001
        logger.exception("user_gift_event_withdraw_start_failed id=%s", row.id)
    try:
        from .domain_events import INVENTORY_CHANGED
        from .event_bus import publish_user_event

        publish_user_event(
            int(user.id),
            INVENTORY_CHANGED,
            data={"user_gift_id": str(row.id), "status": row.status},
        )
    except Exception:  # noqa: BLE001
        logger.exception("user_gift_withdraw_event_failed id=%s", row.id)
    return row


def execute_user_gift_withdraw(user_gift_id: str) -> dict[str, Any]:
    """Celery entry: send inventory gift once under Redis lock."""
    from .locks import try_named_lock

    with try_named_lock(f"user_gift_withdraw:{user_gift_id}", ttl_seconds=900) as owned:
        if not owned:
            logger.info("user_gift_withdraw_skipped_lock id=%s", user_gift_id)
            return {"ok": False, "error": "locked", "retry": True}
        return _execute_user_gift_withdraw_locked(user_gift_id)


@transaction.atomic
def _execute_user_gift_withdraw_locked(user_gift_id: str) -> dict[str, Any]:
    row = (
        UserGift.objects.select_for_update()
        .select_related("telegram_gift", "user")
        .filter(id=user_gift_id)
        .first()
    )
    if not row:
        return {"ok": False, "error": "not_found"}
    if row.status == UserGift.STATUS_WITHDRAWN:
        return {"ok": True, "status": row.status, "already_done": True}
    if row.status != UserGift.STATUS_WITHDRAWING:
        return {"ok": False, "error": "bad_status", "status": row.status}

    meta = dict(row.metadata or {})
    withdraw = meta.get("withdraw") if isinstance(meta.get("withdraw"), dict) else {}
    if (withdraw.get("provider_ref") or "").strip():
        row.status = UserGift.STATUS_WITHDRAWN
        row.save(update_fields=["status", "updated_at"])
        return {"ok": True, "status": row.status, "resumed": True}

    gift = row.telegram_gift
    recipient_id = int(withdraw.get("recipient_telegram_id") or 0)
    try:
        deliver_unlimited_gift(
            gift_id=gift.gift_id,
            star_count=int(gift.star_count or 0),
            recipient_telegram_id=recipient_id,
            anonymous=bool(withdraw.get("anonymous")),
            message=(withdraw.get("message") or None),
        )
    except ClientError as exc:
        retryable = exc.code in {
            "GIFT_ACCOUNT_NOT_READY",
            "OPERATION_BUSY",
            "TREASURY_NOT_FUNDED",
            "FRAGMENT_BUSY",
            "TELETHON_BUSY",
        }
        if retryable:
            logger.warning("user_gift_withdraw_retry id=%s code=%s", user_gift_id, exc.code)
            return {"ok": False, "error": exc.code, "retry": True}
        # Soft-fail: return gift to inventory so user can retry.
        withdraw["failure_code"] = exc.code
        withdraw["failure_reason"] = (exc.client_message or str(exc))[:255]
        meta["withdraw"] = withdraw
        row.metadata = meta
        row.status = UserGift.STATUS_IN_INVENTORY
        row.save(update_fields=["metadata", "status", "updated_at"])
        try:
            from .inventory_tracking import record_gift_event
            from .models import UserGiftEvent

            record_gift_event(
                user=row.user,
                user_gift=row,
                kind=UserGiftEvent.KIND_WITHDRAW_FAILED,
                payload={
                    "status": "failed",
                    "failure_code": exc.code,
                    "failure_reason": (exc.client_message or str(exc))[:255],
                    "recipient": (withdraw.get("recipient") or ""),
                },
                locale=(getattr(row.user, "locale", None) or "en").lower()[:2],
            )
        except Exception:  # noqa: BLE001
            logger.exception("user_gift_event_withdraw_fail id=%s", user_gift_id)
        try:
            from .domain_events import INVENTORY_CHANGED
            from .event_bus import publish_user_event

            publish_user_event(
                int(row.user_id),
                INVENTORY_CHANGED,
                data={"user_gift_id": str(row.id), "status": row.status},
            )
        except Exception:  # noqa: BLE001
            logger.exception("user_gift_withdraw_fail_event id=%s", user_gift_id)
        logger.warning("user_gift_withdraw_failed id=%s code=%s", user_gift_id, exc.code)
        return {"ok": False, "error": exc.code}

    withdraw["provider_ref"] = f"sent:{timezone.now().isoformat()}"
    withdraw["completed_at"] = timezone.now().isoformat()
    meta["withdraw"] = withdraw
    row.metadata = meta
    row.status = UserGift.STATUS_WITHDRAWN
    row.save(update_fields=["metadata", "status", "updated_at"])
    try:
        from .inventory_tracking import record_gift_event
        from .models import UserGiftEvent

        record_gift_event(
            user=row.user,
            user_gift=row,
            kind=UserGiftEvent.KIND_WITHDRAWN,
            payload={
                "status": "completed",
                "recipient": (withdraw.get("recipient") or ""),
            },
            locale=(getattr(row.user, "locale", None) or "en").lower()[:2],
        )
    except Exception:  # noqa: BLE001
        logger.exception("user_gift_event_withdrawn id=%s", user_gift_id)
    try:
        from .domain_events import INVENTORY_CHANGED
        from .event_bus import publish_user_event

        publish_user_event(
            int(row.user_id),
            INVENTORY_CHANGED,
            data={"user_gift_id": str(row.id), "status": row.status},
        )
    except Exception:  # noqa: BLE001
        logger.exception("user_gift_withdrawn_event_failed id=%s", user_gift_id)
    return {"ok": True, "status": row.status}
