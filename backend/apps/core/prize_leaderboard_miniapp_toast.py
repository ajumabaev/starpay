"""Deferred Mini App toast when a user returns after a closed weekly prize week."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone as dt_timezone
from typing import Any

from django.core.cache import cache
from django.utils import timezone as dj_timezone

from .models import PrizeAward, PrizeContestWeek, User
from .prize_leaderboard import _prize_enabled, tashkent_week_bounds

logger = logging.getLogger(__name__)

_CACHE_KEY = "starpay:prize_win_toast:{user_id}"
_CACHE_SECONDS = 3600
# Do not fire the instant the Tashkent week ends — give payout/DM a short head start.
MIN_AFTER_WEEK_END = timedelta(minutes=20)


def _cache_key(user_id: int) -> str:
    return _CACHE_KEY.format(user_id=int(user_id))


def _normalize_locale(locale: str | None) -> str:
    raw = (locale or "en").strip().lower().replace("_", "-")
    primary = raw.split("-", 1)[0] if raw else "en"
    return primary if primary in {"en", "ru", "uz"} else "en"


def _format_premium_display(months: int, locale: str) -> str:
    m = int(months or 0)
    if locale == "ru":
        from .prize_leaderboard_notifications import _format_channel_premium_ru

        return _format_channel_premium_ru(m)
    if m == 12:
        return "1 year Premium" if locale == "en" else "1 yil Premium"
    if m == 6:
        return "6 months Premium" if locale == "en" else "6 oy Premium"
    if m == 3:
        return "3 months Premium" if locale == "en" else "3 oy Premium"
    if m == 1:
        return "1 month Premium" if locale == "en" else "1 oy Premium"
    if m > 0:
        return (
            f"{m} months Premium"
            if locale == "en"
            else f"{m} oy Premium"
        )
    return ""


def _prize_item_kind_prefix(kind: str, locale: str) -> str:
    from .models import PrizeSlotConfig

    if kind == PrizeSlotConfig.KIND_GIFT:
        if locale == "ru":
            return "подарок"
        if locale == "uz":
            return "sovg‘a"
        return "gift"
    if kind == PrizeSlotConfig.KIND_NFT:
        return "NFT"
    return ""


def _with_kind_prefix(*, kind: str, locale: str, detail: str) -> str:
    label = (detail or "").strip()
    if not label:
        return ""
    prefix = _prize_item_kind_prefix(kind, locale)
    if not prefix:
        return label[:80]
    return f"{prefix} {label}"[:96]


def format_award_prize_display(award: PrizeAward, *, locale: str | None) -> str:
    """Client-facing single-line prize label (no HTML)."""
    from .models import PrizeSlotConfig

    loc = _normalize_locale(locale)
    kind = award.kind
    if kind == PrizeSlotConfig.KIND_STARS:
        amount = int(award.stars_amount or 0)
        return f"{amount} ⭐" if amount > 0 else ""
    if kind == PrizeSlotConfig.KIND_PREMIUM:
        return _format_premium_display(int(award.premium_months or 0), loc)
    if kind == PrizeSlotConfig.KIND_GIFT and award.telegram_gift_id:
        gift = award.telegram_gift
        if gift is not None:
            title = (gift.resolve_title(loc) or gift.resolve_title("en") or "").strip()
            return _with_kind_prefix(kind=kind, locale=loc, detail=title)
        return ""
    if kind == PrizeSlotConfig.KIND_NFT and award.nft_asset_id:
        asset = award.nft_asset
        slug = (getattr(asset, "slug", None) or "").strip()
        return _with_kind_prefix(kind=kind, locale=loc, detail=slug)
    return ""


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
        prize = format_award_prize_display(award, locale=user.locale)
        if not prize:
            continue
        week = award.contest_week
        if not _was_absent_since_week_end(
            last_miniapp_at=last_activity_at,
            week_ends_at=week.ends_at,
        ):
            continue
        return award
    return None


def _payload_for_award(award: PrizeAward, *, locale: str | None) -> dict[str, Any]:
    prize = format_award_prize_display(award, locale=locale)
    return {
        "week_key": award.contest_week.week_key,
        "place": int(award.place),
        "prize": prize,
    }


def stash_prize_win_toast_before_session_touch(user: User) -> None:
    """Call before login overwrites ``last_miniapp_at`` — preserves one-hour eligibility."""
    try:
        now = dj_timezone.now()
        award = _find_unacked_award(user, now=now, last_activity_at=user.last_miniapp_at)
        if not award:
            return
        payload = _payload_for_award(award, locale=user.locale)
        cache.set(_cache_key(user.id), payload, timeout=_CACHE_SECONDS)
    except Exception:  # noqa: BLE001
        logger.exception("prize_win_toast_stash_failed user_id=%s", user.id)


def get_pending_prize_win_toast(user: User) -> dict[str, Any] | None:
    """Return pending win toast payload or ``None``."""
    try:
        cached = cache.get(_cache_key(user.id))
        if isinstance(cached, dict) and cached.get("week_key") and cached.get("prize"):
            return cached

        now = dj_timezone.now()
        award = _find_unacked_award(user, now=now, last_activity_at=user.last_miniapp_at)
        if not award:
            return None
        return _payload_for_award(award, locale=user.locale)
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