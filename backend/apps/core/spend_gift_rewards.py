"""Daily spend → Telegram gift rewards (async operation, not a BuyOrder)."""

from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta, timezone as dt_timezone
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from .domain_events import SPEND_GIFT_CLAIM_STATUS_CHANGED
from .event_bus import publish_user_event
from .exceptions import ClientError
from .models import BuyOrder, SpendGiftClaim, SpendGiftTier, TelegramGift, User, UserGift

logger = logging.getLogger(__name__)

MESSAGE_MAX = 200
_USD_Q = Decimal("0.000001")
_UZS_Q = Decimal("0.01")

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


def resolve_user_tz(user: User | None) -> ZoneInfo:
    """User preferred IANA timezone (Mini App); fall back to UTC."""
    name = ((user.timezone if user else "") or "UTC").strip() or "UTC"
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        return ZoneInfo("UTC")


def user_local_today(user: User, *, now: datetime | None = None) -> date:
    """Calendar date in the user's preferred timezone."""
    aware = now or timezone.now()
    if timezone.is_naive(aware):
        aware = timezone.make_aware(aware, dt_timezone.utc)
    return aware.astimezone(resolve_user_tz(user)).date()


def day_bounds_utc(day: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """Local calendar day in ``tz`` → aware UTC half-open interval [start, end)."""
    start_local = datetime.combine(day, time.min, tzinfo=tz)
    end_local = start_local + timedelta(days=1)
    return start_local.astimezone(dt_timezone.utc), end_local.astimezone(dt_timezone.utc)


def day_resets_at(user: User, day: date | None = None) -> datetime:
    """Instant (UTC) when the user's local day ends — for FE countdown."""
    tz = resolve_user_tz(user)
    d = day or user_local_today(user)
    _, end = day_bounds_utc(d, tz)
    return end


def user_daily_spend_usd(user: User, day: date | None = None) -> Decimal:
    """Sum completed BuyOrder.amount_usdt_charged for the user's local calendar day.

    Bounds are computed in the user timezone, then queried as UTC timestamps.
    """
    tz = resolve_user_tz(user)
    d = day or user_local_today(user)
    start, end = day_bounds_utc(d, tz)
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
        .order_by("threshold_usd", "sort_order", "pk")
    )


def enabled_tiers() -> list[SpendGiftTier]:
    return list(active_spend_gift_tiers_qs())


def tier_is_active_for_app(tier: SpendGiftTier) -> bool:
    gift = getattr(tier, "telegram_gift", None)
    return bool(tier.is_enabled and gift is not None and gift.is_available)


def _dec_str(value: Decimal) -> str:
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _threshold_uzs_value(tier: SpendGiftTier) -> Decimal:
    uzs = Decimal(tier.threshold_uzs or 0)
    if uzs > 0:
        return uzs.quantize(_UZS_Q)
    usd = Decimal(tier.threshold_usd or 0)
    if usd <= 0:
        return Decimal("0")
    from .fx import get_usd_uzs_rate
    from .services import get_or_create_app_config

    rate = get_usd_uzs_rate(get_or_create_app_config().usd_uzs_rate)
    if rate <= 0:
        return Decimal("0")
    return (usd * rate).quantize(_UZS_Q)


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
        "threshold_usd": _dec_str(threshold),
        "threshold_uzs": _dec_str(_threshold_uzs_value(tier)),
        "spent_usd": _dec_str(spent),
        "progress": progress,
        "unlocked": unlocked,
        "claimed_today": claimed,
        "sort_order": int(tier.sort_order),
        "gift": _serialize_gift(tier.telegram_gift, locale=locale),
    }


