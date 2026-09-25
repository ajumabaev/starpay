"""Daily spend → Telegram gift rewards (async operation, not a BuyOrder)."""

from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from .domain_events import SPEND_GIFT_CLAIM_STATUS_CHANGED
from .event_bus import publish_user_event
from .exceptions import ClientError
from .models import BuyOrder, SpendGiftClaim, SpendGiftTier, TelegramGift, User

logger = logging.getLogger(__name__)

MESSAGE_MAX = 200

# Transient Telethon / ops errors — Celery retries; slot stays held (submitting).
_RETRYABLE_CLAIM_CODES = frozenset(
    {
        "GIFT_ACCOUNT_NOT_READY",
        "OPERATION_BUSY",
        "TREASURY_NOT_FUNDED",
        "FRAGMENT_BUSY",
        "TELETHON_BUSY",
    }
)


def _app_tz() -> ZoneInfo:
    name = getattr(settings, "TIME_ZONE", None) or "UTC"
    try:
        return ZoneInfo(name)
    except Exception:  # noqa: BLE001
        return ZoneInfo("UTC")


def local_today() -> date:
    return timezone.now().astimezone(_app_tz()).date()


def day_bounds(day: date) -> tuple[datetime, datetime]:
    """Inclusive start / exclusive end of `day` in app TZ, as aware datetimes."""
    tz = _app_tz()
    start = datetime.combine(day, time.min, tzinfo=tz)
    end = start + timedelta(days=1)
    return start, end


def day_resets_at(day: date | None = None) -> datetime:
    d = day or local_today()
    _, end = day_bounds(d)
    return end


def user_daily_spend_usd(user: User, day: date | None = None) -> Decimal:
    """Sum completed BuyOrder.amount_usdt_charged for the calendar day (≈ USD)."""
    d = day or local_today()
    start, end = day_bounds(d)
    total = (
        BuyOrder.objects.filter(
            user=user,
            status=BuyOrder.STATUS_COMPLETED,
            dry_run=False,
            completed_at__gte=start,
            completed_at__lt=end,
        ).aggregate(s=Sum("amount_usdt_charged"))["s"]
        or Decimal("0")
    )
    return Decimal(total)


def spend_gifts_enabled() -> bool:
    from .services import get_or_create_app_config

    cfg = get_or_create_app_config()
    return bool(getattr(cfg, "spend_gifts_enabled", False))


def active_spend_gift_tiers_qs():
    """Tiers visible in Mini App: admin Active + gift still available for storefront.

    Admin ``is_enabled`` is independent — turning a gift unavailable hides the tier
    without flipping the toggle; admin can still enable/disable Active manually.
    """
    return (
        SpendGiftTier.objects.filter(
            is_enabled=True,
            telegram_gift__isnull=False,
            telegram_gift__is_available=True,
        )
        .select_related("telegram_gift")
        .order_by("sort_order", "threshold_usd", "pk")
    )


def enabled_tiers() -> list[SpendGiftTier]:
    return list(active_spend_gift_tiers_qs())


def tier_is_active_for_app(tier: SpendGiftTier) -> bool:
    gift = getattr(tier, "telegram_gift", None)
    return bool(tier.is_enabled and gift is not None and gift.is_available)


def serialize_tier_progress(
    tier: SpendGiftTier,
    *,
    spent: Decimal,
    claimed_ids: set,
    locale: str = "en",
) -> dict[str, Any]:
    from .api import _serialize_gift

    threshold = Decimal(tier.threshold_usd or 0)
    unlocked = spent >= threshold and threshold > 0
    claimed = tier.id in claimed_ids
    progress = float(min(Decimal("1"), (spent / threshold) if threshold > 0 else Decimal("0")))
    return {
        "id": str(tier.id),
        "threshold_usd": str(threshold),
        "spent_usd": str(spent),
        "progress": progress,
        "unlocked": unlocked,
        "claimed_today": claimed,
        "sort_order": int(tier.sort_order),
        "gift": _serialize_gift(tier.telegram_gift, locale=locale),
    }


