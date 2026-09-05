"""Subscription plans, card payment, and buy-quote discount."""

from __future__ import annotations

import logging
import secrets
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .domain_events import SUBSCRIPTION_STATUS_CHANGED
from .event_bus import publish_user_event
from .exceptions import ClientError
from .models import (
    Payment,
    SubscriptionOrder,
    SubscriptionPlan,
    User,
    UserSubscription,
)

logger = logging.getLogger(__name__)

FIAT_DECIMALS = Decimal("0.01")
MAX_DISCOUNT_PERCENT = Decimal("50")


def get_active_subscription(user: User) -> UserSubscription | None:
    now = timezone.now()
    return (
        UserSubscription.objects.select_related("plan")
        .filter(user=user, status=UserSubscription.STATUS_ACTIVE, ends_at__gt=now)
        .order_by("-ends_at")
        .first()
    )


def subscription_discount_for_user(user: User | None) -> tuple[Decimal, SubscriptionPlan | None]:
    if user is None:
        return Decimal("0"), None
    active = get_active_subscription(user)
    if not active or not active.plan_id:
        return Decimal("0"), None
    plan = active.plan
    if not plan.is_enabled:
        return Decimal("0"), None
    pct = Decimal(plan.discount_percent or 0)
    if pct < 0:
        pct = Decimal("0")
    if pct > MAX_DISCOUNT_PERCENT:
        pct = MAX_DISCOUNT_PERCENT
    return pct.quantize(Decimal("0.01")), plan


def apply_subscription_discount(
    *,
    usdt_charged: Decimal,
    usdt_cost_floor: Decimal,
    discount_percent: Decimal,
) -> Decimal:
    """Reduce charged USDT by the full subscription discount % (may be below cost+gas).

    ``usdt_cost_floor`` is kept for call-site compatibility and is intentionally unused —
    advertised plan discounts must match ``before × (100−pct)/100`` on the quote.
    """
    del usdt_cost_floor  # API compat; full % off is intentional product policy.
    charged = Decimal(usdt_charged)
    pct = Decimal(discount_percent or 0)
    if pct <= 0 or charged <= 0:
        return charged
    return (charged * (Decimal("100") - pct) / Decimal("100")).quantize(
        Decimal("0.000001"), rounding=ROUND_HALF_UP
    )


def next_subscription_order_number() -> int:
    last = (
        SubscriptionOrder.objects.select_for_update()
        .order_by("-number")
        .values_list("number", flat=True)
        .first()
    )
    return int(last or 0) + 1


def serialize_subscription_plan(plan: SubscriptionPlan) -> dict[str, Any]:
    return {
        "code": plan.code,
        "title": plan.title,
        "description": plan.description or "",
        "discount_percent": str(plan.discount_percent),
        "price_uzs": str(plan.price_uzs),
        "duration_days": plan.duration_days,
    }


def serialize_subscription_order(order: SubscriptionOrder) -> dict[str, Any]:
    from .services import serialize_payment

    payment = order.payments.select_related("card").order_by("-created_at").first()
    return {
        "id": str(order.id),
        "number": order.number,
        "status": order.status,
        "plan_code": order.plan.code if order.plan_id else None,
        "discount_percent": str(order.discount_percent),
        "amount_fiat": str(order.amount_fiat),
        "fiat_currency": order.fiat_currency,
        "duration_days": order.duration_days,
        "paid_at": order.paid_at.isoformat() if order.paid_at else None,
        "created_at": order.created_at.isoformat(),
        "payment": serialize_payment(payment),
    }


