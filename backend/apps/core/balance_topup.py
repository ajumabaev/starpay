"""Stars balance top-up: pay UZS (card_tg) → credit RewardBalance STARS.

Pricing reuses AppConfig Stars margin / fixed rates (no volume or subscription
discount). Payment is a CryptoOperation + Payment row — not a BuyOrder.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP
from typing import Any

from django.db import IntegrityError, transaction
from django.utils import timezone

from .domain_events import CRYPTO_OPERATION_STATUS_CHANGED, REWARD_BALANCE_CHANGED
from .event_bus import publish_user_event
from .exceptions import ClientError
from .models import (
    AppConfigSingleton,
    CryptoOperation,
    Payment,
    RewardLedgerEntry,
    TreasuryLedgerEntry,
    User,
)
from .rewards import REWARD_ASSET, REWARD_DECIMALS, apply_reward_ledger_entry, next_crypto_operation_number
from .services import (
    FIAT_DECIMALS,
    PAYMENT_SUFFIX_MAX,
    PRODUCT_STARS,
    _assign_unique_amount_to_pay,
    _pick_active_card,
    apply_treasury_entry,
    assert_fiat_enabled,
    charge_usdt_for_product,
    charge_uzs_for_product,
    get_enabled_asset,
    get_or_create_app_config,
    order_pending_ttl_minutes,
    serialize_payment,
    stars_bounds,
    usdt_to_fiat,
    validate_stars_quantity,
)

logger = logging.getLogger(__name__)


def _publish_op_status(op: CryptoOperation) -> None:
    from .risk.freeze import client_op_status

    publish_user_event(
        op.user_id,
        CRYPTO_OPERATION_STATUS_CHANGED,
        data={
            "operation_id": str(op.id),
            "op_type": op.op_type,
            "status": client_op_status(op),
            "amount": str(op.amount),
        },
    )


def quote_balance_topup(*, quantity: int) -> dict[str, Any]:
    """Retail UZS for ``quantity`` Stars using Stars admin pricing (margin or fixed)."""
    from . import fragment_client

    config = get_or_create_app_config()
    fiat = assert_fiat_enabled("UZS", config)
    asset = get_enabled_asset(REWARD_ASSET)
    qty = validate_stars_quantity(int(quantity), asset)

    fixed_uzs = charge_uzs_for_product(config, PRODUCT_STARS, quantity=qty)
    # Fixed UZS retail: never call live Fragment for top-up quote (ban/502 risk).
    if fixed_uzs is not None:
        peeked = fragment_client.peek_stars_usd_price(qty)
        usdt_cost = peeked if peeked is not None and peeked > 0 else Decimal("0")
        usdt_charged = charge_usdt_for_product(
            config,
            PRODUCT_STARS,
            usdt_cost=usdt_cost,
            quantity=qty,
        )
        amount_fiat = fixed_uzs
    else:
        usdt_cost = fragment_client.get_stars_usd_price(qty)
        usdt_charged = charge_usdt_for_product(
            config,
            PRODUCT_STARS,
            usdt_cost=usdt_cost,
            quantity=qty,
        )
        amount_fiat = usdt_to_fiat(usdt_charged, fiat, config)

    amount_fiat = Decimal(amount_fiat).quantize(FIAT_DECIMALS, rounding=ROUND_HALF_UP)
    if amount_fiat <= 0:
        raise ClientError("QUOTE_UNAVAILABLE", "Unable to price Stars right now", 503)

    lo, hi = stars_bounds(asset)
    return {
        "quantity": qty,
        "asset_symbol": REWARD_ASSET,
        "fiat_currency": fiat,
        "amount_fiat": str(amount_fiat),
        "amount_usdt_charged": str(usdt_charged.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)),
        "min_quantity": lo,
        "max_quantity": hi,
    }


def _cancel_pending_topup_locked(op: CryptoOperation) -> None:
    if op.op_type != CryptoOperation.OP_BALANCE_TOPUP:
        return
    if op.status != CryptoOperation.STATUS_PENDING:
        return
    from .checkout import cancel_pending_payments_for_target

    cancel_pending_payments_for_target(crypto_operation=op, skip_in_flight_guard=True)
    live_inpay = (
        Payment.objects.filter(
            crypto_operation=op,
            provider__in=[Payment.PROVIDER_INPAY_CLICK, Payment.PROVIDER_INPAY_PAYME],
            status=Payment.STATUS_CANCELLED,
        )
        .exclude(checkout_url="")
        .exists()
    )
    op.status = CryptoOperation.STATUS_CANCELLED
    op.save(update_fields=["status", "updated_at"])
    _publish_op_status(op)
    if live_inpay:
        op_id = str(op.id)
        op_number = op.number

        def _alert() -> None:
            try:
                from .ops_alerts import enqueue_ops_loss_alert

                enqueue_ops_loss_alert(
                    kind=f"topup_cancel_live_inpay:{op_id}",
                    text=(
                        "⚠️ Balance top-up cancelled while Click/Payme URL may still be payable\n"
                        f"Top-up: {op_id} (№{op_number})\n"
                        "Late provider pay will NOT auto-credit. Reconcile manually (no auto-refund)."
                    ),
                    ttl_sec=30 * 60,
                )
            except Exception:  # noqa: BLE001
                logger.exception("topup_cancel_live_inpay_alert_failed op=%s", op_id)

        transaction.on_commit(_alert)


def admin_cancel_balance_topup(*, operation_id: str) -> dict:
    """Admin: cancel pending/frozen balance top-up (no STARS refund — top-ups never held a withdraw)."""
    with transaction.atomic():
        op = (
            CryptoOperation.objects.select_for_update(of=("self",))
            .filter(id=operation_id, op_type=CryptoOperation.OP_BALANCE_TOPUP)
            .first()
        )
        if not op:
            raise ClientError("CRYPTO_OP_NOT_FOUND", "Top-up not found", 404)
        if op.status == CryptoOperation.STATUS_CANCELLED:
            return {"ok": True, "status": op.status, "already_done": True}
        if op.status not in {
            CryptoOperation.STATUS_PENDING,
            CryptoOperation.STATUS_FROZEN,
        }:
            raise ClientError(
                "CRYPTO_OP_NOT_CANCELLABLE",
                "Only pending or frozen balance top-ups can be cancelled",
                400,
            )
        if op.status == CryptoOperation.STATUS_FROZEN:
            op.status = CryptoOperation.STATUS_CANCELLED
            op.failure_code = "ADMIN_CANCELLED"
            op.failure_reason = "Frozen top-up cancelled by admin (no Stars credited)"
            op.save(
                update_fields=["status", "failure_code", "failure_reason", "updated_at"]
            )
            _publish_op_status(op)
            return {"ok": True, "status": op.status, "refunded": False}
        _cancel_pending_topup_locked(op)
        return {"ok": True, "status": op.status, "refunded": False}


def cancel_user_pending_topups(*, user: User) -> int:
    pending = list(
        CryptoOperation.objects.select_for_update(of=("self",))
        .filter(
            user=user,
            op_type=CryptoOperation.OP_BALANCE_TOPUP,
            status=CryptoOperation.STATUS_PENDING,
        )
        .order_by("created_at")
    )
    for op in pending:
        _cancel_pending_topup_locked(op)
    return len(pending)


def _payment_awaiting(payment: Payment | None) -> bool:
    if not payment or payment.status != Payment.STATUS_PENDING:
        return False
    if payment.expires_at and payment.expires_at <= timezone.now():
        return False
    return True


def _topup_awaiting_payment(op: CryptoOperation, payment: Payment | None) -> bool:
    return op.status == CryptoOperation.STATUS_PENDING and _payment_awaiting(payment)


@transaction.atomic
def refresh_pending_topup_for_read(op: CryptoOperation) -> CryptoOperation:
    """Lazy-expire stale pending top-ups on read (same TTL as buy orders)."""
    if op.op_type != CryptoOperation.OP_BALANCE_TOPUP:
        return op
    if op.status != CryptoOperation.STATUS_PENDING:
        return op

    payment = op.payments.select_for_update(of=("self",)).order_by("-created_at").first()
    expired = False
    if payment and payment.expires_at and payment.expires_at <= timezone.now():
        expired = True
    else:
        cfg = get_or_create_app_config()
        ttl = order_pending_ttl_minutes(cfg)
        cutoff = timezone.now() - timedelta(minutes=max(5, min(ttl, 24 * 60)))
        if op.created_at < cutoff:
            expired = True

    if not expired:
        return op

    locked = (
        CryptoOperation.objects.select_for_update(of=("self",))
        .filter(
            id=op.id,
            op_type=CryptoOperation.OP_BALANCE_TOPUP,
            status=CryptoOperation.STATUS_PENDING,
        )
        .first()
    )
    if locked:
        _cancel_pending_topup_locked(locked)
        locked.refresh_from_db()
        return locked
    op.refresh_from_db()
    return op


def get_user_pending_balance_topup(*, user: User) -> CryptoOperation | None:
    op = (
        CryptoOperation.objects.filter(
            user=user,
            op_type=CryptoOperation.OP_BALANCE_TOPUP,
            status=CryptoOperation.STATUS_PENDING,
        )
        .prefetch_related("payments__card")
        .order_by("-created_at")
        .first()
    )
    if not op:
        return None
    op = refresh_pending_topup_for_read(op)
    payment = op.payments.order_by("-created_at").first()
    if not _topup_awaiting_payment(op, payment):
        return None
    return op


@transaction.atomic
def cancel_balance_topup(*, user: User, operation_id: str) -> CryptoOperation:
    op = (
        CryptoOperation.objects.select_for_update(of=("self",))
        .filter(
            id=operation_id,
            user=user,
            op_type=CryptoOperation.OP_BALANCE_TOPUP,
        )
        .first()
    )
    if not op:
        raise ClientError("OPERATION_NOT_FOUND", "Top-up not found", 404)
    if op.status != CryptoOperation.STATUS_PENDING:
        raise ClientError("OPERATION_NOT_CANCELLABLE", "Top-up cannot be cancelled", 409)
    _cancel_pending_topup_locked(op)
    op.refresh_from_db()
    return op


def _create_topup_payment(
    *,
    op: CryptoOperation,
    amount_fiat: Decimal,
    config: AppConfigSingleton,
    idempotency_key: str,
) -> Payment:
    card = _pick_active_card()
    base_uzs = int(Decimal(amount_fiat).to_integral_value(rounding=ROUND_CEILING))
    if base_uzs <= 0:
        raise ClientError("INVALID_AMOUNT", "Amount too small", 400)

    ttl_min = order_pending_ttl_minutes(config)
    expires_at = timezone.now() + timedelta(minutes=ttl_min)

    AppConfigSingleton.objects.select_for_update().get_or_create(singleton_key="default")
    from .partner_debt import release_expired_invoices

    release_expired_invoices()
    pending = list(
        Payment.objects.select_for_update(of=("self",)).filter(
            card=card,
            status=Payment.STATUS_PENDING,
            provider=Payment.PROVIDER_CARD_TG,
            fiat_currency="UZS",
        )
    )
    used_amounts = {Decimal(p.amount_to_pay).quantize(FIAT_DECIMALS) for p in pending}

    last_error: Exception | None = None
    for _attempt in range(PAYMENT_SUFFIX_MAX + 1):
        amount_to_pay, payment_id = _assign_unique_amount_to_pay(
            base_uzs=base_uzs,
            card=card,
            used_amounts=used_amounts,
        )
        try:
            with transaction.atomic():
                return Payment.objects.create(
                    order=None,
                    subscription_order=None,
                    crypto_operation=op,
                    provider=Payment.PROVIDER_CARD_TG,
                    status=Payment.STATUS_PENDING,
                    fiat_currency="UZS",
                    amount_fiat=amount_fiat,
                    amount_to_pay=amount_to_pay,
                    payment_id=payment_id,
                    card=card,
                    expires_at=expires_at,
                    idempotency_key=idempotency_key,
                )
        except IntegrityError as exc:
            last_error = exc
            used_amounts.add(amount_to_pay.quantize(FIAT_DECIMALS))
            continue
    raise ClientError(
        "PAYMENT_CAPACITY",
        "Too many open payments — try again shortly",
        503,
    ) from last_error


@transaction.atomic
def create_balance_topup(
    *,
    user: User,
    quantity: int,
    idempotency_key: str,
    client_fingerprint: dict | None = None,
) -> CryptoOperation:
    key = (idempotency_key or "").strip()
    if not key or len(key) > 128:
        raise ClientError("INVALID_IDEMPOTENCY_KEY", "Idempotency key is required", 400)

    existing = CryptoOperation.objects.filter(idempotency_key=key).first()
    if existing:
        if existing.user_id != user.id:
            raise ClientError("IDEMPOTENCY_CONFLICT", "Idempotency key already used", 409)
        return existing

    quote = quote_balance_topup(quantity=quantity)
    amount_stars = Decimal(quote["quantity"]).quantize(REWARD_DECIMALS)
    amount_fiat = Decimal(quote["amount_fiat"])
    config = get_or_create_app_config()

    from .risk.constants import DECISION_HOLD
    from .risk.fingerprint import (
        KIND_CREATE_TOPUP,
        attach_to_metadata,
        persist_action_snapshot,
    )
    from .risk.gates import enforce_create_topup, mark_risk_hold_inherited

    decision = enforce_create_topup(
        user=user, amount_fiat=amount_fiat, fingerprint=client_fingerprint
    )

    cancel_user_pending_topups(user=user)

    from .numbering import LOCK_CRYPTO_OPERATION, create_with_unique_number, next_number_for
    from .models import CryptoOperation as _CryptoOp

    def _allocate() -> int:
        return next_number_for(_CryptoOp, lock_key=LOCK_CRYPTO_OPERATION)

    def _create(number: int) -> CryptoOperation:
        return CryptoOperation.objects.create(
            number=number,
            user=user,
            op_type=CryptoOperation.OP_BALANCE_TOPUP,
            status=CryptoOperation.STATUS_PENDING,
            provider="",
            asset_symbol=REWARD_ASSET,
            amount=amount_stars,
            destination_address="",
            idempotency_key=key,
            metadata={
                "fiat_currency": "UZS",
                "amount_fiat": str(amount_fiat),
                "amount_usdt_charged": quote["amount_usdt_charged"],
                "quantity": int(quote["quantity"]),
            },
        )

    op = create_with_unique_number(
        lock_key=LOCK_CRYPTO_OPERATION,
        allocate=_allocate,
        create=_create,
        label="balance_topup",
    )
    if client_fingerprint:
        attach_to_metadata(op, client_fingerprint)
        persist_action_snapshot(
            user=user,
            kind=KIND_CREATE_TOPUP,
            snapshot=client_fingerprint,
            subject=op,
        )
    if decision.decision == DECISION_HOLD:
        mark_risk_hold_inherited(op)
    _create_topup_payment(
        op=op,
        amount_fiat=amount_fiat,
        config=config,
        idempotency_key=f"btpay:{key}"[:128],
    )
    _publish_op_status(op)
    return op


def serialize_balance_topup(op: CryptoOperation) -> dict[str, Any]:
    from .risk.freeze import client_op_status
    from .risk.gates import user_risk_review_payload

    op = refresh_pending_topup_for_read(op)
    payment = op.payments.select_related("card").order_by("-created_at").first()
    meta = op.metadata if isinstance(op.metadata, dict) else {}
    awaiting = _topup_awaiting_payment(op, payment)
    out: dict[str, Any] = {
        "id": str(op.id),
        "number": op.number,
        "op_type": op.op_type,
        "status": client_op_status(op),
        "asset_symbol": op.asset_symbol,
        "amount": str(op.amount),
        "quantity": int(meta.get("quantity") or op.amount or 0),
        "fiat_currency": str(meta.get("fiat_currency") or "UZS"),
        "amount_fiat": str(meta.get("amount_fiat") or (payment.amount_fiat if payment else "0")),
        "created_at": op.created_at.isoformat(),
        "completed_at": op.completed_at.isoformat() if op.completed_at else None,
        "can_pay": awaiting,
        "can_cancel": awaiting,
        "payment_expires_at": payment.expires_at.isoformat() if payment and payment.expires_at else None,
        "payment": serialize_payment(payment),
    }
    review = user_risk_review_payload(op.user)
    if review.get("risk_review"):
        out["risk_review"] = True
        out["meta_safe"] = {"risk_review": True}
    return out


@transaction.atomic
def complete_balance_topup_from_payment(
    *,
    op: CryptoOperation,
    payment: Payment,
    provider_ref: str,
    metadata: dict | None = None,
) -> CryptoOperation:
    """Mark card payment succeeded and credit RewardBalance (idempotent)."""
    op = (
        CryptoOperation.objects.select_for_update(of=("self",))
        .filter(id=op.id)
        .first()
    )
    if not op:
        raise ClientError("OPERATION_NOT_FOUND", "Top-up not found", 404)
    if op.op_type != CryptoOperation.OP_BALANCE_TOPUP:
        raise ClientError("INVALID_OPERATION", "Not a balance top-up", 400)

    payment = Payment.objects.select_for_update(of=("self",)).filter(id=payment.id).first()
    if not payment:
        raise ClientError("PAYMENT_NOT_FOUND", "Payment not found", 404)

    if op.status == CryptoOperation.STATUS_COMPLETED:
        # Idempotent only for the payment that already succeeded — never credit twice
        # via a sibling pending invoice.
        if payment.status == Payment.STATUS_SUCCEEDED:
            return op
        raise ClientError(
            "ORDER_NOT_PAYABLE",
            "Balance top-up already completed",
            400,
        )

    if op.status == CryptoOperation.STATUS_FROZEN:
        meta = op.metadata if isinstance(op.metadata, dict) else {}
        if not meta.get("risk_admin_approved"):
            # Payment may still be marked succeeded for reconciliation without credit.
            now = timezone.now()
            if payment.status == Payment.STATUS_PENDING:
                payment.status = Payment.STATUS_SUCCEEDED
                payment.provider_ref = (provider_ref or "")[:128]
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
            return op

    now = timezone.now()
    if payment.status == Payment.STATUS_PENDING:
        payment.status = Payment.STATUS_SUCCEEDED
        payment.provider_ref = (provider_ref or "")[:128]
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

    from .risk.gates import extract_payment_fingerprint, should_credit_balance_topup

    allow_credit, _decision = should_credit_balance_topup(
        op=op,
        payment=payment,
        fingerprint=extract_payment_fingerprint(payment, metadata),
    )
    if not allow_credit:
        # Payment succeeded above; op frozen without Stars credit.
        apply_treasury_entry(
            entry_type=TreasuryLedgerEntry.CREDIT,
            amount=payment.amount_to_pay,
            reason="fiat_card_payment",
            idempotency_key=f"fiat_payment:{payment.id}",
            asset_symbol=payment.fiat_currency.upper(),
            order=None,
            metadata={
                "crypto_operation_id": str(op.id),
                "payment_id": str(payment.id),
                "provider": payment.provider,
                "user_id": op.user_id,
                "op_type": CryptoOperation.OP_BALANCE_TOPUP,
                "held": True,
            },
        )
        from .checkout import cancel_pending_payments_for_target

        cancel_pending_payments_for_target(
            crypto_operation=op, exclude_id=payment.id, skip_in_flight_guard=True
        )
        op.refresh_from_db()
        return op

    apply_treasury_entry(
        entry_type=TreasuryLedgerEntry.CREDIT,
        amount=payment.amount_to_pay,
        reason="fiat_card_payment",
        idempotency_key=f"fiat_payment:{payment.id}",
        asset_symbol=payment.fiat_currency.upper(),
        order=None,
        metadata={
            "crypto_operation_id": str(op.id),
            "payment_id": str(payment.id),
            "provider": payment.provider,
            "user_id": op.user_id,
            "op_type": CryptoOperation.OP_BALANCE_TOPUP,
        },
    )

    apply_reward_ledger_entry(
        user=op.user,
        entry_type=RewardLedgerEntry.CREDIT,
        amount=Decimal(op.amount),
        reason=RewardLedgerEntry.REASON_BALANCE_TOPUP,
        idempotency_key=f"balance_topup:{op.id}",
        crypto_operation=op,
        metadata={
            "payment_id": str(payment.id),
            "amount_fiat": str(payment.amount_fiat),
            "amount_to_pay": str(payment.amount_to_pay),
        },
    )

    op.status = CryptoOperation.STATUS_COMPLETED
    op.completed_at = now
    op.frozen_at = None
    op.freeze_code = ""
    op.freeze_reason = ""
    op.freeze_source = ""
    op.failure_code = ""
    op.failure_reason = ""
    op.save(
        update_fields=[
            "status",
            "completed_at",
            "frozen_at",
            "freeze_code",
            "freeze_reason",
            "freeze_source",
            "failure_code",
            "failure_reason",
            "updated_at",
        ]
    )

    try:
        from .risk.features import record_successful_money_settle

        record_successful_money_settle(
            user=op.user,
            kind="topup",
            amount_uzs=Decimal(payment.amount_fiat or 0),
        )
    except Exception:  # noqa: BLE001
        logger.exception("risk_settle_record_failed topup=%s", op.id)

    from .checkout import cancel_pending_payments_for_target

    cancel_pending_payments_for_target(
        crypto_operation=op, exclude_id=payment.id, skip_in_flight_guard=True
    )

    _publish_op_status(op)
    publish_user_event(
        op.user_id,
        REWARD_BALANCE_CHANGED,
        data={
            "asset_symbol": REWARD_ASSET,
            "reason": RewardLedgerEntry.REASON_BALANCE_TOPUP,
            "operation_id": str(op.id),
        },
    )
    return op


def expire_pending_balance_topups(*, ttl_minutes: int | None = None) -> dict[str, int]:
    cfg = get_or_create_app_config()
    ttl = int(ttl_minutes) if ttl_minutes is not None else order_pending_ttl_minutes(cfg)
    ttl = max(5, min(ttl, 24 * 60))
    cutoff = timezone.now() - timedelta(minutes=ttl)
    cancelled = 0
    qs = (
        CryptoOperation.objects.filter(
            op_type=CryptoOperation.OP_BALANCE_TOPUP,
            status=CryptoOperation.STATUS_PENDING,
            created_at__lt=cutoff,
        )
        .order_by("created_at")
        .values_list("id", flat=True)[:200]
    )
    for op_id in list(qs):
        with transaction.atomic():
            op = (
                CryptoOperation.objects.select_for_update(of=("self",))
                .filter(
                    id=op_id,
                    op_type=CryptoOperation.OP_BALANCE_TOPUP,
                    status=CryptoOperation.STATUS_PENDING,
                )
                .first()
            )
            if not op:
                continue
            _cancel_pending_topup_locked(op)
            cancelled += 1
    if cancelled:
        logger.info("expire_pending_balance_topups cancelled=%s ttl_min=%s", cancelled, ttl)
    return {"cancelled": cancelled, "ttl_minutes": ttl}
