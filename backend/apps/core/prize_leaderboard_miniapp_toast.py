"""Deferred Mini App toast when a user returns after a closed weekly prize week."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone as dt_timezone
from typing import Any

from django.core.cache import cache
from django.utils import timezone as dj_timezone

from .models import PrizeAward, PrizeContestWeek, User
from .prize_leaderboard import BOARD_BUYERS, _prize_enabled, tashkent_week_bounds

logger = logging.getLogger(__name__)

_CACHE_KEY = "starpay:prize_win_toast:{user_id}"
_CACHE_SECONDS = 3600
# Do not fire the instant the Tashkent week ends — give payout/DM a short head start.
MIN_AFTER_WEEK_END = timedelta(minutes=20)


def _cache_key(user_id: int) -> str:
    return _CACHE_KEY.format(user_id=int(user_id))


def _award_eligible_for_toast(award: PrizeAward) -> bool:
    from .models import PrizeSlotConfig

    kind = award.kind
    if kind == PrizeSlotConfig.KIND_STARS:
        return int(award.stars_amount or 0) > 0
    if kind == PrizeSlotConfig.KIND_PREMIUM:
        return True
    if kind == PrizeSlotConfig.KIND_GIFT:
        return bool(award.telegram_gift_id)
    if kind == PrizeSlotConfig.KIND_NFT:
        return bool(award.nft_asset_id)
    return False


def _was_absent_since_week_end(*, last_miniapp_at: datetime | None, week_ends_at: datetime) -> bool:
    if last_miniapp_at is None:
        return True
    if dj_timezone.is_naive(last_miniapp_at):
        last_miniapp_at = dj_timezone.make_aware(last_miniapp_at, dt_timezone.utc)
    if dj_timezone.is_naive(week_ends_at):
        week_ends_at = dj_timezone.make_aware(week_ends_at, dt_timezone.utc)
    return last_miniapp_at < week_ends_at


def _find_unacked_award(
    user: User,
    *,
    now: datetime,
    last_activity_at: datetime | None,
) -> PrizeAward | None:
    if not _prize_enabled():
        return None

    aware_now = now
    if dj_timezone.is_naive(aware_now):
        aware_now = dj_timezone.make_aware(aware_now, dt_timezone.utc)

    cutoff = aware_now - MIN_AFTER_WEEK_END
    current_key, _, _ = tashkent_week_bounds(now=aware_now)

    qs = (
        PrizeAward.objects.filter(
            user=user,
            miniapp_win_toast_ack_at__isnull=True,
            contest_week__board=BOARD_BUYERS,
            contest_week__status__in=(
                PrizeContestWeek.STATUS_CLOSED,
                PrizeContestWeek.STATUS_PAID_OUT,
            ),
            contest_week__ends_at__lte=cutoff,
        )
        .exclude(contest_week__week_key=current_key)
        .select_related("contest_week", "telegram_gift", "nft_asset")
        .order_by("-contest_week__ends_at", "place")
    )
    for award in qs[:8]:
        if not _award_eligible_for_toast(award):
            continue
        week = award.contest_week
        if not _was_absent_since_week_end(
            last_miniapp_at=last_activity_at,
            week_ends_at=week.ends_at,
        ):
            continue
        return award
    return None


def _payload_for_award(award: PrizeAward) -> dict[str, Any]:
    """Structured fields only — Mini App owns all toast copy."""
    from .models import PrizeSlotConfig

    payload: dict[str, Any] = {
        "week_key": award.contest_week.week_key,
        "place": int(award.place),
        "prize_kind": str(award.kind or ""),
    }
    if award.kind == PrizeSlotConfig.KIND_STARS:
        payload["stars_amount"] = int(award.stars_amount or 0)
    return payload


def stash_prize_win_toast_before_session_touch(user: User) -> None:
    """Call before login overwrites ``last_miniapp_at`` — preserves one-hour eligibility."""
    try:
        now = dj_timezone.now()
        award = _find_unacked_award(user, now=now, last_activity_at=user.last_miniapp_at)
        if not award:
            return
        cache.set(_cache_key(user.id), _payload_for_award(award), timeout=_CACHE_SECONDS)
    except Exception:  # noqa: BLE001
        logger.exception("prize_win_toast_stash_failed user_id=%s", user.id)


def get_pending_prize_win_toast(user: User) -> dict[str, Any] | None:
    """Return pending win toast payload or ``None``."""
    try:
        cached = cache.get(_cache_key(user.id))
        if isinstance(cached, dict) and cached.get("week_key") and cached.get("prize_kind"):
            return cached

        now = dj_timezone.now()
        award = _find_unacked_award(user, now=now, last_activity_at=user.last_miniapp_at)
        if not award:
            return None
        return _payload_for_award(award)
    except Exception:  # noqa: BLE001
        logger.exception("prize_win_toast_get_failed user_id=%s", user.id)
        return None


def ack_prize_win_toast(*, user: User, week_key: str) -> bool:
    key = (week_key or "").strip()
    if not key:
        return False
    now = dj_timezone.now()
    updated = PrizeAward.objects.filter(
        user=user,
        contest_week__week_key=key,
        miniapp_win_toast_ack_at__isnull=True,
    ).update(miniapp_win_toast_ack_at=now)
    try:
        cache.delete(_cache_key(user.id))
    except Exception:  # noqa: BLE001
        logger.debug("prize_win_toast_cache_clear_failed", exc_info=True)
    return updated > 0