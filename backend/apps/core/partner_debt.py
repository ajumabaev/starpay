"""Commission a partner owes StarPay, and its settlement by card transfer.

Settlement reuses the card intake: an exact amount, unique per receiving card,
confirmed by the bank-notification monitor.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from .exceptions import ClientError
from .models import AppConfigSingleton, BuyOrder, Partner, Payment, TreasuryLedgerEntry

INVOICE_TTL = timedelta(hours=24)
CENT = Decimal("0.01")


def accrued(partner: Partner) -> Decimal:
    """Commission on the partner's completed UZS sales, at the rate fixed on each order."""
    rows = partner.orders.filter(status=BuyOrder.STATUS_COMPLETED, fiat_currency="UZS").values_list(
        "amount_fiat", "metadata"
    )
    total = Decimal("0")
    for amount, meta in rows.iterator():
        meta = meta if isinstance(meta, dict) else {}
        if meta.get("admin_manual_complete"):  # StarPay delivered it, not the partner
            continue
        try:
            rate = Decimal(str(meta.get("partner_commission_percent") or "0"))
        except InvalidOperation:
            continue
        total += (amount * rate / 100).quantize(CENT, rounding=ROUND_HALF_UP)
    return total


def paid(partner: Partner) -> Decimal:
    rows = partner.settlements.filter(status=Payment.STATUS_SUCCEEDED)
    return rows.aggregate(total=Sum("amount_to_pay"))["total"] or Decimal("0")


def due(partner: Partner) -> Decimal:
    return max(accrued(partner) - paid(partner), Decimal("0"))


def _open_invoice(partner: Partner) -> Payment | None:
    return (
        partner.settlements.select_related("card")
        .filter(status=Payment.STATUS_PENDING, expires_at__gt=timezone.now())
        .order_by("-created_at")
        .first()
    )


def serialize_invoice(payment: Payment | None) -> dict | None:
    if payment is None or payment.card is None:
        return None
    return {
        "amount_to_pay": str(payment.amount_to_pay),
        "currency": payment.fiat_currency,
        "card_number": payment.card.number,
        "holder_name": payment.card.holder_name,
        "expires_at": payment.expires_at.isoformat() if payment.expires_at else None,
    }


def summary(partner: Partner) -> dict:
    total, settled = accrued(partner), paid(partner)
    return {
        "accrued": str(total.quantize(CENT)),
        "paid": str(settled.quantize(CENT)),
        "due": str(max(total - settled, Decimal("0")).quantize(CENT)),
        "currency": "UZS",
        "pending": serialize_invoice(_open_invoice(partner)),
    }


@transaction.atomic
def create_invoice(partner: Partner) -> Payment:
    """One open invoice per partner: an amount already shown must stay matchable."""
    from .services import PAYMENT_SUFFIX_MAX, _assign_unique_amount_to_pay, _pick_active_card

    AppConfigSingleton.objects.select_for_update().get_or_create(singleton_key="default")
    existing = _open_invoice(partner)
    if existing is not None:
        return existing
    partner.settlements.filter(status=Payment.STATUS_PENDING).update(status=Payment.STATUS_EXPIRED)
    base = int(due(partner).to_integral_value(rounding=ROUND_CEILING))
    if base <= 0:
        raise ClientError("NO_DEBT", "Nothing to pay", 400)
    card = _pick_active_card()
    used: set[Decimal] = set(
        Payment.objects.filter(
            card=card, status=Payment.STATUS_PENDING, provider=Payment.PROVIDER_CARD_TG, fiat_currency="UZS"
        ).values_list("amount_to_pay", flat=True)
    )
    for _attempt in range(PAYMENT_SUFFIX_MAX + 1):
        amount, suffix = _assign_unique_amount_to_pay(base_uzs=base, card=card, used_amounts=used)
        try:
            with transaction.atomic():
                return Payment.objects.create(
                    partner=partner,
                    card=card,
                    provider=Payment.PROVIDER_CARD_TG,
                    status=Payment.STATUS_PENDING,
                    fiat_currency="UZS",
                    amount_fiat=Decimal(base),
                    amount_to_pay=amount,
                    payment_id=suffix,
                    expires_at=timezone.now() + INVOICE_TTL,
                    idempotency_key=f"settle:{partner.pk}:{uuid.uuid4().hex}",
                )
        except IntegrityError:
            used.add(amount)
    raise ClientError("PAYMENT_CAPACITY", "Too many open payments - try again shortly", 503)


def mark_settled(*, payment: Payment, provider_ref: str) -> None:
    """Called by the card matcher, which holds the row lock."""
    from .services import apply_treasury_entry

    payment.status = Payment.STATUS_SUCCEEDED
    payment.provider_ref = provider_ref[:128]
    payment.succeeded_at = timezone.now()
    payment.archived_payment_id = payment.payment_id
    payment.payment_id = None
    payment.save(
        update_fields=["status", "provider_ref", "succeeded_at", "archived_payment_id", "payment_id", "updated_at"]
    )
    apply_treasury_entry(
        entry_type=TreasuryLedgerEntry.CREDIT,
        amount=payment.amount_to_pay,
        reason="partner_commission",
        idempotency_key=f"partner_settlement:{payment.id}",
        asset_symbol="UZS",
        metadata={"partner_id": payment.partner_id, "payment_id": str(payment.id)},
    )
