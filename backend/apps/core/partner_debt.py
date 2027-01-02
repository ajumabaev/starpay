"""Commission a partner owes StarPay, and its settlement by card transfer.

Settlement reuses the card intake: an exact amount, unique per receiving card,
confirmed by the bank-notification monitor.
"""

from __future__ import annotations

import logging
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
logger = logging.getLogger(__name__)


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


@transaction.atomic
def release_expired_invoices() -> int:
    """Free unique amounts held by partner invoices past their deadline.

    The pay screen already hides them. Leaving the row pending blocked that exact
    sum for orders, balance top-ups and the next invoice on the same card.
    """
    now = timezone.now()
    ids = list(
        Payment.objects.filter(
            partner_id__isnull=False,
            status=Payment.STATUS_PENDING,
            expires_at__isnull=False,
            expires_at__lte=now,
        ).values_list("id", flat=True)[:200]
    )
    released = 0
    for payment_id in ids:
        row = (
            Payment.objects.select_for_update(of=("self",))
            .filter(id=payment_id, status=Payment.STATUS_PENDING)
            .first()
        )
        if row is None or row.expires_at is None or row.expires_at > now:
            continue
        row.status = Payment.STATUS_EXPIRED
        row.archived_payment_id = row.payment_id
        row.payment_id = None
        row.save(update_fields=["status", "archived_payment_id", "payment_id", "updated_at"])
        released += 1
    return released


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
    from .services import FIAT_DECIMALS, PAYMENT_SUFFIX_MAX, _assign_unique_amount_to_pay, _pick_active_card

    AppConfigSingleton.objects.select_for_update().get_or_create(singleton_key="default")
    release_expired_invoices()
    existing = _open_invoice(partner)
    if existing is not None:
        return existing
    partner.settlements.filter(status=Payment.STATUS_PENDING).update(status=Payment.STATUS_EXPIRED)
    base = int(due(partner).to_integral_value(rounding=ROUND_CEILING))
    if base <= 0:
        raise ClientError("NO_DEBT", "Nothing to pay", 400)
    card = _pick_active_card()
    used = {
        Decimal(amount).quantize(FIAT_DECIMALS)
        for amount in Payment.objects.filter(
            card=card, status=Payment.STATUS_PENDING, provider=Payment.PROVIDER_CARD_TG, fiat_currency="UZS"
        ).values_list("amount_to_pay", flat=True)
    }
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
    if payment.partner_id:
        sync_debt_freeze(payment.partner)


def sync_debt_freeze(partner: Partner) -> None:
    """Freeze at the debt limit, and lift only a debt freeze after the partner pays.

    An admin freeze is left untouched.
    """
    from .partner_lifecycle import set_frozen

    partner.refresh_from_db(fields=["is_frozen", "freeze_reason", "debt_limit_uzs", "is_blocked", "deleted_at"])
    if partner.deleted_at or partner.is_blocked or partner.freeze_reason == Partner.FREEZE_ADMIN:
        return
    limit = partner.debt_limit_uzs
    if limit is None:
        if partner.is_frozen and partner.freeze_reason == Partner.FREEZE_DEBT:
            _set_debt_freeze(partner, False, set_frozen)
        return
    over = due(partner) >= Decimal(limit)
    if over and not partner.is_frozen:
        _set_debt_freeze(partner, True, set_frozen)
    elif not over and partner.is_frozen and partner.freeze_reason == Partner.FREEZE_DEBT:
        _set_debt_freeze(partner, False, set_frozen)


def _set_debt_freeze(partner: Partner, frozen: bool, set_frozen) -> None:
    try:
        with transaction.atomic():
            set_frozen(partner, frozen)
            partner.freeze_reason = Partner.FREEZE_DEBT if frozen else ""
            partner.save(update_fields=["freeze_reason", "updated_at"])
    except ClientError:
        logger.exception("debt_freeze_sync_failed partner=%s frozen=%s", partner.pk, frozen)