def list_spend_gift_progress(user: User, *, locale: str = "en") -> dict[str, Any]:
    if not spend_gifts_enabled():
        return {
            "enabled": False,
            "spent_usd": "0",
            "resets_at": day_resets_at().isoformat(),
            "items": [],
        }
    today = local_today()
    spent = user_daily_spend_usd(user, today)
    tiers = enabled_tiers()
    claimed_ids = set(
        SpendGiftClaim.objects.filter(
            user=user,
            claim_date=today,
            status__in=SpendGiftClaim.ACTIVE_STATUSES,
            tier_id__in=[t.id for t in tiers],
        ).values_list("tier_id", flat=True)
    )
    items = [
        serialize_tier_progress(t, spent=spent, claimed_ids=claimed_ids, locale=locale)
        for t in tiers
    ]
    return {
        "enabled": True,
        "spent_usd": str(spent),
        "resets_at": day_resets_at(today).isoformat(),
        "items": items,
    }


def get_tier_detail(user: User, tier_id: str, *, locale: str = "en") -> dict[str, Any]:
    if not spend_gifts_enabled():
        raise ClientError("SPEND_GIFTS_DISABLED", "Spend rewards are disabled", 403)
    tier = (
        SpendGiftTier.objects.filter(id=tier_id)
        .filter(
            is_enabled=True,
            telegram_gift__isnull=False,
            telegram_gift__is_available=True,
        )
        .select_related("telegram_gift")
        .first()
    )
    if not tier:
        raise ClientError("SPEND_GIFT_NOT_FOUND", "Reward not found", 404)
    today = local_today()
    spent = user_daily_spend_usd(user, today)
    claimed = SpendGiftClaim.objects.filter(
        user=user,
        tier=tier,
        claim_date=today,
        status__in=SpendGiftClaim.ACTIVE_STATUSES,
    ).exists()
    row = serialize_tier_progress(
        tier, spent=spent, claimed_ids={tier.id} if claimed else set(), locale=locale
    )
    row["resets_at"] = day_resets_at(today).isoformat()
    return row


def _resolve_recipient_telegram_id(username: str, *, gift_id: str) -> tuple[str, int]:
    from .services import validate_recipient_username
    from .telethon_gifts import resolve_gift_recipient

    handle = validate_recipient_username(username, live=False)
    info = resolve_gift_recipient(handle, gift_id=gift_id, gift_kind="unlimited", check_privacy=True)
    tid = int((info or {}).get("telegram_id") or 0)
    if tid <= 0:
        raise ClientError("INVALID_RECIPIENT", "Could not resolve Telegram user", 400)
    return handle, tid


def _publish_claim_status(claim: SpendGiftClaim) -> None:
    publish_user_event(
        claim.user_id,
        SPEND_GIFT_CLAIM_STATUS_CHANGED,
        data={
            "claim_id": str(claim.id),
            "number": int(claim.number),
            "status": claim.status,
            "tier_id": str(claim.tier_id),
        },
    )


def _active_claim_exists(*, user: User, tier: SpendGiftTier, day: date) -> bool:
    return SpendGiftClaim.objects.filter(
        user=user,
        tier=tier,
        claim_date=day,
        status__in=SpendGiftClaim.ACTIVE_STATUSES,
    ).exists()