@transaction.atomic
def create_subscription_order(
    *,
    user: User,
    plan_code: str,
    idempotency_key: str,
) -> SubscriptionOrder:
    from .services import _assign_unique_amount_to_pay, _pick_active_card, get_or_create_app_config

    key = (idempotency_key or "").strip()
    if not key or len(key) > 128:
        raise ClientError("INVALID_IDEMPOTENCY_KEY", "Idempotency key is required", 400)

    existing = SubscriptionOrder.objects.filter(idempotency_key=key).first()
    if existing:
        if existing.user_id != user.id:
            raise ClientError("IDEMPOTENCY_CONFLICT", "Idempotency key already used", 409)
        return existing

    if get_active_subscription(user):
        raise ClientError("ALREADY_SUBSCRIBED", "An active subscription already exists", 409)

    plan = (
        SubscriptionPlan.objects.select_for_update()
        .filter(code=(plan_code or "").strip(), is_enabled=True)
        .first()
    )
    if not plan:
        raise ClientError("PLAN_NOT_FOUND", "Subscription plan not found", 404)

    # Cancel other pending subscription payments for this user.
    pending = list(
        SubscriptionOrder.objects.select_for_update(of=("self",)).filter(
            user=user, status=SubscriptionOrder.STATUS_PENDING_PAYMENT
        )
    )
    for row in pending:
        pay = row.payments.select_for_update(of=("self",)).order_by("-created_at").first()
        if pay and pay.status == Payment.STATUS_PENDING:
            pay.status = Payment.STATUS_CANCELLED
            pay.archived_payment_id = pay.payment_id
            pay.payment_id = None
            pay.save(update_fields=["status", "archived_payment_id", "payment_id", "updated_at"])
        row.status = SubscriptionOrder.STATUS_CANCELLED
        row.save(update_fields=["status", "updated_at"])

    get_or_create_app_config()
    order = SubscriptionOrder.objects.create(
        number=next_subscription_order_number(),
        user=user,
        plan=plan,
        status=SubscriptionOrder.STATUS_PENDING_PAYMENT,
        fiat_currency="UZS",
        amount_fiat=Decimal(plan.price_uzs).quantize(FIAT_DECIMALS),
        discount_percent=plan.discount_percent,
        duration_days=plan.duration_days,
        idempotency_key=key,
    )
    card = _pick_active_card()
    base_uzs = int(Decimal(order.amount_fiat).to_integral_value(rounding="ROUND_CEILING"))
    if base_uzs <= 0:
        raise ClientError("INVALID_AMOUNT", "Plan price too small", 400)
    from django.db import IntegrityError

    from .services import FIAT_DECIMALS as _FIAT
    from .services import PAYMENT_SUFFIX_MAX

    used_amounts: set | None = None
    last_err = None
    for _ in range(PAYMENT_SUFFIX_MAX + 1):
        amount_to_pay, payment_id = _assign_unique_amount_to_pay(
            base_uzs=base_uzs,
            used_amounts=used_amounts,
        )
        try:
            with transaction.atomic():
                Payment.objects.create(
                    order=None,
                    subscription_order=order,
                    provider=Payment.PROVIDER_CARD_TG,
                    status=Payment.STATUS_PENDING,
                    fiat_currency="UZS",
                    amount_fiat=order.amount_fiat,
                    amount_to_pay=amount_to_pay,
                    payment_id=payment_id,
                    card=card,
                    expires_at=None,
                    idempotency_key=f"subpay:{key}",
                )
            break
        except IntegrityError as exc:
            last_err = exc
            if used_amounts is None:
                used_amounts = set()
            used_amounts.add(Decimal(amount_to_pay).quantize(_FIAT))
    else:
        raise ClientError("PAYMENT_CAPACITY", "Too many open payments — try again shortly", 503) from last_err
    publish_user_event(
        user.id,
        SUBSCRIPTION_STATUS_CHANGED,
        data={"subscription_order_id": str(order.id), "status": order.status},
    )
    return order


def activate_subscription_from_order(order: SubscriptionOrder) -> UserSubscription:
    """Activate a single subscription from now (no stacking / renewal while active)."""
    now = timezone.now()
    # Race-safe: cancel any leftover active rows before creating the new one.
    UserSubscription.objects.filter(
        user=order.user,
        status=UserSubscription.STATUS_ACTIVE,
        ends_at__gt=now,
    ).update(status=UserSubscription.STATUS_CANCELLED, updated_at=now)

    ends = now + timedelta(days=int(order.duration_days or 30))
    return UserSubscription.objects.create(
        user=order.user,
        plan=order.plan,
        subscription_order=order,
        status=UserSubscription.STATUS_ACTIVE,
        starts_at=now,
        ends_at=ends,
    )


def _mark_subscription_paid(
    *,
    order: SubscriptionOrder,
    payment: Payment,
    provider_ref: str,
    metadata: dict | None = None,
) -> UserSubscription:
    from .models import TreasuryLedgerEntry
    from .services import apply_treasury_entry

    if order.status != SubscriptionOrder.STATUS_PENDING_PAYMENT:
        if payment.status == Payment.STATUS_SUCCEEDED:
            # Idempotent re-entry after already paid.
            existing = (
                UserSubscription.objects.filter(user_id=order.user_id, plan_id=order.plan_id)
                .order_by("-ends_at")
                .first()
            )
            if existing:
                return existing
        raise ClientError("ORDER_NOT_PAYABLE", "Subscription order is no longer awaiting payment", 400)
    if payment.status not in {Payment.STATUS_PENDING, Payment.STATUS_SUCCEEDED}:
        raise ClientError("PAYMENT_NOT_PAYABLE", "Payment cannot be confirmed", 400)

    now = timezone.now()
    if payment.status == Payment.STATUS_PENDING:
        payment.status = Payment.STATUS_SUCCEEDED
        payment.provider_ref = provider_ref[:128]
        payment.succeeded_at = now
        payment.archived_payment_id = payment.payment_id
        payment.payment_id = None
        payment.metadata = {**(payment.metadata or {}), **(metadata or {})}
        payment.save(
            update_fields=[
                "status",
                "provider_ref",
                "succeeded_at",
                "archived_payment_id",
                "payment_id",
                "metadata",
                "updated_at",
            ]
        )
    order.status = SubscriptionOrder.STATUS_PAID
    order.paid_at = now
    order.save(update_fields=["status", "paid_at", "updated_at"])

    from .checkout import cancel_pending_payments_for_target

    cancel_pending_payments_for_target(
        subscription_order=order, exclude_id=payment.id, skip_in_flight_guard=True
    )

    apply_treasury_entry(
        entry_type=TreasuryLedgerEntry.CREDIT,
        amount=payment.amount_to_pay,
        reason="subscription_card_payment",
        idempotency_key=f"fiat_sub_payment:{payment.id}",
        asset_symbol=payment.fiat_currency.upper(),
        order=None,
        metadata={
            "subscription_order_id": str(order.id),
            "payment_id": str(payment.id),
            "user_id": order.user_id,
        },
    )
    sub = activate_subscription_from_order(order)
    publish_user_event(
        order.user_id,
        SUBSCRIPTION_STATUS_CHANGED,
        data={
            "subscription_order_id": str(order.id),
            "status": order.status,
            "ends_at": sub.ends_at.isoformat(),
            "plan_code": order.plan.code,
        },
    )
    return sub


