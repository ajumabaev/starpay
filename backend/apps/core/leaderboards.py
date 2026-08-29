"""Top buyers leaderboards for the Mini App home hub."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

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
    """Aggregate completed spend; respect privacy_show_leaderboard + per-product flags."""
    qs = (
        BuyOrder.objects.filter(status=BuyOrder.STATUS_COMPLETED)
        .annotate(spent_at=Coalesce("completed_at", "updated_at"))
        .filter(spent_at__gte=starts_at, spent_at__lt=ends_at)
        .filter(user__privacy_transparent=True, user__privacy_show_leaderboard=True)
        .select_related("user", "asset")
    )
    # Sum per user with product privacy filters applied in Python (metadata-driven).
    totals: dict[int, Decimal] = {}
    for order in qs.iterator(chunk_size=500):
        user = order.user
        if not user or not getattr(user, "privacy_transparent", True):
            continue
        if not getattr(user, "privacy_show_leaderboard", True):
            continue
        meta = order.metadata if isinstance(order.metadata, dict) else {}
        product = str(meta.get("product_type") or "").strip().lower()
        if not product:
            from .services import asset_product_type

            try:
                product = asset_product_type(order.asset)
            except Exception:  # noqa: BLE001
                product = "stars"
        flag_map = {
            "stars": "privacy_show_purchases_stars",
            "premium": "privacy_show_purchases_premium",
            "gifts": "privacy_show_purchases_gifts",
            "nft": "privacy_show_purchases_nft",
        }
        flag = flag_map.get(product)
        if flag and not bool(getattr(user, flag, True)):
            continue
        totals[user.id] = totals.get(user.id, Decimal("0")) + Decimal(order.amount_fiat or 0)

    ranked = sorted(totals.items(), key=lambda item: item[1], reverse=True)[:LEADERBOARD_LIMIT]
    users = User.objects.in_bulk([uid for uid, _ in ranked])
    out: list[dict[str, Any]] = []
    for uid, total in ranked:
        user = users.get(uid)
        if not user:
            continue
        out.append(
            {
                "user_id": int(user.id),
                "name": _display_name(user),
                "total_spent": str(total.quantize(FIAT_DECIMALS)),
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