@transaction.atomic
def create_spend_gift_claim(
    *,
    user: User,
    tier_id: str,
    recipient: str,
    anonymous: bool = False,
    message: str = "",
) -> SpendGiftClaim:
    """Create pending claim (slot held). Delivery runs async via Celery."""
    if not spend_gifts_enabled():
        raise ClientError("SPEND_GIFTS_DISABLED", "Spend rewards are disabled", 403)
    if getattr(user, "is_blocked", False):
        raise ClientError("USER_BLOCKED", "Account is blocked", 403)

    tier = (
        SpendGiftTier.objects.select_for_update()
        .filter(
            id=tier_id,
            is_enabled=True,
            telegram_gift__isnull=False,
            telegram_gift__is_available=True,
        )
        .select_related("telegram_gift")
        .first()
    )
    if not tier or not tier.telegram_gift_id:
        raise ClientError("SPEND_GIFT_NOT_FOUND", "Reward not found", 404)
    gift: TelegramGift = tier.telegram_gift

    today = local_today()
    spent = user_daily_spend_usd(user, today)
    threshold = Decimal(tier.threshold_usd or 0)
    if threshold <= 0 or spent < threshold:
        raise ClientError(
            "SPEND_GIFT_LOCKED",
            "Spend more today to unlock this gift",
            400,
        )

    if _active_claim_exists(user=user, tier=tier, day=today):
        raise ClientError("SPEND_GIFT_CLAIMED", "Already claimed today", 409)

    handle, recipient_id = _resolve_recipient_telegram_id(recipient, gift_id=gift.gift_id)
    msg = (message or "").strip()[:MESSAGE_MAX]

    from .numbering import LOCK_SPEND_GIFT_CLAIM, create_with_unique_number, next_number_for

    def _allocate() -> int:
        return next_number_for(SpendGiftClaim, lock_key=LOCK_SPEND_GIFT_CLAIM)

    def _create(number: int) -> SpendGiftClaim:
        try:
            return SpendGiftClaim.objects.create(
                number=number,
                user=user,
                tier=tier,
                telegram_gift=gift,
                claim_date=today,
                status=SpendGiftClaim.STATUS_PENDING,
                recipient=handle,
                recipient_telegram_id=recipient_id,
                anonymous=bool(anonymous),
                message=msg,
                spent_usd_at_claim=spent,
                threshold_usd=threshold,
            )
        except IntegrityError as exc:
            if _active_claim_exists(user=user, tier=tier, day=today):
                raise ClientError("SPEND_GIFT_CLAIMED", "Already claimed today", 409) from exc
            raise

    return create_with_unique_number(
        lock_key=LOCK_SPEND_GIFT_CLAIM,
        allocate=_allocate,
        create=_create,
        label="spend_gift_claim",
    )


def _deliver_claim(claim: SpendGiftClaim) -> None:
    from .gift_fulfillment import (
        ensure_gift_account_star_balance,
        _gift_ops_account,
    )
    from .telethon_gifts import assert_recipient_accepts_gifts, send_telegram_gift_via_telethon

    gift = claim.telegram_gift
    star_cost = int(gift.star_count or 0)
    recipient_id = int(claim.recipient_telegram_id or 0)
    if star_cost <= 0 or recipient_id <= 0:
        raise ClientError("SPEND_GIFT_NOT_FOUND", "Gift snapshot invalid", 400)

    account = _gift_ops_account()
    if not account:
        raise ClientError("GIFT_ACCOUNT_NOT_READY", "Gift Telethon account is not configured", 503)

    assert_recipient_accepts_gifts(
        telegram_id=recipient_id,
        gift_id=gift.gift_id,
        gift_kind="unlimited",
        account=account,
    )
    ensure_gift_account_star_balance(required=star_cost)
    send_telegram_gift_via_telethon(
        account,
        recipient_telegram_id=recipient_id,
        gift_id=gift.gift_id,
        hide_name=bool(claim.anonymous),
        message=claim.message or None,
    )


def execute_spend_gift_claim(claim_id: str) -> dict[str, Any]:
    """Celery entry: send gift once under Redis lock."""
    from .locks import try_named_lock

    with try_named_lock(f"spend_gift_claim:{claim_id}", ttl_seconds=900) as owned:
        if not owned:
            logger.info("spend_gift_claim_skipped_lock claim=%s", claim_id)
            return {"ok": False, "error": "locked", "retry": True}
        return _execute_spend_gift_claim_locked(claim_id)


