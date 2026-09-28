"""Cached risk features — keep hot-path scoring off heavy SQL when possible."""

from __future__ import annotations

import logging
from datetime import timedelta
from decimal import Decimal
from typing import Any

from django.core.cache import cache
from django.utils import timezone

from ..models import BuyOrder, CryptoOperation, Payment, User, UserSubscription
from .velocity import collect_velocity

logger = logging.getLogger(__name__)

FEATURE_TTL_SEC = 45
FEATURE_KEY = "risk:feat:v2:{user_id}"
VOLUME_KEY = "risk:vol:uzs:{user_id}:{day}"
WITHDRAW_STARS_KEY = "risk:vol:wd:{user_id}:{day}"


def invalidate_user_risk_features(user_id: int | None) -> None:
    if not user_id:
        return
    try:
        cache.delete(FEATURE_KEY.format(user_id=int(user_id)))
    except Exception:  # noqa: BLE001
        logger.exception("risk_features_invalidate_failed user=%s", user_id)


def _day_key() -> str:
    return timezone.localdate().isoformat()


def _seconds_until_midnight() -> int:
    now = timezone.localtime()
    tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return max(60, int((tomorrow - now).total_seconds()))


def get_live_daily_volume_uzs(user_id: int) -> Decimal:
    """Authoritative Redis overlay for daily UZS volume (closes 45s feature race)."""
    key = VOLUME_KEY.format(user_id=int(user_id), day=_day_key())
    try:
        raw = cache.get(key)
        if raw is None:
            return Decimal("0")
        return Decimal(str(raw))
    except Exception:  # noqa: BLE001
        logger.exception("risk_volume_get_failed user=%s", user_id)
        return Decimal("0")


def get_live_daily_withdraw_stars(user_id: int) -> Decimal:
    key = WITHDRAW_STARS_KEY.format(user_id=int(user_id), day=_day_key())
    try:
        raw = cache.get(key)
        if raw is None:
            return Decimal("0")
        return Decimal(str(raw))
    except Exception:  # noqa: BLE001
        logger.exception("risk_withdraw_stars_get_failed user=%s", user_id)
        return Decimal("0")


def reserve_daily_volume_uzs(user_id: int, amount_uzs: Decimal) -> Decimal:
    """INCR daily UZS at payment/assess time. Returns new total."""
    amount = Decimal(amount_uzs or 0)
    if amount <= 0 or not user_id:
        return get_live_daily_volume_uzs(user_id)
    key = VOLUME_KEY.format(user_id=int(user_id), day=_day_key())
    try:
        # LocMem / Redis: get+set is best-effort; prefer incr when numeric.
        current = get_live_daily_volume_uzs(user_id)
        new_total = current + amount
        cache.set(key, str(new_total), timeout=_seconds_until_midnight())
        invalidate_user_risk_features(user_id)
        return new_total
    except Exception:  # noqa: BLE001
        logger.exception("risk_volume_reserve_failed user=%s", user_id)
        return get_live_daily_volume_uzs(user_id)


def reserve_daily_withdraw_stars(user_id: int, amount_stars: Decimal) -> Decimal:
    amount = Decimal(amount_stars or 0)
    if amount <= 0 or not user_id:
        return get_live_daily_withdraw_stars(user_id)
    key = WITHDRAW_STARS_KEY.format(user_id=int(user_id), day=_day_key())
    try:
        current = get_live_daily_withdraw_stars(user_id)
        new_total = current + amount
        cache.set(key, str(new_total), timeout=_seconds_until_midnight())
        invalidate_user_risk_features(user_id)
        return new_total
    except Exception:  # noqa: BLE001
        logger.exception("risk_withdraw_stars_reserve_failed user=%s", user_id)
        return get_live_daily_withdraw_stars(user_id)


def seed_daily_volume_from_sql(user_id: int, amount_uzs_24h: Decimal) -> Decimal:
    """Ensure Redis counter is at least SQL 24h sum (first touch of the day)."""
    live = get_live_daily_volume_uzs(user_id)
    sql = Decimal(amount_uzs_24h or 0)
    if sql <= live:
        return live
    key = VOLUME_KEY.format(user_id=int(user_id), day=_day_key())
    try:
        cache.set(key, str(sql), timeout=_seconds_until_midnight())
        return sql
    except Exception:  # noqa: BLE001
        return live


