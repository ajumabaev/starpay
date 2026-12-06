"""Giveaway ticket accrual from completed BuyOrders (UZS spend → tickets)."""

from __future__ import annotations

import logging
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
from typing import Any

from django.db import IntegrityError, transaction

from .domain_events import GIVEAWAY_TICKETS_CREDITED
from .event_bus import publish_user_event
from .models import (
    AppConfigSingleton,
    BuyOrder,
    GiveawayTicketBalance,
    GiveawayTicketLedgerEntry,
    User,
)

logger = logging.getLogger(__name__)

FIAT_QUANT = Decimal("0.01")
ZERO = Decimal("0.00")


def _app_config() -> AppConfigSingleton:
    from .services import get_or_create_app_config

    return get_or_create_app_config()


def giveaway_tickets_enabled() -> bool:
    cfg = _app_config()
    return bool(getattr(cfg, "giveaway_tickets_enabled", False))


def giveaway_ticket_threshold_uzs() -> Decimal:
    cfg = _app_config()
    raw = getattr(cfg, "giveaway_ticket_spend_uzs", None)
    try:
        value = Decimal(str(raw if raw is not None else "5000"))
    except Exception:  # noqa: BLE001
        value = Decimal("5000.00")
    if value <= 0:
        return ZERO
    return value.quantize(FIAT_QUANT, rounding=ROUND_HALF_UP)


def _quantize_uzs(value: Decimal | str | int | float | None) -> Decimal:
    try:
        amount = Decimal(str(value if value is not None else "0"))
    except Exception:  # noqa: BLE001
        return ZERO
    if not amount.is_finite():
        return ZERO
    return max(ZERO, amount.quantize(FIAT_QUANT, rounding=ROUND_HALF_UP))


def get_or_create_ticket_balance(user: User) -> GiveawayTicketBalance:
    balance, _ = GiveawayTicketBalance.objects.get_or_create(user=user)
    return balance


def tickets_snapshot(user: User | None = None) -> dict[str, Any]:
    enabled = giveaway_tickets_enabled()
    threshold = giveaway_ticket_threshold_uzs()
    available = 0
    lifetime = 0
    remainder = ZERO
    if user is not None and getattr(user, "id", None):
        bal = (
            GiveawayTicketBalance.objects.filter(user_id=user.id)
            .only("available", "lifetime_earned", "spend_remainder_uzs")
            .first()
        )
        if bal:
            available = int(bal.available or 0)
            lifetime = int(bal.lifetime_earned or 0)
            remainder = _quantize_uzs(bal.spend_remainder_uzs)
    return {
        "available": available,
        "lifetime_earned": lifetime,
        "spend_remainder_uzs": str(remainder),
        "threshold_uzs": str(threshold if threshold > 0 else ZERO),
        "enabled": enabled,
    }


def credit_tickets_for_order(order: BuyOrder) -> dict[str, Any]:
    """Credit giveaway tickets for a completed BuyOrder. Idempotent per order.

    Returns ``{tickets, available, credited}``. Never raises into the complete path
    when wrapped by the caller; IntegrityError on race → treat as already credited.
    """
    empty = {"tickets": 0, "available": 0, "credited": False}
    if order is None or getattr(order, "dry_run", False):
        return empty
    if not giveaway_tickets_enabled():
        return empty
    if (order.status or "") != BuyOrder.STATUS_COMPLETED:
        return empty

    currency = (getattr(order, "fiat_currency", None) or "").strip().upper()
    if currency and currency != "UZS":
        return empty

    spend = _quantize_uzs(getattr(order, "amount_fiat", None))
    if spend <= 0:
        return empty

    threshold = giveaway_ticket_threshold_uzs()
    if threshold <= 0:
        return empty

    user = order.user
    if user is None:
        return empty

    idempotency_key = f"order:{order.id}"
    if GiveawayTicketLedgerEntry.objects.filter(idempotency_key=idempotency_key).exists():
        bal = get_or_create_ticket_balance(user)
        return {"tickets": 0, "available": int(bal.available or 0), "credited": False}

    with transaction.atomic():
        bal = (
            GiveawayTicketBalance.objects.select_for_update()
            .filter(user_id=user.id)
            .first()
        )
        if bal is None:
            bal = GiveawayTicketBalance.objects.create(user=user)

        if GiveawayTicketLedgerEntry.objects.filter(idempotency_key=idempotency_key).exists():
            return {"tickets": 0, "available": int(bal.available or 0), "credited": False}

        remainder_before = _quantize_uzs(bal.spend_remainder_uzs)
        pool = remainder_before + spend
        tickets = int((pool / threshold).to_integral_value(rounding=ROUND_DOWN))
        remainder_after = _quantize_uzs(pool - (threshold * tickets))

        try:
            GiveawayTicketLedgerEntry.objects.create(
                user=user,
                order=order,
                tickets=tickets,
                spend_uzs=spend,
                remainder_before_uzs=remainder_before,
                remainder_after_uzs=remainder_after,
                threshold_uzs=threshold,
                idempotency_key=idempotency_key,
            )
        except IntegrityError:
            bal.refresh_from_db(fields=["available"])
            return {"tickets": 0, "available": int(bal.available or 0), "credited": False}

        bal.spend_remainder_uzs = remainder_after
        if tickets > 0:
            bal.available = int(bal.available or 0) + tickets
            bal.lifetime_earned = int(bal.lifetime_earned or 0) + tickets
        bal.save(
            update_fields=[
                "available",
                "lifetime_earned",
                "spend_remainder_uzs",
                "updated_at",
            ]
        )
        available = int(bal.available or 0)

    if tickets > 0:
        def _publish() -> None:
            publish_user_event(
                int(user.id),
                GIVEAWAY_TICKETS_CREDITED,
                data={
                    "order_id": str(order.id),
                    "tickets": tickets,
                    "available": available,
                    "threshold_uzs": str(threshold),
                },
            )

        transaction.on_commit(_publish)
        logger.info(
            "giveaway_tickets_credited user=%s order=%s tickets=%s available=%s",
            user.id,
            order.id,
            tickets,
            available,
        )

    return {"tickets": tickets, "available": available, "credited": True}