def grant_unlocked_spend_gifts_to_inventory(user: User) -> int:
    """Auto-credit unlocked daily spend tiers into UserGift inventory (no claim CTA).

    Idempotent per user×tier×local day via SpendGiftClaim unique slot.
    """
    if not spend_gifts_enabled():
        return 0
    if getattr(user, "is_blocked", False):
        return 0

    today = user_local_today(user)
    spent = user_daily_spend_usd(user, today)
    tiers = enabled_tiers()
    if not tiers:
        return 0

    claimed_ids = set(
        SpendGiftClaim.objects.filter(
            user=user,
            claim_date=today,
            status__in=SpendGiftClaim.ACTIVE_STATUSES,
            tier_id__in=[t.id for t in tiers],
        ).values_list("tier_id", flat=True)
    )
    granted = 0
    from .numbering import LOCK_SPEND_GIFT_CLAIM, create_with_unique_number, next_number_for

    for tier in tiers:
        threshold = Decimal(tier.threshold_usd or 0)
        if threshold <= 0 or spent < threshold:
            continue
        if tier.id in claimed_ids:
            continue
        gift = tier.telegram_gift
        if gift is None:
            continue

        def _allocate() -> int:
            return next_number_for(SpendGiftClaim, lock_key=LOCK_SPEND_GIFT_CLAIM)

        def _create(number: int) -> SpendGiftClaim:
            try:
                with transaction.atomic():
                    user_gift = UserGift.objects.create(
                        user=user,
                        telegram_gift=gift,
                        source=UserGift.SOURCE_SPEND,
                        status=UserGift.STATUS_IN_INVENTORY,
                        metadata={
                            "tier_id": str(tier.id),
                            "claim_date": today.isoformat(),
                            "mode": "inventory_auto",
                        },
                    )
                    try:
                        from .inventory_tracking import record_gift_credited

                        locale = (getattr(user, "locale", None) or "en").lower()[:2]
                        record_gift_credited(
                            user_gift=user_gift,
                            locale=locale,
                            source=UserGift.SOURCE_SPEND,
                            tier_id=str(tier.id),
                        )
                    except Exception:  # noqa: BLE001
                        logger.exception("spend_gift_event_failed user_gift=%s", user_gift.id)
                    return SpendGiftClaim.objects.create(
                        number=number,
                        user=user,
                        tier=tier,
                        telegram_gift=gift,
                        claim_date=today,
                        status=SpendGiftClaim.STATUS_COMPLETED,
                        recipient="",
                        recipient_telegram_id=0,
                        anonymous=False,
                        message="",
                        spent_usd_at_claim=spent,
                        threshold_usd=threshold,
                        provider_ref="inventory_auto",
                        completed_at=timezone.now(),
                        metadata={"user_gift_id": str(user_gift.id), "mode": "inventory_auto"},
                    )
            except IntegrityError as exc:
                if _active_claim_exists(user=user, tier=tier, day=today):
                    raise ClientError("SPEND_GIFT_CLAIMED", "Already claimed today", 409) from exc
                raise

        try:
            claim = create_with_unique_number(
                lock_key=LOCK_SPEND_GIFT_CLAIM,
                allocate=_allocate,
                create=_create,
                label="spend_gift_inventory",
            )
        except ClientError as exc:
            if exc.code == "SPEND_GIFT_CLAIMED":
                continue
            raise
        claimed_ids.add(tier.id)
        granted += 1
        _publish_claim_status(claim)
        try:
            from .domain_events import INVENTORY_CHANGED

            ug_id = (claim.metadata or {}).get("user_gift_id")
            publish_user_event(
                int(user.id),
                INVENTORY_CHANGED,
                data={"user_gift_id": ug_id, "status": UserGift.STATUS_IN_INVENTORY},
            )
        except Exception:  # noqa: BLE001
            logger.exception("spend_gift_inventory_event_failed claim=%s", claim.id)
        logger.info(
            "spend_gift_inventory_granted user=%s tier=%s claim=%s",
            user.id,
            tier.id,
            claim.id,
        )
    return granted


def list_spend_gift_progress(user: User, *, locale: str = "en") -> dict[str, Any]:
    if not spend_gifts_enabled():
        return {
            "enabled": False,
            "spent_usd": "0",
            "resets_at": day_resets_at(user).isoformat(),
            "items": [],
        }
    # Unlock → inventory before serializing so FE sees claimed_today immediately.
    try:
        grant_unlocked_spend_gifts_to_inventory(user)
    except Exception:  # noqa: BLE001
        logger.exception("spend_gift_inventory_sync_failed user=%s", user.id)
    today = user_local_today(user)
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
        "spent_usd": _dec_str(spent),
        "resets_at": day_resets_at(user, today).isoformat(),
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
    today = user_local_today(user)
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
    row["resets_at"] = day_resets_at(user, today).isoformat()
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

    today = user_local_today(user)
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
    from .gift_send import deliver_unlimited_gift

    gift = claim.telegram_gift
    deliver_unlimited_gift(
        gift_id=gift.gift_id,
        star_count=int(gift.star_count or 0),
        recipient_telegram_id=int(claim.recipient_telegram_id or 0),
        anonymous=bool(claim.anonymous),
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
        "spent_usd": _dec_str(Decimal(claim.spent_usd_at_claim or 0)),
        "threshold_usd": _dec_str(Decimal(claim.threshold_usd or 0)),
        "tier_id": str(claim.tier_id),
        "gift": _serialize_gift(claim.telegram_gift, locale=locale),
        "completed_at": claim.completed_at.isoformat() if claim.completed_at else None,
        "created_at": claim.created_at.isoformat() if claim.created_at else None,
    }