def count_historical_settles(user_id: int) -> int:
    buys = BuyOrder.objects.filter(user_id=user_id, status=BuyOrder.STATUS_COMPLETED).count()
    topups = CryptoOperation.objects.filter(
        user_id=user_id,
        op_type=CryptoOperation.OP_BALANCE_TOPUP,
        status=CryptoOperation.STATUS_COMPLETED,
    ).count()
    withdraws = CryptoOperation.objects.filter(
        user_id=user_id,
        op_type=CryptoOperation.OP_REWARD_WITHDRAW,
        status=CryptoOperation.STATUS_COMPLETED,
    ).count()
    subs = UserSubscription.objects.filter(user_id=user_id).exclude(
        status=UserSubscription.STATUS_CANCELLED
    ).count()
    return int(buys + topups + withdraws + subs)


def sync_settles_from_history(user: User) -> int:
    """If profile counter is 0 but history exists, backfill once (readiness fix)."""
    from .engine import get_or_create_risk_profile

    profile = get_or_create_risk_profile(user)
    current = int(profile.successful_money_settles or 0)
    if current > 0:
        return current
    hist = count_historical_settles(user.id)
    if hist > current:
        profile.successful_money_settles = hist
        profile.save(update_fields=["successful_money_settles", "updated_at"])
        invalidate_user_risk_features(user.id)
        return hist
    return current


def _profile_settles(user: User) -> int:
    return sync_settles_from_history(user)


def _daily_volume_uzs_local_day(user_id: int) -> Decimal:
    """Sum successful UZS payments since local midnight (not rolling 24h)."""
    from django.db.models import Q, Sum

    now = timezone.localtime()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    pay_base = Payment.objects.filter(
        status=Payment.STATUS_SUCCEEDED,
        fiat_currency__iexact="UZS",
        succeeded_at__gte=start,
    ).filter(
        Q(order__user_id=user_id)
        | Q(crypto_operation__user_id=user_id)
        | Q(subscription_order__user_id=user_id)
    )
    total = pay_base.aggregate(v=Sum("amount_fiat"))["v"]
    return Decimal(total or 0)


def _daily_withdraw_stars_sql(user_id: int) -> Decimal:
    from django.db.models import Sum

    now = timezone.localtime()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    total = (
        CryptoOperation.objects.filter(
            user_id=user_id,
            op_type=CryptoOperation.OP_REWARD_WITHDRAW,
            created_at__gte=start,
        )
        .exclude(status=CryptoOperation.STATUS_CANCELLED)
        .aggregate(v=Sum("amount"))["v"]
    )
    return Decimal(total or 0)


def build_user_risk_features(user: User) -> dict[str, Any]:
    """Fresh feature snapshot (DB). Prefer get_user_risk_features for hot path."""
    snap = collect_velocity(user_id=user.id)
    day_vol = _daily_volume_uzs_local_day(user.id)
    live_vol = seed_daily_volume_from_sql(user.id, day_vol)
    wd_sql = _daily_withdraw_stars_sql(user.id)
    wd_live = get_live_daily_withdraw_stars(user.id)
    if wd_sql > wd_live:
        try:
            cache.set(
                WITHDRAW_STARS_KEY.format(user_id=user.id, day=_day_key()),
                str(wd_sql),
                timeout=_seconds_until_midnight(),
            )
            wd_live = wd_sql
        except Exception:  # noqa: BLE001
            wd_live = max(wd_sql, wd_live)
    return {
        "successful_settles": _profile_settles(user),
        "daily_volume_uzs": str(day_vol),
        "daily_volume_uzs_live": str(live_vol),
        "daily_withdraw_stars": str(wd_live),
        "velocity": {
            "payments_5m": snap.payments_5m,
            "payments_1h": snap.payments_1h,
            "payments_24h": snap.payments_24h,
            "large_payments_5m": snap.large_payments_5m,
            "large_payments_1h": snap.large_payments_1h,
            "large_payments_24h": snap.large_payments_24h,
            "amount_uzs_5m": str(snap.amount_uzs_5m),
            "amount_uzs_1h": str(snap.amount_uzs_1h),
            "amount_uzs_24h": str(snap.amount_uzs_24h),
            "large_amount_uzs_5m": str(snap.large_amount_uzs_5m),
            "large_amount_uzs_1h": str(snap.large_amount_uzs_1h),
            "large_amount_uzs_24h": str(snap.large_amount_uzs_24h),
            "orders_24h": snap.orders_24h,
            "large_orders_24h": snap.large_orders_24h,
            "withdraws_24h": snap.withdraws_24h,
            "large_withdraws_24h": snap.large_withdraws_24h,
        },
        "built_at": timezone.now().isoformat(),
    }


