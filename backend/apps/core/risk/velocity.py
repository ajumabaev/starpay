"""Velocity windows: payment / order counts and amounts over 5m / 1h / 24h.

Spam HOLDs use *large-ticket* counters only — micro retail (small Stars packs)
does not inflate payment-count velocity.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from django.db.models import Q, Sum
from django.utils import timezone

from ..models import BuyOrder, CryptoOperation, Payment
from .constants import VELOCITY_LARGE_MIN_UZS, VELOCITY_LARGE_WITHDRAW_STARS


@dataclass(frozen=True)
class VelocitySnapshot:
    payments_5m: int = 0
    payments_1h: int = 0
    payments_24h: int = 0
    # Large-ticket only (amount_fiat >= VELOCITY_LARGE_MIN_UZS).
    large_payments_5m: int = 0
    large_payments_1h: int = 0
    large_payments_24h: int = 0
    amount_uzs_5m: Decimal = Decimal("0")
    amount_uzs_1h: Decimal = Decimal("0")
    amount_uzs_24h: Decimal = Decimal("0")
    large_amount_uzs_5m: Decimal = Decimal("0")
    large_amount_uzs_1h: Decimal = Decimal("0")
    large_amount_uzs_24h: Decimal = Decimal("0")
    orders_24h: int = 0
    large_orders_24h: int = 0
    withdraws_24h: int = 0
    large_withdraws_24h: int = 0


def _uzs_sum(qs) -> Decimal:
    total = qs.aggregate(v=Sum("amount_fiat"))["v"]
    return Decimal(total or 0)


def _user_payments_qs(*, user_id: int):
    return Payment.objects.filter(
        status=Payment.STATUS_SUCCEEDED,
        fiat_currency__iexact="UZS",
    ).filter(
        Q(order__user_id=user_id)
        | Q(crypto_operation__user_id=user_id)
        | Q(subscription_order__user_id=user_id)
    )


def collect_velocity(*, user_id: int) -> VelocitySnapshot:
    now = timezone.now()
    t5 = now - timedelta(minutes=5)
    t1h = now - timedelta(hours=1)
    t24 = now - timedelta(hours=24)
    large_min = VELOCITY_LARGE_MIN_UZS

    pay_base = _user_payments_qs(user_id=user_id)
    p5 = pay_base.filter(succeeded_at__gte=t5)
    p1 = pay_base.filter(succeeded_at__gte=t1h)
    p24 = pay_base.filter(succeeded_at__gte=t24)
    lp5 = p5.filter(amount_fiat__gte=large_min)
    lp1 = p1.filter(amount_fiat__gte=large_min)
    lp24 = p24.filter(amount_fiat__gte=large_min)

    orders_base = BuyOrder.objects.filter(user_id=user_id, created_at__gte=t24).exclude(
        status__in=[
            BuyOrder.STATUS_CANCELLED,
            BuyOrder.STATUS_EXPIRED,
            BuyOrder.STATUS_QUOTE,
        ]
    )
    orders_24h = orders_base.count()
    large_orders_24h = orders_base.filter(amount_fiat__gte=large_min, fiat_currency__iexact="UZS").count()

    wd_base = CryptoOperation.objects.filter(
        user_id=user_id,
        op_type=CryptoOperation.OP_REWARD_WITHDRAW,
        created_at__gte=t24,
    ).exclude(status=CryptoOperation.STATUS_CANCELLED)
    withdraws_24h = wd_base.count()
    large_withdraws_24h = wd_base.filter(amount__gte=VELOCITY_LARGE_WITHDRAW_STARS).count()

    return VelocitySnapshot(
        payments_5m=p5.count(),
        payments_1h=p1.count(),
        payments_24h=p24.count(),
        large_payments_5m=lp5.count(),
        large_payments_1h=lp1.count(),
        large_payments_24h=lp24.count(),
        amount_uzs_5m=_uzs_sum(p5),
        amount_uzs_1h=_uzs_sum(p1),
        amount_uzs_24h=_uzs_sum(p24),
        large_amount_uzs_5m=_uzs_sum(lp5),
        large_amount_uzs_1h=_uzs_sum(lp1),
        large_amount_uzs_24h=_uzs_sum(lp24),
        orders_24h=orders_24h,
        large_orders_24h=large_orders_24h,
        withdraws_24h=withdraws_24h,
        large_withdraws_24h=large_withdraws_24h,
    )


def velocity_score(snap: VelocitySnapshot) -> tuple[int, list[dict]]:
    """Return (0..40-ish points, factor list). Prefer large-ticket signals for spam score."""
    score = 0
    factors: list[dict] = []

    # Count-based score from LARGE payments only (micro packs ignored).
    if snap.large_payments_5m >= 3:
        score += 20
        factors.append(
            {"code": "velocity_5m_large", "delta": 20, "payments": snap.large_payments_5m}
        )
    elif snap.large_payments_5m >= 2:
        score += 12
        factors.append(
            {"code": "velocity_5m_large", "delta": 12, "payments": snap.large_payments_5m}
        )

    if snap.large_payments_1h >= 6:
        score += 15
        factors.append(
            {"code": "velocity_1h_large", "delta": 15, "payments": snap.large_payments_1h}
        )
    elif snap.large_payments_1h >= 4:
        score += 8
        factors.append(
            {"code": "velocity_1h_large", "delta": 8, "payments": snap.large_payments_1h}
        )

    # Volume score: large-ticket aggregate (and high total as secondary).
    if snap.large_amount_uzs_5m >= Decimal("1200000"):
        score += 15
        factors.append(
            {
                "code": "large_amount_5m",
                "delta": 15,
                "amount_uzs": str(snap.large_amount_uzs_5m),
            }
        )
    elif snap.large_amount_uzs_1h >= Decimal("2000000"):
        score += 12
        factors.append(
            {
                "code": "large_amount_1h",
                "delta": 12,
                "amount_uzs": str(snap.large_amount_uzs_1h),
            }
        )
    elif snap.amount_uzs_1h >= Decimal("2000000"):
        # Many small packs summing to a huge hour — still elevate score, HOLD uses large path.
        score += 6
        factors.append(
            {"code": "amount_1h_mixed", "delta": 6, "amount_uzs": str(snap.amount_uzs_1h)}
        )

    if snap.large_orders_24h >= 8:
        score += 10
        factors.append(
            {"code": "large_orders_24h", "delta": 10, "count": snap.large_orders_24h}
        )
    elif snap.large_orders_24h >= 5:
        score += 6
        factors.append(
            {"code": "large_orders_24h", "delta": 6, "count": snap.large_orders_24h}
        )

    if snap.large_withdraws_24h >= 3:
        score += 12
        factors.append(
            {"code": "large_withdraws_24h", "delta": 12, "count": snap.large_withdraws_24h}
        )
    elif snap.large_withdraws_24h >= 2:
        score += 6
        factors.append(
            {"code": "large_withdraws_24h", "delta": 6, "count": snap.large_withdraws_24h}
        )

    return min(40, score), factors
