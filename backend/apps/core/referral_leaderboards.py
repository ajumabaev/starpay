"""Referral prize leaderboard — points from qualifying invitee purchases."""

from __future__ import annotations

import logging
from datetime import datetime
from decimal import Decimal
from typing import Any

from django.core.cache import cache
from django.db.models import Count
from django.db.models.functions import Coalesce
from django.utils import timezone as dj_timezone

from .leaderboards import BOARD_CACHE_TTL_SECONDS, LEADERBOARD_LIMIT, _attach_avatar_urls, _display_name
from .models import BuyOrder, User

logger = logging.getLogger(__name__)

REFERRAL_MIN_ORDER_UZS = Decimal("10000.00")
CACHE_VER_KEY = "lb:ref:v1:ver"


def invalidate_referral_leaderboards_cache() -> None:
    try:
        try:
            cache.incr(CACHE_VER_KEY)
        except ValueError:
            cache.set(CACHE_VER_KEY, _cache_version() + 1, timeout=None)
    except Exception:  # noqa: BLE001
        logger.exception("referral_leaderboard_cache_invalidate_failed")


def _cache_version() -> int:
    raw = cache.get(CACHE_VER_KEY)
    try:
        return int(raw or 1)
    except (TypeError, ValueError):
        return 1


def _top_referrers_by_points(starts_at: datetime, ends_at: datetime) -> list[dict[str, Any]]:
    rows = list(
        BuyOrder.objects.filter(
            status=BuyOrder.STATUS_COMPLETED,
            user_id__isnull=False,
            user__referred_by_id__isnull=False,
            fiat_currency="UZS",
            amount_fiat__gte=REFERRAL_MIN_ORDER_UZS,
        )
        .alias(spent_at=Coalesce("completed_at", "updated_at"))
        .filter(spent_at__gte=starts_at, spent_at__lt=ends_at)
        .values("user__referred_by_id")
        .annotate(points=Count("user_id", distinct=True))
        .order_by("-points", "user__referred_by_id")[:LEADERBOARD_LIMIT]
    )
    if not rows:
        return []

    referrer_ids = [int(row["user__referred_by_id"]) for row in rows]
    users = User.objects.in_bulk(referrer_ids)
    out: list[dict[str, Any]] = []
    for row in rows:
        uid = int(row["user__referred_by_id"])
        user = users.get(uid)
        if not user:
            continue
        points = int(row["points"] or 0)
        if points <= 0:
            continue
        out.append(
            {
                "user_id": uid,
                "name": _display_name(user),
                "points": points,
                "total_spent": str(points),
            }
        )
    return out


def cached_top_referrers(
    starts_at: datetime,
    ends_at: datetime,
    *,
    scope: str,
) -> list[dict[str, Any]]:
    ver = _cache_version()
    key = f"lb:ref:v1:{ver}:board:{scope}:{starts_at.isoformat()}"
    cached = cache.get(key)
    if isinstance(cached, list):
        return _attach_avatar_urls(cached)
    rows = _top_referrers_by_points(starts_at, ends_at)
    try:
        cache.set(key, rows, BOARD_CACHE_TTL_SECONDS)
    except Exception:  # noqa: BLE001
        logger.exception("referral_leaderboard_cache_set_failed scope=%s", scope)
    return _attach_avatar_urls(rows)