@transaction.atomic
def _execute_spend_gift_claim_locked(claim_id: str) -> dict[str, Any]:
    claim = (
        SpendGiftClaim.objects.select_for_update()
        .select_related("telegram_gift", "user", "tier")
        .filter(id=claim_id)
        .first()
    )
    if not claim:
        return {"ok": False, "error": "not_found"}
    if claim.status in {
        SpendGiftClaim.STATUS_COMPLETED,
        SpendGiftClaim.STATUS_CANCELLED,
    }:
        return {"ok": True, "status": claim.status, "already_done": True}

    # Resume-safe: provider_ref means Telethon (or admin) already sent — never double-send.
    if (claim.provider_ref or "").strip():
        claim.status = SpendGiftClaim.STATUS_COMPLETED
        if not claim.completed_at:
            claim.completed_at = timezone.now()
        claim.failure_code = ""
        claim.failure_reason = ""
        claim.save(
            update_fields=[
                "status",
                "completed_at",
                "failure_code",
                "failure_reason",
                "updated_at",
            ]
        )
        _publish_claim_status(claim)
        return {"ok": True, "status": claim.status, "resumed": True}

    claim.status = SpendGiftClaim.STATUS_SUBMITTING
    claim.failure_code = ""
    claim.failure_reason = ""
    claim.save(update_fields=["status", "failure_code", "failure_reason", "updated_at"])

    try:
        _deliver_claim(claim)
    except ClientError as exc:
        if exc.code in _RETRYABLE_CLAIM_CODES:
            logger.warning(
                "spend_gift_claim_retry claim=%s code=%s",
                claim_id,
                exc.code,
            )
            return {"ok": False, "error": exc.code, "retry": True}
        claim.status = SpendGiftClaim.STATUS_FAILED
        claim.failure_code = exc.code
        claim.failure_reason = (exc.client_message or str(exc))[:255]
        claim.save(
            update_fields=[
                "status",
                "failure_code",
                "failure_reason",
                "updated_at",
            ]
        )
        _publish_claim_status(claim)
        return {"ok": False, "error": exc.code, "status": claim.status}
    except Exception:  # noqa: BLE001
        logger.exception("spend_gift_claim_crashed claim=%s", claim_id)
        return {"ok": False, "error": "internal", "retry": True}

    claim.status = SpendGiftClaim.STATUS_COMPLETED
    claim.completed_at = timezone.now()
    claim.provider_ref = f"spend_gift:{claim.number}"
    claim.failure_code = ""
    claim.failure_reason = ""
    claim.save(
        update_fields=[
            "status",
            "completed_at",
            "provider_ref",
            "failure_code",
            "failure_reason",
            "updated_at",
        ]
    )
    _publish_claim_status(claim)
    return {"ok": True, "status": claim.status}


def admin_process_spend_gift_claim(*, claim_id: str) -> dict[str, Any]:
    """Admin: requeue Celery delivery (no Telethon inline)."""
    claim = SpendGiftClaim.objects.filter(id=claim_id).first()
    if not claim:
        raise ClientError("SPEND_GIFT_NOT_FOUND", "Claim not found", 404)
    if claim.status == SpendGiftClaim.STATUS_COMPLETED:
        return {"ok": True, "already_done": True, "status": claim.status}
    if claim.status == SpendGiftClaim.STATUS_CANCELLED:
        raise ClientError(
            "SPEND_GIFT_NOT_PROCESSABLE",
            "Cancelled claims cannot be processed",
            400,
        )
    if (claim.provider_ref or "").strip() and not claim.provider_ref.startswith("admin:"):
        # Already sent — just complete without requeue.
        return execute_spend_gift_claim(str(claim.id))

    from .tasks import execute_spend_gift_claim_task

    execute_spend_gift_claim_task.delay(str(claim.id))
    return {"ok": True, "queued": True, "status": claim.status}


def admin_mark_spend_gift_claim_complete(*, claim_id: str) -> dict[str, Any]:
    """Admin: force completed (manual gift already given). No Telethon."""
    from .locks import try_named_lock

    with try_named_lock(f"spend_gift_claim:{claim_id}", ttl_seconds=60) as owned:
        if not owned:
            raise ClientError(
                "SPEND_GIFT_IN_PROGRESS",
                "Claim is locked — wait and retry",
                409,
            )
        return _admin_mark_spend_gift_claim_complete_locked(claim_id)


