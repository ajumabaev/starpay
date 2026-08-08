"""Top buyers leaderboards for the Mini App home hub."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db.models import F, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone as dj_timezone

from .models import BuyOrder, User

LEADERBOARD_LIMIT = 5
FIAT_DECIMALS = Decimal("0.01")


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


def _top_buyers(starts_at: datetime, ends_at: datetime) -> list[dict[str, Any]]:
    rows = (
        BuyOrder.objects.filter(status=BuyOrder.STATUS_COMPLETED)
        .annotate(spent_at=Coalesce("completed_at", "updated_at"))
        .filter(spent_at__gte=starts_at, spent_at__lt=ends_at)
        .values("user_id")
        .annotate(total_spent=Sum("amount_fiat"))
        .order_by(F("total_spent").desc())[:LEADERBOARD_LIMIT]
    )
    user_ids = [row["user_id"] for row in rows]
    users = User.objects.in_bulk(user_ids)
    out: list[dict[str, Any]] = []
    for row in rows:
        user = users.get(row["user_id"])
        if not user:
            continue
        total = Decimal(row["total_spent"] or 0).quantize(FIAT_DECIMALS)
        out.append(
            {
                "user_id": int(user.id),
                "name": _display_name(user),
                "total_spent": str(total),
            }
        )
    return out


def build_leaderboards(*, viewer: User) -> dict[str, Any]:
    tz = resolve_user_timezone(viewer)
    bounds = period_bounds_utc(tz=tz)
    periods: dict[str, dict[str, str]] = {}
    boards: dict[str, list[dict[str, Any]]] = {}
    for key, (start, end) in bounds.items():
        boards[key] = _top_buyers(start, end)
        periods[key] = {
            "starts_at": start.isoformat(),
            "ends_at": end.isoformat(),
        }
    return {
        "daily": boards["daily"],
        "weekly": boards["weekly"],
        "monthly": boards["monthly"],
        "periods": periods,
    }
