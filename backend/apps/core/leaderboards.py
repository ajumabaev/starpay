"""Top buyers leaderboards for the Mini App rating page."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.core.cache import cache
from django.db.models import Sum
from django.db.models.functions import Coalesce
from django.utils import timezone as dj_timezone

from .models import BuyOrder, User

logger = logging.getLogger(__name__)

LEADERBOARD_LIMIT = 100
FIAT_DECIMALS = Decimal("0.01")

# Soft-fresh boards. Entries are heavy (SQL agg); clock fields stay live per request.
BOARD_CACHE_TTL_SECONDS = 45
CACHE_VER_KEY = "lb:v1:ver"


def resolve_user_timezone(user: User | None) -> ZoneInfo:
    name = ((user.timezone if user else "") or "UTC").strip() or "UTC"
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        return ZoneInfo("UTC")


def period_bounds_utc(*, now: datetime | None = None, tz: ZoneInfo) -> dict[str, tuple[datetime, datetime]]:
    """Calendar day / Mon–Sun week / month in ``tz``, returned as aware UTC bounds [start, end)."""
    aware_now = now or dj_timezone.now()
    if dj_timezone.is_naive(aware_now):
        aware_now = dj_timezone.make_aware(aware_now, dt_timezone.utc)
    local = aware_now.astimezone(tz)
    day_start_local = local.replace(hour=0, minute=0, second=0, microsecond=0)
    day_end_local = day_start_local + timedelta(days=1)

    week_start_local = day_start_local - timedelta(days=day_start_local.weekday())
    week_end_local = week_start_local + timedelta(days=7)

    month_start_local = day_start_local.replace(day=1)
    if month_start_local.month == 12:
        month_end_local = month_start_local.replace(year=month_start_local.year + 1, month=1)
    else:
        month_end_local = month_start_local.replace(month=month_start_local.month + 1)

    def to_utc(dt: datetime) -> datetime:
        return dt.astimezone(dt_timezone.utc)

    return {
        "daily": (to_utc(day_start_local), to_utc(day_end_local)),
        "weekly": (to_utc(week_start_local), to_utc(week_end_local)),
        "monthly": (to_utc(month_start_local), to_utc(month_end_local)),
    }


def remaining_ms(ends_at: datetime, *, now: datetime | None = None) -> int:
    """Milliseconds until ``ends_at`` from ``now`` (clamped ≥ 0)."""
    aware_now = now or dj_timezone.now()
    if dj_timezone.is_naive(aware_now):
        aware_now = dj_timezone.make_aware(aware_now, dt_timezone.utc)
    if dj_timezone.is_naive(ends_at):
        ends_at = dj_timezone.make_aware(ends_at, dt_timezone.utc)
    delta = ends_at - aware_now
    return max(0, int(delta.total_seconds() * 1000))


def _cache_version() -> int:
    raw = cache.get(CACHE_VER_KEY)
    try:
        return int(raw or 1)
    except (TypeError, ValueError):
        return 1


def invalidate_leaderboards_cache() -> None:
    """Bump board cache version after spend that can change ranks."""
    try:
        try:
            cache.incr(CACHE_VER_KEY)
        except ValueError:
            cache.set(CACHE_VER_KEY, _cache_version() + 1, timeout=None)
    except Exception:  # noqa: BLE001
        logger.exception("leaderboard_cache_invalidate_failed")
    try:
        from .referral_leaderboards import invalidate_referral_leaderboards_cache

        invalidate_referral_leaderboards_cache()
    except Exception:  # noqa: BLE001
        logger.exception("referral_leaderboard_cache_invalidate_failed")


def _display_name(user: User) -> str:
    """Prefer Telegram ``first_name last_name``; fall back to @username."""
    first = (user.telegram_first_name or getattr(user, "first_name", "") or "").strip()
    last = (user.telegram_last_name or getattr(user, "last_name", "") or "").strip()
    full = f"{first} {last}".strip()
    if full:
        return full[:64]
    uname = (user.telegram_username or "").strip()
    if uname:
        return f"@{uname}"[:64]
    return "User"


def _attach_avatar_urls(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Fresh avatar URLs on every response — board rows stay cached without photos."""
    if not rows:
        return rows
    from .user_profile_photo import nudge_profile_photo_sync, user_avatar_leaderboard_url

    users = User.objects.in_bulk([int(row["user_id"]) for row in rows])
    out: list[dict[str, Any]] = []
    for row in rows:
        uid = int(row["user_id"])
        user = users.get(uid)
        if user:
            nudge_profile_photo_sync(user)
        photo_url = user_avatar_leaderboard_url(user) if user else None
        merged = dict(row)
        merged["photo_url"] = photo_url
        out.append(merged)
    return out