@transaction.atomic
def cancel_subscription_order(*, user: User, order_id: str) -> SubscriptionOrder:
    order = (
        SubscriptionOrder.objects.select_for_update(of=("self",))
        .select_related("plan")
        .filter(id=order_id, user=user)
        .first()
    )
    if not order:
        raise ClientError("ORDER_NOT_FOUND", "Order not found", 404)
    if order.status != SubscriptionOrder.STATUS_PENDING_PAYMENT:
        raise ClientError("ORDER_NOT_CANCELABLE", "Only pending payments can be cancelled", 400)
    payment = order.payments.select_for_update(of=("self",)).order_by("-created_at").first()
    if payment and payment.status == Payment.STATUS_PENDING:
        payment.status = Payment.STATUS_CANCELLED
        payment.archived_payment_id = payment.payment_id
        payment.payment_id = None
        payment.save(update_fields=["status", "archived_payment_id", "payment_id", "updated_at"])
    order.status = SubscriptionOrder.STATUS_CANCELLED
    order.save(update_fields=["status", "updated_at"])
    return order


@transaction.atomic
def mock_pay_subscription_order(*, user: User, order_id: str, idempotency_key: str = "") -> SubscriptionOrder:
    if not getattr(settings, "DEBUG", False):
        raise ClientError("FORBIDDEN", "Mock pay is disabled", 403)
    order = (
        SubscriptionOrder.objects.select_for_update(of=("self",))
        .select_related("plan")
        .filter(id=order_id, user=user)
        .first()
    )
    if not order:
        raise ClientError("ORDER_NOT_FOUND", "Order not found", 404)
    if order.status == SubscriptionOrder.STATUS_PAID:
        return order
    if order.status != SubscriptionOrder.STATUS_PENDING_PAYMENT:
        raise ClientError("ORDER_NOT_PAYABLE", "Order cannot be paid", 400)
    payment = order.payments.select_for_update(of=("self",)).order_by("-created_at").first()
    if not payment:
        raise ClientError("PAYMENT_NOT_FOUND", "Payment not found", 404)
    _mark_subscription_paid(
        order=order,
        payment=payment,
        provider_ref=f"mock_sub_{(idempotency_key or secrets.token_hex(8))[:32]}",
        metadata={"mock": True},
    )
    return order


def expire_subscriptions() -> dict[str, int]:
    now = timezone.now()
    updated = UserSubscription.objects.filter(
        status=UserSubscription.STATUS_ACTIVE,
        ends_at__lte=now,
    ).update(status=UserSubscription.STATUS_EXPIRED)
    return {"expired": updated}


# Align with HUMO BACKFILL_FALLBACK — abandoned pending pays beyond this window
# will not be rescanned after a cold monitor start.
PENDING_SUBSCRIPTION_ORDER_TTL_HOURS = 6


@transaction.atomic
def expire_pending_subscription_orders(*, ttl_hours: int = PENDING_SUBSCRIPTION_ORDER_TTL_HOURS) -> dict[str, int]:
    """Cancel stale pending subscription payments so amount_to_pay slots free up."""
    cutoff = timezone.now() - timedelta(hours=max(int(ttl_hours), 1))
    pending = list(
        SubscriptionOrder.objects.select_for_update(of=("self",)).filter(
            status=SubscriptionOrder.STATUS_PENDING_PAYMENT,
            created_at__lte=cutoff,
        )
    )
    expired = 0
    for row in pending:
        pay = row.payments.select_for_update(of=("self",)).order_by("-created_at").first()
        if pay and pay.status == Payment.STATUS_PENDING:
            pay.status = Payment.STATUS_CANCELLED
            pay.archived_payment_id = pay.payment_id
            pay.payment_id = None
            pay.save(update_fields=["status", "archived_payment_id", "payment_id", "updated_at"])
        row.status = SubscriptionOrder.STATUS_EXPIRED
        row.save(update_fields=["status", "updated_at"])
        expired += 1
        publish_user_event(
            row.user_id,
            SUBSCRIPTION_STATUS_CHANGED,
            data={"subscription_order_id": str(row.id), "status": row.status},
        )
    return {"pending_expired": expired}


