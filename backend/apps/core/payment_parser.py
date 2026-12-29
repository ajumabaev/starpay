"""Parse HUMO Telegram bot payment push notifications (ported from premium-service)."""

from __future__ import annotations

import logging
import re
from decimal import Decimal, InvalidOperation

logger = logging.getLogger(__name__)

# @HUMOcardbot — username is required for cold Telethon sessions (numeric id alone may fail).
PAYMENT_BOT_ID = 856254490
PAYMENT_BOT_USERNAME = "HUMOcardbot"
UZCARD_BOT_USERNAME = "CardXabarBot"
SOURCE_HUMO = "humo_bot"
SOURCE_UZCARD = "uzcard_bot"


def parse_uzs_amount(text: str) -> Decimal | None:
    """Parse European UZS amounts like '12.026,00' or '46 228,34'."""
    cleaned = re.sub(r"[^\d.,\s]", "", (text or "").strip())
    cleaned = cleaned.replace(" ", "").replace(".", "").replace(",", ".")
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def extract_card_last4(line: str) -> str | None:
    match = re.search(r"\*(\d{4})", line)
    return match.group(1) if match else None


def parse_uzcard_uzs_amount(text: str) -> Decimal | None:
    """Parse Uzcard amounts like '119 692.00' (space thousands, dot decimals)."""
    cleaned = re.sub(r"[^\d.\s]", "", (text or "").strip())
    cleaned = cleaned.replace(" ", "")
    if cleaned.count(".") > 1:
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def parse_payment_message(text: str) -> dict | None:
    """
    Parse a Telegram payment notification.
    Returns {amount: Decimal, card_last4: str} or None.
    """
    amount = None
    card_last4 = None
    for line in (text or "").strip().splitlines():
        line = line.strip()
        if line.startswith("➕"):
            parts = line.replace("➕", "").replace("UZS", "").strip()
            amount = parse_uzs_amount(parts)
        elif line.startswith("💳"):
            card_last4 = extract_card_last4(line)
    if amount is None or card_last4 is None:
        return None
    return {"amount": amount, "card_last4": card_last4}


def parse_uzcard_payment_message(text: str) -> dict | None:
    """Parse @CardXabarBot credit notifications. Does not change the HUMO parser."""
    amount = None
    card_last4 = None
    for line in (text or "").strip().splitlines():
        line = line.strip()
        if line.startswith("➕"):
            parts = line.replace("➕", "").replace("UZS", "").strip()
            amount = parse_uzcard_uzs_amount(parts)
        elif line.startswith("💳"):
            card_last4 = extract_card_last4(line)
    if amount is None or card_last4 is None:
        return None
    return {"amount": amount, "card_last4": card_last4}


def payment_monitor_brand() -> str:
    from django.db import OperationalError, ProgrammingError

    from .models import PaymentCard

    try:
        row = PaymentCard.objects.order_by("id").only("brand").first()
    except (ProgrammingError, OperationalError):
        return PaymentCard.BRAND_HUMO
    brand = (getattr(row, "brand", "") or PaymentCard.BRAND_HUMO).strip().lower()
    if brand == PaymentCard.BRAND_UZCARD:
        return PaymentCard.BRAND_UZCARD
    return PaymentCard.BRAND_HUMO


def parse_monitor_payment_message(text: str, *, brand: str | None = None) -> dict | None:
    chosen = (brand or payment_monitor_brand()).strip().lower()
    if chosen == "uzcard":
        return parse_uzcard_payment_message(text)
    return parse_payment_message(text)


def monitor_event_source(*, brand: str | None = None) -> str:
    chosen = (brand or payment_monitor_brand()).strip().lower()
    return SOURCE_UZCARD if chosen == "uzcard" else SOURCE_HUMO


def match_payment_to_order(
    amount: Decimal,
    card_last4: str,
    *,
    raw_text: str = "",
    telegram_message_id: int | None = None,
    source: str = SOURCE_HUMO,
) -> bool:
    """Find PENDING card payment and mark target paid. Enqueues fulfill for buy orders."""
    from .services import confirm_card_payment_match

    # No global rate-limit drop — missing a real HUMO credit loses money for the user.
    # Dedup is via PaymentEvent (source, telegram_message_id).
    payment = confirm_card_payment_match(
        amount=amount,
        card_last4=card_last4,
        raw_text=raw_text,
        telegram_message_id=telegram_message_id,
        source=source,
    )
    if not payment:
        return False

    if payment.order_id:
        from .risk.gates import after_buy_order_paid, extract_payment_fingerprint

        order = payment.order
        if order is None:
            from .models import BuyOrder

            order = BuyOrder.objects.filter(id=payment.order_id).select_related("user", "asset").first()
        if order is not None:
            after_buy_order_paid(
                order,
                payment=payment,
                fingerprint=extract_payment_fingerprint(payment),
            )
    # Subscription + balance top-up are finalized inside confirm_card_payment_match.
    return True
