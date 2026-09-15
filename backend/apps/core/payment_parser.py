"""Parse HUMO Telegram bot payment push notifications (ported from premium-service)."""

from __future__ import annotations

import logging
import re
from decimal import Decimal, InvalidOperation

logger = logging.getLogger(__name__)

# @HUMOcardbot — username is required for cold Telethon sessions (numeric id alone may fail).
PAYMENT_BOT_ID = 856254490
PAYMENT_BOT_USERNAME = "HUMOcardbot"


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


def match_payment_to_order(
    amount: Decimal,
    card_last4: str,
    *,
    raw_text: str = "",
    telegram_message_id: int | None = None,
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