def _cancel_pending_subscription_orders(user: User) -> int:
    """Cancel open subscription payments so amount_to_pay slots are freed."""
    from .checkout import cancel_pending_payments_for_target

    pending = list(
        SubscriptionOrder.objects.select_for_update(of=("self",)).filter(
            user=user, status=SubscriptionOrder.STATUS_PENDING_PAYMENT
        )
    )
    cancelled = 0
    for row in pending:
        cancel_pending_payments_for_target(subscription_order=row, skip_in_flight_guard=True)
        row.status = SubscriptionOrder.STATUS_CANCELLED
        row.save(update_fields=["status", "updated_at"])
        cancelled += 1
    return cancelled


@transaction.atomic
def admin_grant_subscription(
    *,
    user: User,
    plan_code: str,
    note: str = "",
    admin_username: str = "",
) -> UserSubscription:
    """Manually activate a plan. Refuses if the user already has an active subscription."""
    if get_active_subscription(user):
        raise ClientError("ALREADY_SUBSCRIBED", "An active subscription already exists", 409)

    plan = (
        SubscriptionPlan.objects.select_for_update()
        .filter(code=(plan_code or "").strip(), is_enabled=True)
        .first()
    )
    if not plan:
        raise ClientError("PLAN_NOT_FOUND", "Subscription plan not found", 404)

    _cancel_pending_subscription_orders(user)

    now = timezone.now()
    ends = now + timedelta(days=int(plan.duration_days or 30))
    sub = UserSubscription.objects.create(
        user=user,
        plan=plan,
        subscription_order=None,
        status=UserSubscription.STATUS_ACTIVE,
        starts_at=now,
        ends_at=ends,
    )
    logger.info(
        "admin_grant_subscription user=%s plan=%s admin=%s note=%s",
        user.id,
        plan.code,
        (admin_username or "")[:64],
        (note or "")[:200],
    )
    publish_user_event(
        user.id,
        SUBSCRIPTION_STATUS_CHANGED,
        data={
            "status": "active",
            "plan_code": plan.code,
            "ends_at": sub.ends_at.isoformat(),
            "source": "admin_grant",
        },
    )
    return sub


@transaction.atomic
def admin_revoke_subscription(
    *,
    user: User,
    note: str = "",
    admin_username: str = "",
) -> UserSubscription:
    """Cancel the user's active subscription (and any pending pay orders)."""
    active = get_active_subscription(user)
    if not active:
        raise ClientError("NO_ACTIVE_SUBSCRIPTION", "No active subscription to revoke", 400)

    now = timezone.now()
    active.status = UserSubscription.STATUS_CANCELLED
    active.save(update_fields=["status", "updated_at"])
    _cancel_pending_subscription_orders(user)

    logger.info(
        "admin_revoke_subscription user=%s plan=%s admin=%s note=%s",
        user.id,
        active.plan.code if active.plan_id else "",
        (admin_username or "")[:64],
        (note or "")[:200],
    )
    publish_user_event(
        user.id,
        SUBSCRIPTION_STATUS_CHANGED,
        data={
            "status": "cancelled",
            "plan_code": active.plan.code if active.plan_id else "",
            "source": "admin_revoke",
        },
    )
    return active


def seed_subscription_plans() -> int:
    """Create default subscription plans if missing. Never overwrite admin edits."""
    defaults = [
        (
            "basic",
            "Basic",
            "5% off every purchase",
            Decimal("5"),
            Decimal("20000"),
            0,
        ),
        (
            "plus",
            "Plus",
            "10% off every purchase",
            Decimal("10"),
            Decimal("35000"),
            1,
        ),
        (
            "pro",
            "Pro",
            "15% off every purchase",
            Decimal("15"),
            Decimal("45000"),
            2,
        ),
    ]
    created = 0
    for code, title, description, pct, price, sort in defaults:
        if SubscriptionPlan.objects.filter(code=code).exists():
            continue
        SubscriptionPlan.objects.create(
            code=code,
            title=title,
            description=description,
            discount_percent=pct,
            price_uzs=price,
            duration_days=30,
            is_enabled=True,
            sort_order=sort,
        )
        created += 1
    return created
