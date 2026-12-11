"""Weekly prize leaderboard (Asia/Tashkent) — read path + payout."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from django.db import transaction
from django.utils import timezone as dj_timezone

from .leaderboards import cached_top_buyers, remaining_ms
from .models import (
    AppConfigSingleton,
    NftAsset,
    PrizeAward,
    PrizeContestWeek,
    PrizeSlotConfig,
    RewardLedgerEntry,
    UserGift,
    UserNft,
)
from .rewards import apply_reward_ledger_entry

logger = logging.getLogger(__name__)

PRIZE_TZ = ZoneInfo("Asia/Tashkent")

BOARD_BUYERS = PrizeSlotConfig.BOARD_BUYERS
BOARD_REFERRALS = PrizeSlotConfig.BOARD_REFERRALS


def tashkent_week_bounds(*, now: datetime | None = None) -> tuple[str, datetime, datetime]:
    """Return (week_key, starts_at_utc, ends_at_utc) for Mon 00:00 Asia/Tashkent week."""
    aware_now = now or dj_timezone.now()
    if dj_timezone.is_naive(aware_now):
        aware_now = dj_timezone.make_aware(aware_now, dt_timezone.utc)
    local = aware_now.astimezone(PRIZE_TZ)
    day_start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    week_start_local = day_start - timedelta(days=day_start.weekday())
    week_end_local = week_start_local + timedelta(days=7)
    iso = week_start_local.isocalendar()
    week_key = f"{iso.year}-W{iso.week:02d}"
    starts_at = week_start_local.astimezone(dt_timezone.utc)
    ends_at = week_end_local.astimezone(dt_timezone.utc)
    return week_key, starts_at, ends_at


def _prize_enabled_for_board(board: str = BOARD_BUYERS) -> bool:
    """Buyer and referral weekly contests use separate App Config toggles and prize slots."""
    cfg = AppConfigSingleton.objects.order_by("id").first()
    if not cfg:
        return False
    if board == BOARD_REFERRALS:
        return bool(getattr(cfg, "referral_prize_leaderboard_enabled", False))
    return bool(getattr(cfg, "prize_leaderboard_enabled", False))


def _prize_enabled() -> bool:
    return _prize_enabled_for_board(BOARD_BUYERS)


def _slots_by_place(board: str = BOARD_BUYERS) -> dict[int, PrizeSlotConfig]:
    rows = PrizeSlotConfig.objects.filter(is_active=True, board=board).select_related(
        "telegram_gift",
        "telegram_gift__media_revision",
        "nft_asset",
    )
    return {int(row.place): row for row in rows}


def _slot_for_place(place: int, slots: dict[int, PrizeSlotConfig]) -> PrizeSlotConfig | None:
    if place in (1, 2, 3):
        return slots.get(place)
    return slots.get(PrizeSlotConfig.PLACE_OTHERS)


def _gift_image_url(gift) -> str | None:
    if gift is None:
        return None
    try:
        from .gift_media_proxy import gift_public_media_urls

        media = gift_public_media_urls(gift)
        url = media.get("thumb_url") or media.get("preview_url") or None
        return url
    except Exception:  # noqa: BLE001
        logger.exception("prize_gift_media_failed gift_id=%s", getattr(gift, "gift_id", None))
        return None


def _nft_image_url(asset: NftAsset | None) -> str | None:
    if asset is None:
        return None
    slug = (getattr(asset, "slug", None) or "").strip()
    if slug:
        return f"/api/nfts/{slug}/preview-image"
    meta = asset.metadata if isinstance(getattr(asset, "metadata", None), dict) else {}
    for key in ("preview_url", "thumb_url", "image_url"):
        val = (meta.get(key) or "").strip()
        if val:
            return val
    return None


def format_prize_chip(
    slot: PrizeSlotConfig | None,
) -> tuple[str | None, str | None, str | None]:
    """Return (prize_label, prize_image_url, prize_kind) for a leaderboard entry."""
    if slot is None:
        return None, None, None
    override = (slot.label_override or "").strip()
    kind = slot.kind
    if kind == PrizeSlotConfig.KIND_STARS:
        label = override or (f"+{slot.stars_amount}" if slot.stars_amount > 0 else None)
        return label, None, kind
    if kind == PrizeSlotConfig.KIND_GIFT:
        gift = slot.telegram_gift
        label = override or (gift.resolve_title("en")[:24] if gift else None)
        return label, _gift_image_url(gift), kind
    if kind == PrizeSlotConfig.KIND_NFT:
        asset = slot.nft_asset
        slug = (getattr(asset, "slug", None) or "")[:24]
        label = override or (slug or None)
        return label, _nft_image_url(asset), kind
    if kind == PrizeSlotConfig.KIND_PREMIUM:
        months = int(slot.premium_months or 0)
        # Compact chip text; FE appends CrownIcon (same mark as home Premium CTA).
        label = override or (f"{months}m" if months in {3, 6, 12} else None)
        return label, None, kind
    return None, None, kind


def annotate_prize_entries(
    entries: list[dict[str, Any]],
    *,
    board: str = BOARD_BUYERS,
) -> list[dict[str, Any]]:
    slots = _slots_by_place(board)
    out: list[dict[str, Any]] = []
    for index, entry in enumerate(entries):
        place = index + 1
        slot = _slot_for_place(place, slots)
        label, image, kind = format_prize_chip(slot)
        row = dict(entry)
        row["prize_label"] = label
        row["prize_image_url"] = image
        row["prize_kind"] = kind
        out.append(row)
    return out


def ensure_current_open_week(
    *,
    board: str = BOARD_BUYERS,
    now: datetime | None = None,
) -> PrizeContestWeek | None:
    """Materialize the current Tashkent week as OPEN when prize mode is enabled.

    Public leaderboard reads compute the window live and do not need a DB row, but
    admin / payout workflows list PrizeContestWeek — without this, a new week never
    appears until the previous week is closed by the payout task (which only
    get_or_creates the *previous* week as CLOSED).
    """
    if not _prize_enabled_for_board(board):
        return None
    aware_now = now or dj_timezone.now()
    if dj_timezone.is_naive(aware_now):
        aware_now = dj_timezone.make_aware(aware_now, dt_timezone.utc)
    week_key, starts_at, ends_at = tashkent_week_bounds(now=aware_now)
    week, _created = PrizeContestWeek.objects.get_or_create(
        board=board,
        week_key=week_key,
        defaults={
            "starts_at": starts_at,
            "ends_at": ends_at,
            "status": PrizeContestWeek.STATUS_OPEN,
        },
    )
    return week


def build_prize_payload(
    *,
    board: str = BOARD_BUYERS,
    now: datetime | None = None,
) -> dict[str, Any] | None:
    """Active weekly prize board, or None when disabled (periodic mode).

    Contest window is always Mon 00:00 → next Mon Asia/Tashkent — independent of
    the viewer's profile timezone. ``remaining_ms`` is computed against that end.
    """
    if not _prize_enabled_for_board(board):
        return None
    aware_now = now or dj_timezone.now()
    if dj_timezone.is_naive(aware_now):
        aware_now = dj_timezone.make_aware(aware_now, dt_timezone.utc)
    week_key, starts_at, ends_at = tashkent_week_bounds(now=aware_now)
    ensure_current_open_week(board=board, now=aware_now)
    if board == BOARD_REFERRALS:
        from .referral_leaderboards import cached_top_referrers

        ranked = cached_top_referrers(starts_at, ends_at, scope=f"prize:{week_key}")
    else:
        ranked = cached_top_buyers(starts_at, ends_at, scope=f"prize:{week_key}")
    entries = annotate_prize_entries(ranked, board=board)
    return {
        "starts_at": starts_at.isoformat(),
        "ends_at": ends_at.isoformat(),
        # Fixed contest TZ — clients must use prize.remaining_ms / ends_at, not viewer TZ.
        "timezone": PRIZE_TZ.key if hasattr(PRIZE_TZ, "key") else "Asia/Tashkent",
        "week_key": week_key,
        "remaining_ms": remaining_ms(ends_at, now=aware_now),
        "entries": entries,
    }


def _award_idempotency_key(*, board: str, week_key: str, user_id: int, place: int) -> str:
    if board == BOARD_BUYERS:
        return f"prize:{week_key}:{user_id}:{place}"
    return f"referral:prize:{week_key}:{user_id}:{place}"


def _create_awards_for_week(week: PrizeContestWeek) -> int:
    from .leaderboards import _top_buyers
    from .referral_leaderboards import _top_referrers_by_points

    board = getattr(week, "board", BOARD_BUYERS) or BOARD_BUYERS
    slots = _slots_by_place(board)
    # Payout must see live totals — bypass read cache.
    if board == BOARD_REFERRALS:
        ranked = _top_referrers_by_points(week.starts_at, week.ends_at)
    else:
        ranked = _top_buyers(week.starts_at, week.ends_at)
    created = 0
    for index, row in enumerate(ranked):
        place = index + 1
        slot = _slot_for_place(place, slots)
        if slot is None:
            continue
        score = row.get("total_spent", row.get("points", 0))
        key = _award_idempotency_key(
            board=board,
            week_key=week.week_key,
            user_id=int(row["user_id"]),
            place=place,
        )
        _award, was_created = PrizeAward.objects.get_or_create(
            idempotency_key=key,
            defaults={
                "contest_week": week,
                "user_id": int(row["user_id"]),
                "place": place,
                "total_spent": Decimal(str(score)),
                "kind": slot.kind,
                "stars_amount": int(slot.stars_amount or 0)
                if slot.kind == PrizeSlotConfig.KIND_STARS
                else 0,
                "premium_months": (
                    int(slot.premium_months)
                    if slot.kind == PrizeSlotConfig.KIND_PREMIUM and slot.premium_months
                    else None
                ),
                "telegram_gift": slot.telegram_gift if slot.kind == PrizeSlotConfig.KIND_GIFT else None,
                "nft_asset": slot.nft_asset if slot.kind == PrizeSlotConfig.KIND_NFT else None,
                "status": PrizeAward.STATUS_PENDING,
            },
        )
        if was_created:
            created += 1
    return created


@transaction.atomic
def fulfill_award(award_id) -> PrizeAward:
    """Idempotent single-award fulfillment (stars → balance, gift/nft → inventory)."""
    # Only lock non-nullable joins: nullable select_related + FOR UPDATE fails on Postgres.
    award = (
        PrizeAward.objects.select_for_update()
        .select_related("user", "contest_week")
        .get(pk=award_id)
    )
    if award.status in {
        PrizeAward.STATUS_CREDITED,
        PrizeAward.STATUS_INVENTORY,
        PrizeAward.STATUS_SKIPPED,
    }:
        return award

    try:
        if award.kind == PrizeAward.KIND_STARS:
            if award.stars_amount <= 0:
                award.status = PrizeAward.STATUS_SKIPPED
                award.failure_code = "EMPTY_STARS"
                award.failure_reason = "stars_amount is 0"
                award.save(update_fields=["status", "failure_code", "failure_reason", "updated_at"])
                return award
            entry = apply_reward_ledger_entry(
                user=award.user,
                entry_type=RewardLedgerEntry.CREDIT,
                amount=Decimal(award.stars_amount),
                reason=RewardLedgerEntry.REASON_PRIZE_LEADERBOARD,
                idempotency_key=award.idempotency_key,
                metadata={
                    "week_key": award.contest_week.week_key,
                    "place": award.place,
                },
            )
            award.reward_ledger_entry = entry
            award.status = PrizeAward.STATUS_CREDITED
            award.failure_code = ""
            award.failure_reason = ""
            award.save(
                update_fields=[
                    "reward_ledger_entry",
                    "status",
                    "failure_code",
                    "failure_reason",
                    "updated_at",
                ]
            )
            return award

        if award.kind == PrizeAward.KIND_GIFT:
            gift = award.telegram_gift
            if gift is None:
                award.status = PrizeAward.STATUS_FAILED
                award.failure_code = "MISSING_GIFT"
                award.failure_reason = "telegram_gift is null"
                award.save(update_fields=["status", "failure_code", "failure_reason", "updated_at"])
                return award
            if award.user_gift_id:
                award.status = PrizeAward.STATUS_INVENTORY
                award.save(update_fields=["status", "updated_at"])
                return award
            user_gift = UserGift.objects.create(
                user=award.user,
                telegram_gift=gift,
                source=UserGift.SOURCE_PRIZE,
                status=UserGift.STATUS_IN_INVENTORY,
                metadata={"week_key": award.contest_week.week_key, "place": award.place},
            )
            award.user_gift = user_gift
            award.status = PrizeAward.STATUS_INVENTORY
            award.failure_code = ""
            award.failure_reason = ""
            award.save(
                update_fields=[
                    "user_gift",
                    "status",
                    "failure_code",
                    "failure_reason",
                    "updated_at",
                ]
            )
            try:
                from .inventory_tracking import record_gift_credited

                locale = (getattr(award.user, "locale", None) or "en").lower()[:2]
                record_gift_credited(
                    user_gift=user_gift,
                    locale=locale,
                    source=UserGift.SOURCE_PRIZE,
                    week_key=award.contest_week.week_key,
                    place=award.place,
                )
            except Exception:  # noqa: BLE001
                logger.exception("prize_gift_event_failed award=%s", award.pk)
            return award

        if award.kind == PrizeAward.KIND_NFT:
            asset = award.nft_asset
            if asset is None:
                award.status = PrizeAward.STATUS_FAILED
                award.failure_code = "MISSING_NFT"
                award.failure_reason = "nft_asset is null"
                award.save(update_fields=["status", "failure_code", "failure_reason", "updated_at"])
                return award
            ownership = UserNft.objects.select_for_update().filter(asset=asset).first()
            if ownership is None:
                ownership = UserNft.objects.create(
                    asset=asset,
                    owner=award.user,
                    status=UserNft.STATUS_IN_INVENTORY,
                    metadata={
                        "source": "prize_leaderboard",
                        "week_key": award.contest_week.week_key,
                    },
                )
            elif ownership.owner_id and ownership.owner_id != award.user_id:
                award.status = PrizeAward.STATUS_FAILED
                award.failure_code = "NFT_OWNED"
                award.failure_reason = "nft already owned by another user"
                award.save(update_fields=["status", "failure_code", "failure_reason", "updated_at"])
                return award
            else:
                ownership.owner = award.user
                ownership.status = UserNft.STATUS_IN_INVENTORY
                ownership.save(update_fields=["owner", "status", "updated_at"])
            award.user_nft = ownership
            award.status = PrizeAward.STATUS_INVENTORY
            award.failure_code = ""
            award.failure_reason = ""
            award.save(
                update_fields=[
                    "user_nft",
                    "status",
                    "failure_code",
                    "failure_reason",
                    "updated_at",
                ]
            )
            return award

        if award.kind == PrizeAward.KIND_PREMIUM:
            months = int(award.premium_months or 0)
            if months not in {3, 6, 12}:
                award.status = PrizeAward.STATUS_FAILED
                award.failure_code = "INVALID_PREMIUM_MONTHS"
                award.failure_reason = f"unsupported premium_months={months}"
                award.save(update_fields=["status", "failure_code", "failure_reason", "updated_at"])
                return award
            from .inventory_tracking import record_premium_grant
            from .models import UserPremiumGrant

            if UserPremiumGrant.objects.filter(prize_award=award).exists():
                award.status = PrizeAward.STATUS_INVENTORY
                award.save(update_fields=["status", "failure_code", "failure_reason", "updated_at"])
                return award
            record_premium_grant(
                user=award.user,
                months=months,
                source=UserPremiumGrant.SOURCE_PRIZE,
                prize_award=award,
                metadata={"week_key": award.contest_week.week_key, "place": award.place},
            )
            award.status = PrizeAward.STATUS_INVENTORY
            award.failure_code = ""
            award.failure_reason = ""
            award.save(update_fields=["status", "failure_code", "failure_reason", "updated_at"])
            return award

        award.status = PrizeAward.STATUS_FAILED
        award.failure_code = "UNKNOWN_KIND"
        award.failure_reason = f"unsupported kind={award.kind}"
        award.save(update_fields=["status", "failure_code", "failure_reason", "updated_at"])
        return award
    except Exception as exc:  # noqa: BLE001
        logger.exception("prize_award_fulfill_failed award=%s", award.pk)
        award.status = PrizeAward.STATUS_FAILED
        award.failure_code = "FULFILL_ERROR"
        award.failure_reason = str(exc)[:240]
        award.save(update_fields=["status", "failure_code", "failure_reason", "updated_at"])
        return award


def payout_closed_weeks(*, now: datetime | None = None) -> dict[str, Any]:
    """Close ended open weeks, create awards, fulfill pending/failed rows."""
    aware_now = now or dj_timezone.now()
    if dj_timezone.is_naive(aware_now):
        aware_now = dj_timezone.make_aware(aware_now, dt_timezone.utc)

    closed = 0
    created = 0
    fulfilled = 0
    failed = 0

    # Keep the live Tashkent week materialized as OPEN. Ended weeks are closed below
    # from existing OPEN rows — do not resurrect a deleted previous week_key.
    if _prize_enabled_for_board(BOARD_BUYERS):
        ensure_current_open_week(board=BOARD_BUYERS, now=aware_now)
    if _prize_enabled_for_board(BOARD_REFERRALS):
        ensure_current_open_week(board=BOARD_REFERRALS, now=aware_now)

    due_weeks = list(
        PrizeContestWeek.objects.filter(
            status__in=[PrizeContestWeek.STATUS_OPEN, PrizeContestWeek.STATUS_CLOSED],
            ends_at__lte=aware_now,
        ).exclude(status=PrizeContestWeek.STATUS_PAID_OUT)
    )

    for week in due_weeks:
        with transaction.atomic():
            locked = PrizeContestWeek.objects.select_for_update().get(pk=week.pk)
            publish_week_id: int | None = None
            if locked.status == PrizeContestWeek.STATUS_OPEN and locked.ends_at <= aware_now:
                locked.status = PrizeContestWeek.STATUS_CLOSED
                locked.save(update_fields=["status", "updated_at"])
                closed += 1
                publish_week_id = int(locked.pk)
            created += _create_awards_for_week(locked)

        if publish_week_id is not None and locked.board == BOARD_BUYERS:
            from .prize_leaderboard_notifications import publish_prize_week_results

            try:
                publish_prize_week_results(week_id=publish_week_id)
            except Exception:  # noqa: BLE001
                logger.exception("prize_results_publish_failed week_id=%s", publish_week_id)

    pending_ids = list(
        PrizeAward.objects.filter(
            status__in=[PrizeAward.STATUS_PENDING, PrizeAward.STATUS_FAILED],
            contest_week__ends_at__lte=aware_now,
        )
        .order_by("created_at")
        .values_list("id", flat=True)[:500]
    )
    for award_id in pending_ids:
        result = fulfill_award(award_id)
        if result.status in {PrizeAward.STATUS_CREDITED, PrizeAward.STATUS_INVENTORY, PrizeAward.STATUS_SKIPPED}:
            fulfilled += 1
        elif result.status == PrizeAward.STATUS_FAILED:
            failed += 1

    # Mark weeks paid_out when no pending/failed remain.
    for week in due_weeks:
        remaining = PrizeAward.objects.filter(
            contest_week_id=week.pk,
            status__in=[PrizeAward.STATUS_PENDING, PrizeAward.STATUS_FAILED],
        ).exists()
        if not remaining:
            PrizeContestWeek.objects.filter(pk=week.pk).exclude(
                status=PrizeContestWeek.STATUS_PAID_OUT
            ).update(status=PrizeContestWeek.STATUS_PAID_OUT)

    return {
        "ok": True,
        "closed": closed,
        "created": created,
        "fulfilled": fulfilled,
        "failed": failed,
    }