def _top_buyers(starts_at: datetime, ends_at: datetime) -> list[dict[str, Any]]:
    """SQL aggregate completed spend (all buyers; no privacy opt-out)."""
    # ``alias`` keeps COALESCE out of SELECT/GROUP BY (unlike annotate-before-values).
    rows = list(
        BuyOrder.objects.filter(status=BuyOrder.STATUS_COMPLETED, user_id__isnull=False)
        .alias(spent_at=Coalesce("completed_at", "updated_at"))
        .filter(spent_at__gte=starts_at, spent_at__lt=ends_at)
        .values("user_id")
        .annotate(total=Sum("amount_fiat"))
        .order_by("-total", "user_id")[:LEADERBOARD_LIMIT]
    )
    if not rows:
        return []

    users = User.objects.in_bulk([int(row["user_id"]) for row in rows])
    out: list[dict[str, Any]] = []
    for row in rows:
        uid = int(row["user_id"])
        user = users.get(uid)
        if not user:
            continue
        total = Decimal(row["total"] or 0).quantize(FIAT_DECIMALS)
        out.append(
            {
                "user_id": int(user.id),
                "name": _display_name(user),
                "total_spent": str(total),
            }
        )
    return out


def cached_top_buyers(
    starts_at: datetime,
    ends_at: datetime,
    *,
    scope: str,
) -> list[dict[str, Any]]:
    """Cached board rows for a fixed UTC window. ``scope`` must encode TZ/week identity."""
    ver = _cache_version()
    key = f"lb:v1:{ver}:board:{scope}:{starts_at.isoformat()}"
    cached = cache.get(key)
    if isinstance(cached, list):
        return _attach_avatar_urls(cached)
    rows = _top_buyers(starts_at, ends_at)
    try:
        cache.set(key, rows, BOARD_CACHE_TTL_SECONDS)
    except Exception:  # noqa: BLE001
        logger.exception("leaderboard_cache_set_failed scope=%s", scope)
    return _attach_avatar_urls(rows)


def _tz_key(tz: ZoneInfo) -> str:
    key = getattr(tz, "key", None)
    return str(key or tz)


def build_leaderboards(*, viewer: User | None) -> dict[str, Any]:
    """Return periodic boards; ``mode=prize`` when prize week is enabled."""
    now = dj_timezone.now()
    if dj_timezone.is_naive(now):
        now = dj_timezone.make_aware(now, dt_timezone.utc)

    tz = resolve_user_timezone(viewer)
    tz_name = _tz_key(tz)
    bounds = period_bounds_utc(now=now, tz=tz)
    periods: dict[str, dict[str, Any]] = {}
    boards: dict[str, list[dict[str, Any]]] = {}
    for key, (start, end) in bounds.items():
        boards[key] = cached_top_buyers(
            start,
            end,
            scope=f"{key}:{tz_name}",
        )
        periods[key] = {
            "starts_at": start.isoformat(),
            "ends_at": end.isoformat(),
            "timezone": tz_name,
            "remaining_ms": remaining_ms(end, now=now),
        }

    from .prize_leaderboard import build_prize_payload

    prize = build_prize_payload(now=now)
    mode = "prize" if prize is not None else "periodic"
    return {
        "mode": mode,
        "server_now": now.isoformat(),
        "daily": boards["daily"],
        "weekly": boards["weekly"],
        "monthly": boards["monthly"],
        "periods": periods,
        "prize": prize,
    }


def build_referral_leaderboards(*, viewer: User | None) -> dict[str, Any]:
    """Referral weekly prize board (no day/week/month tabs on the client)."""
    now = dj_timezone.now()
    if dj_timezone.is_naive(now):
        now = dj_timezone.make_aware(now, dt_timezone.utc)

    from .prize_leaderboard import BOARD_REFERRALS, build_prize_payload

    prize = build_prize_payload(board=BOARD_REFERRALS, now=now)
    mode = "prize" if prize is not None else "periodic"
    return {
        "mode": mode,
        "server_now": now.isoformat(),
        "daily": [],
        "weekly": [],
        "monthly": [],
        "periods": {},
        "prize": prize,
    }