@transaction.atomic
def _admin_mark_spend_gift_claim_complete_locked(claim_id: str) -> dict[str, Any]:
    claim = (
        SpendGiftClaim.objects.select_for_update()
        .select_related("user")
        .filter(id=claim_id)
        .first()
    )
    if not claim:
        raise ClientError("SPEND_GIFT_NOT_FOUND", "Claim not found", 404)
    if claim.status == SpendGiftClaim.STATUS_COMPLETED:
        return {"ok": True, "already_done": True, "status": claim.status}
    if claim.status == SpendGiftClaim.STATUS_CANCELLED:
        raise ClientError(
            "SPEND_GIFT_NOT_COMPLETABLE",
            "Cancelled claims cannot be marked complete",
            400,
        )
    claim.status = SpendGiftClaim.STATUS_COMPLETED
    claim.completed_at = timezone.now()
    if not (claim.provider_ref or "").strip():
        claim.provider_ref = f"admin:mark_complete:{claim.id.hex[:12]}"
    claim.failure_code = ""
    claim.failure_reason = ""
    claim.save(
        update_fields=[
            "status",
            "completed_at",
            "provider_ref",
            "failure_code",
            "failure_reason",
            "updated_at",
        ]
    )
    _publish_claim_status(claim)
    return {"ok": True, "status": claim.status}


def admin_cancel_spend_gift_claim(*, claim_id: str) -> dict[str, Any]:
    """Admin: cancel in-flight/failed claim — frees the daily slot."""
    from .locks import try_named_lock

    with try_named_lock(f"spend_gift_claim:{claim_id}", ttl_seconds=60) as owned:
        if not owned:
            raise ClientError(
                "SPEND_GIFT_IN_PROGRESS",
                "Claim is locked — wait and retry",
                409,
            )
        return _admin_cancel_spend_gift_claim_locked(claim_id)


@transaction.atomic
def _admin_cancel_spend_gift_claim_locked(claim_id: str) -> dict[str, Any]:
    claim = (
        SpendGiftClaim.objects.select_for_update()
        .select_related("user")
        .filter(id=claim_id)
        .first()
    )
    if not claim:
        raise ClientError("SPEND_GIFT_NOT_FOUND", "Claim not found", 404)
    if claim.status == SpendGiftClaim.STATUS_CANCELLED:
        return {"ok": True, "already_done": True, "status": claim.status}
    if claim.status == SpendGiftClaim.STATUS_COMPLETED:
        raise ClientError(
            "SPEND_GIFT_NOT_CANCELLABLE",
            "Completed claims cannot be cancelled",
            400,
        )
    # Do not cancel if Telethon already sent (provider_ref without admin:).
    ref = (claim.provider_ref or "").strip()
    if ref and not ref.startswith("admin:"):
        raise ClientError(
            "SPEND_GIFT_ALREADY_SENT",
            "Gift already sent — mark complete instead",
            409,
        )
    claim.status = SpendGiftClaim.STATUS_CANCELLED
    claim.save(update_fields=["status", "updated_at"])
    _publish_claim_status(claim)
    return {"ok": True, "status": claim.status}


def serialize_claim(claim: SpendGiftClaim, *, locale: str = "en") -> dict[str, Any]:
    from .api import _serialize_gift

    return {
        "id": str(claim.id),
        "number": int(claim.number),
        "status": claim.status,
        "claim_date": claim.claim_date.isoformat(),
        "recipient": claim.recipient,
        "anonymous": bool(claim.anonymous),
        "message": claim.message or "",
        "spent_usd": str(claim.spent_usd_at_claim),
        "threshold_usd": str(claim.threshold_usd),
        "tier_id": str(claim.tier_id),
        "gift": _serialize_gift(claim.telegram_gift, locale=locale),
        "completed_at": claim.completed_at.isoformat() if claim.completed_at else None,
        "created_at": claim.created_at.isoformat() if claim.created_at else None,
    }