def get_user_risk_features(user: User) -> dict[str, Any]:
    key = FEATURE_KEY.format(user_id=user.id)
    cached = cache.get(key)
    if isinstance(cached, dict) and "successful_settles" in cached:
        # Always overlay live Redis volume so TTL cannot under-enforce daily caps.
        data = dict(cached)
        data.pop("volume_reserved", None)
        live = get_live_daily_volume_uzs(user.id)
        sql = Decimal(str(data.get("daily_volume_uzs") or 0))
        data["daily_volume_uzs_live"] = str(max(live, sql))
        data["daily_withdraw_stars"] = str(
            max(get_live_daily_withdraw_stars(user.id), Decimal(str(data.get("daily_withdraw_stars") or 0)))
        )
        if consume_volume_reserved_flag(user.id):
            data["volume_reserved"] = True
        return data
    data = build_user_risk_features(user)
    reserved = consume_volume_reserved_flag(user.id)
    to_cache = dict(data)
    to_cache.pop("volume_reserved", None)
    try:
        cache.set(key, to_cache, timeout=FEATURE_TTL_SEC)
    except Exception:  # noqa: BLE001
        logger.exception("risk_features_cache_set_failed user=%s", user.id)
    if reserved:
        data["volume_reserved"] = True
    return data


def note_payment_for_risk(*, user: User | None, amount_uzs: Decimal | None = None) -> None:
    """Call when a payment succeeds — before assess — so volume + cache are fresh."""
    if user is None or not getattr(user, "id", None):
        return
    try:
        if amount_uzs is not None and Decimal(amount_uzs) > 0:
            reserve_daily_volume_uzs(user.id, Decimal(amount_uzs))
        invalidate_user_risk_features(user.id)
        # Mark next feature read so decide does not double-count amount.
        try:
            cache.set(
                f"risk:vol:reserved:{user.id}:{_day_key()}",
                "1",
                timeout=120,
            )
        except Exception:  # noqa: BLE001
            pass
    except Exception:  # noqa: BLE001
        logger.exception("note_payment_for_risk_failed user=%s", getattr(user, "id", None))


def consume_volume_reserved_flag(user_id: int) -> bool:
    key = f"risk:vol:reserved:{user_id}:{_day_key()}"
    try:
        if cache.get(key):
            cache.delete(key)
            return True
    except Exception:  # noqa: BLE001
        return False
    return False


def record_successful_money_settle(
    *,
    user: User | None,
    kind: str = "order",
    amount_uzs: Decimal | None = None,
    amount_stars: Decimal | None = None,
) -> None:
    """Increment trust counter after a real successful money outcome."""
    if user is None or not getattr(user, "id", None):
        return
    from .engine import get_or_create_risk_profile

    try:
        if kind == "withdraw" and amount_stars is not None:
            reserve_daily_withdraw_stars(user.id, Decimal(amount_stars))
        elif amount_uzs is not None and Decimal(amount_uzs) > 0:
            # Payment path may already have reserved; only bump if settle-only.
            pass
        profile = get_or_create_risk_profile(user)
        # Ensure we never stay at 0 when history already exists.
        if int(profile.successful_money_settles or 0) == 0:
            sync_settles_from_history(user)
            profile.refresh_from_db()
        profile.successful_money_settles = int(profile.successful_money_settles or 0) + 1
        fields = ["successful_money_settles", "updated_at"]
        rehab_finished = False
        if getattr(profile, "rehab_required", False) and not profile.risk_hold_active:
            target = int(getattr(profile, "rehab_until_settles", 0) or 0)
            if target <= 0:
                from .constants import REHAB_SETTLES_REQUIRED

                target = int(profile.successful_money_settles) + int(REHAB_SETTLES_REQUIRED) - 1
            if profile.successful_money_settles >= target:
                profile.rehab_required = False
                profile.rehab_until_settles = 0
                fields.extend(["rehab_required", "rehab_until_settles"])
                rehab_finished = True
        profile.save(update_fields=fields)
        if rehab_finished:
            from .events import record_risk_event

            record_risk_event(
                user=user,
                event_type="rehab_cleared",
                source="system",
                code="REHAB_DONE",
                reason="Trust rehab finished after successful settles",
                metadata={
                    "settles": int(profile.successful_money_settles),
                    "limit_penalty_bp": int(profile.limit_penalty_bp or 0),
                },
            )
        try:
            from .personal import note_clean_settle_limit_bump

            if not profile.risk_hold_active:
                note_clean_settle_limit_bump(profile)
        except Exception:  # noqa: BLE001
            logger.exception("limit_bonus_on_settle_failed user=%s", user.id)
        invalidate_user_risk_features(user.id)
        logger.info(
            "risk_settle_recorded user=%s kind=%s settles=%s amount_uzs=%s",
            user.id,
            kind,
            profile.successful_money_settles,
            amount_uzs,
        )
    except Exception:  # noqa: BLE001
        logger.exception(
            "record_successful_money_settle_failed user=%s kind=%s",
            getattr(user, "id", None),
            kind,
        )
