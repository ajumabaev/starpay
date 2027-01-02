"""Start external checkout sessions (Click / Payme / Whop / Prime) for pending orders."""

from __future__ import annotations

import logging
import secrets
from datetime import timedelta
from decimal import ROUND_CEILING, Decimal

from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.utils import timezone

from .exceptions import ClientError
from .models import BuyOrder, CryptoOperation, Payment, SubscriptionOrder, User
from .payment_methods import (
    METHOD_CLICK,
    METHOD_PAYME,
    METHOD_P2P_UZ,
    METHOD_TO_PROVIDER,
    METHOD_WHOP_CARD,
    apply_checkout_fee,
    method_fee_percent,
)
from .services import FIAT_DECIMALS, get_or_create_app_config

logger = logging.getLogger(__name__)

# Local TTL before we treat an inPAY invoice as stale when remote status is unknown.
INPAY_LOCAL_TTL = timedelta(minutes=25)
_INPAY_PROVIDERS = frozenset({Payment.PROVIDER_INPAY_CLICK, Payment.PROVIDER_INPAY_PAYME})
_CHECKOUT_LOCK_TTL_SEC = 45


def _checkout_lock_key(target_id: str) -> str:
    return f"checkout:lock:{target_id}"


def _acquire_checkout_lock(target_id: str) -> bool:
    return bool(cache.add(_checkout_lock_key(target_id), "1", timeout=_CHECKOUT_LOCK_TTL_SEC))


def _release_checkout_lock(target_id: str) -> None:
    try:
        cache.delete(_checkout_lock_key(target_id))
    except Exception:  # noqa: BLE001
        pass


def settle_inpay_if_remote_paid(
    payment: Payment,
    *,
    metadata: dict | None = None,
) -> Payment | None:
    """Settle only when inPAY GET /transactions reports paid (merchant id+token auth).

    Webhook body/signature alone never authorizes money movement — this is the
    authoritative check. Works for pending and late cancelled/expired rows.
    """
    if payment.provider not in _INPAY_PROVIDERS:
        return None
    if payment.status == Payment.STATUS_SUCCEEDED:
        return payment
    from .providers import inpay

    payload = inpay.remote_paid_payload(payment.provider_ref or "", str(payment.id))
    if not payload:
        return None

    amount = payload.get("amount")
    if amount is None:
        amount = payload.get("sum") or payload.get("paid_amount") or payment.amount_to_pay
    meta = {"inpay_remote": payload}
    if metadata:
        meta.update(metadata)
    try:
        return confirm_provider_payment(
            payment=payment,
            provider_ref=str(payload.get("id") or payment.provider_ref or payment.id)[:128],
            metadata=meta,
            expected_amount=amount,
            expected_currency="UZS",
            allowed_providers=set(_INPAY_PROVIDERS),
        )
    except ClientError:
        logger.info(
            "inpay_remote_settle_failed payment=%s",
            payment.id,
            exc_info=True,
        )
        return None


def _try_settle_remote_paid_inpay(payment: Payment) -> Payment | None:
    """If inPAY already shows success for a pending row, settle it. Else None."""
    if payment.status != Payment.STATUS_PENDING:
        return None
    return settle_inpay_if_remote_paid(payment, metadata={"inpay_recover": True})


def reconcile_pending_inpay_payments(*, limit: int = 40) -> dict:
    """Beat/ops: settle pending Click/Payme rows already paid at inPAY."""
    qs = (
        Payment.objects.filter(status=Payment.STATUS_PENDING, provider__in=_INPAY_PROVIDERS)
        .exclude(checkout_url="")
        .order_by("-created_at")[: max(1, min(int(limit or 40), 100))]
    )
    checked = 0
    settled = 0
    for payment in qs:
        checked += 1
        if settle_inpay_if_remote_paid(payment, metadata={"inpay_reconcile": True}) is not None:
            settled += 1
    return {"checked": checked, "settled": settled}


def _method_available(method_id: str) -> bool:
    """Checkout gate: toggles + credentials only.

    Lazy inPAY probe is UI-only (sheet opacity). Real checkout must still be
    callable so the next needed auth/create can recover health without waiting
    for a Celery poll.
    """
    from .payment_methods import (
        METHOD_CLICK,
        METHOD_PAYME,
        METHOD_P2P_UZ,
        METHOD_PRIME_RUB,
        METHOD_WHOP_CARD,
        inpay_configured,
        p2p_available,
        prime_configured,
        whop_configured,
    )

    cfg = get_or_create_app_config()
    if method_id == METHOD_P2P_UZ:
        return p2p_available()
    if method_id == METHOD_CLICK:
        return bool(cfg.pay_click_enabled) and inpay_configured()
    if method_id == METHOD_PAYME:
        return bool(cfg.pay_payme_enabled) and inpay_configured()
    if method_id == METHOD_WHOP_CARD:
        return bool(cfg.pay_whop_enabled) and whop_configured()
    if method_id == METHOD_PRIME_RUB:
        return bool(cfg.pay_prime_enabled) and prime_configured()
    return False


def _uzs_to_usd(amount_uzs: Decimal, usd_uzs_rate: Decimal) -> Decimal:
    if usd_uzs_rate <= 0:
        raise ClientError("PAYMENT_UNAVAILABLE", "FX rate unavailable", 503)
    return (amount_uzs / usd_uzs_rate).quantize(Decimal("0.01"))


def _uzs_to_rub(amount_uzs: Decimal, usd_uzs_rate: Decimal, usd_rub_rate: Decimal) -> Decimal:
    usd = _uzs_to_usd(amount_uzs, usd_uzs_rate)
    if usd_rub_rate <= 0:
        raise ClientError("PAYMENT_UNAVAILABLE", "FX rate unavailable", 503)
    return (usd * usd_rub_rate).quantize(Decimal("0.01"))


def _pending_payments_qs(
    *,
    order: BuyOrder | None = None,
    subscription_order: SubscriptionOrder | None = None,
    crypto_operation: CryptoOperation | None = None,
):
    qs = Payment.objects.select_for_update(of=("self",)).filter(status=Payment.STATUS_PENDING)
    if order is not None:
        return qs.filter(order=order)
    if subscription_order is not None:
        return qs.filter(subscription_order=subscription_order)
    if crypto_operation is not None:
        return qs.filter(crypto_operation=crypto_operation)
    raise ClientError("INVALID_REQUEST", "Payment target required", 400)


def _cancel_pending_card_payments(
    *,
    order: BuyOrder | None = None,
    subscription_order: SubscriptionOrder | None = None,
    crypto_operation: CryptoOperation | None = None,
    exclude_id=None,
) -> None:
    """Cancel pending payments for the target (local only — no provider HTTP / no refund)."""
    cancel_pending_payments_for_target(
        order=order,
        subscription_order=subscription_order,
        crypto_operation=crypto_operation,
        exclude_id=exclude_id,
    )


def cancel_pending_payments_for_target(
    *,
    order: BuyOrder | None = None,
    subscription_order: SubscriptionOrder | None = None,
    crypto_operation: CryptoOperation | None = None,
    exclude_id=None,
    skip_in_flight_guard: bool = False,
) -> int:
    """Cancel ALL pending payments for a target. Stamps inPAY rows for late-webhook recovery.

    No provider void / no auto-refund. Returns number of rows cancelled.
    """
    qs = Payment.objects.select_for_update(of=("self",)).filter(status=Payment.STATUS_PENDING)
    if order is not None:
        qs = qs.filter(order=order)
    elif subscription_order is not None:
        qs = qs.filter(subscription_order=subscription_order)
    elif crypto_operation is not None:
        qs = qs.filter(crypto_operation=crypto_operation)
    else:
        raise ClientError("INVALID_REQUEST", "Payment target required", 400)
    if exclude_id is not None:
        qs = qs.exclude(id=exclude_id)
    now = timezone.now()
    cancelled = 0
    for payment in qs:
        # Concurrent checkout create in flight — leave alone unless admin force.
        if (
            not skip_in_flight_guard
            and payment.provider in _INPAY_PROVIDERS
            and not (payment.checkout_url or "").strip()
        ):
            age = (now - payment.created_at) if payment.created_at else timedelta(0)
            if age < timedelta(seconds=_CHECKOUT_LOCK_TTL_SEC):
                continue
        payment.status = Payment.STATUS_CANCELLED
        payment.archived_payment_id = payment.payment_id
        payment.payment_id = None
        payment.updated_at = now
        # Keep checkout_url / provider_ref so a late inPAY webhook can still recover
        # while the order/top-up is still awaiting payment.
        if payment.provider in _INPAY_PROVIDERS:
            meta = dict(payment.metadata or {})
            meta["locally_superseded"] = True
            meta["superseded_at"] = now.isoformat()
            payment.metadata = meta
            payment.save(
                update_fields=[
                    "status",
                    "archived_payment_id",
                    "payment_id",
                    "metadata",
                    "updated_at",
                ]
            )
        else:
            payment.save(
                update_fields=["status", "archived_payment_id", "payment_id", "updated_at"]
            )
        cancelled += 1
    return cancelled


def _recover_remote_paid_inpay(
    *,
    order: BuyOrder | None = None,
    subscription_order: SubscriptionOrder | None = None,
    crypto_operation: CryptoOperation | None = None,
) -> Payment | None:
    """Outside DB locks: settle any pending inPAY invoice already paid at provider.

    Must not use select_for_update — HTTP probes run outside a transaction.
    """
    qs = Payment.objects.filter(status=Payment.STATUS_PENDING, provider__in=_INPAY_PROVIDERS).exclude(
        checkout_url=""
    )
    if order is not None:
        qs = qs.filter(order=order)
    elif subscription_order is not None:
        qs = qs.filter(subscription_order=subscription_order)
    elif crypto_operation is not None:
        qs = qs.filter(crypto_operation=crypto_operation)
    else:
        return None
    for payment in qs.order_by("-created_at")[:5]:
        settled = _try_settle_remote_paid_inpay(payment)
        if settled is not None:
            return settled
    return None


def _amounts_equal(left: Decimal, right: Decimal) -> bool:
    return Decimal(left).quantize(FIAT_DECIMALS) == Decimal(right).quantize(FIAT_DECIMALS)


def _local_inpay_reuse_ok(payment: Payment, charge_amount: Decimal) -> bool:
    if not payment.checkout_url:
        return False
    if not _amounts_equal(payment.amount_to_pay, charge_amount):
        return False
    now = timezone.now()
    if payment.expires_at and payment.expires_at <= now:
        return False
    if not payment.expires_at and payment.created_at and (now - payment.created_at) > INPAY_LOCAL_TTL:
        return False
    return True


def _peek_inpay_reuse_candidate(
    *,
    order_id: str | None,
    subscription_order_id: str | None,
    crypto_operation_id: str | None,
    provider: str,
    charge_amount: Decimal,
) -> Payment | None:
    """Unlocked peek + remote status (HTTP stays outside select_for_update)."""
    qs = (
        Payment.objects.filter(status=Payment.STATUS_PENDING, provider=provider)
        .exclude(checkout_url="")
        .order_by("-created_at")
    )
    if order_id:
        qs = qs.filter(order_id=order_id)
    elif subscription_order_id:
        qs = qs.filter(subscription_order_id=subscription_order_id)
    elif crypto_operation_id:
        qs = qs.filter(crypto_operation_id=crypto_operation_id)
    else:
        return None
    pending = qs.first()
    if not pending or not _local_inpay_reuse_ok(pending, charge_amount):
        return None

    from .providers import inpay

    remote = inpay.invoice_still_payable(
        provider_ref=pending.provider_ref or "",
        local_payment_id=str(pending.id),
    )
    if remote is False:
        return None
    return pending


def _book_charge_for_method(
    *,
    method: str,
    book_uzs: Decimal,
    cfg,
    usd_uzs: Decimal,
    usd_rub: Decimal,
) -> tuple[str, Decimal, Decimal, Decimal]:
    """Return (charge_currency, charge_amount, fee_percent, fee_uzs). Book UZS unchanged."""
    fee_pct = method_fee_percent(method, cfg)
    charge_uzs, fee_uzs = apply_checkout_fee(book_uzs, fee_pct)
    if method in {METHOD_CLICK, METHOD_PAYME, METHOD_P2P_UZ}:
        return "UZS", charge_uzs, fee_pct, fee_uzs
    if method == METHOD_WHOP_CARD:
        return "USD", _uzs_to_usd(charge_uzs, usd_uzs), fee_pct, fee_uzs
    return "RUB", _uzs_to_rub(charge_uzs, usd_uzs, usd_rub), fee_pct, fee_uzs


def _synthetic_email(user: User) -> str:
    tid = user.telegram_id or user.id
    return f"{tid}@users.starpay.local"


def _callback_url(path: str) -> str:
    origin = getattr(settings, "PUBLIC_ORIGIN", "").rstrip("/")
    return f"{origin}{path}"


def _redirect_after_pay(*, kind: str, order_id: str) -> str:
    origin = getattr(settings, "PUBLIC_ORIGIN", "").rstrip("/")
    if kind == "subscription":
        return f"{origin}/profile"
    if kind == "topup":
        return f"{origin}/balance"
    return f"{origin}/orders/{order_id}/success"


def _p2p_pending_reusable(pending: Payment | None, *, book_uzs: Decimal, fee_pct: Decimal) -> bool:
    if not pending:
        return False
    if pending.provider != Payment.PROVIDER_CARD_TG or not pending.card_id:
        return False
    if pending.fiat_currency != "UZS":
        return False
    if not _amounts_equal(pending.amount_fiat, book_uzs):
        return False
    meta_fee = (pending.metadata or {}).get("fee_percent")
    if meta_fee is None:
        return fee_pct <= 0
    try:
        return Decimal(str(meta_fee)).quantize(Decimal("0.01")) == fee_pct.quantize(Decimal("0.01"))
    except Exception:  # noqa: BLE001
        return fee_pct <= 0


@transaction.atomic
def _ensure_p2p_checkout(
    *,
    user: User,
    order_id: str | None = None,
    subscription_order_id: str | None = None,
    crypto_operation_id: str | None = None,
    client_fingerprint: dict | None = None,
) -> dict[str, str]:
    """Ensure a pending card_tg payment exists (restore after abandoned external checkout)."""
    if not _method_available(METHOD_P2P_UZ):
        raise ClientError("PAYMENT_UNAVAILABLE", "Payment method unavailable", 400)

    buy: BuyOrder | None = None
    sub: SubscriptionOrder | None = None
    topup: CryptoOperation | None = None
    if order_id:
        buy = (
            BuyOrder.objects.select_for_update()
            .select_related("user", "asset")
            .filter(id=order_id, user=user)
            .first()
        )
        if not buy:
            raise ClientError("ORDER_NOT_FOUND", "Order not found", 404)
        if buy.status != BuyOrder.STATUS_PENDING_PAYMENT:
            raise ClientError("ORDER_NOT_PAYABLE", "Order cannot be paid", 400)
        book_uzs = Decimal(buy.amount_fiat).quantize(FIAT_DECIMALS)
    elif subscription_order_id:
        sub = (
            SubscriptionOrder.objects.select_for_update()
            .select_related("user", "plan")
            .filter(id=subscription_order_id, user=user)
            .first()
        )
        if not sub:
            raise ClientError("ORDER_NOT_FOUND", "Subscription order not found", 404)
        if sub.status != SubscriptionOrder.STATUS_PENDING_PAYMENT:
            raise ClientError("ORDER_NOT_PAYABLE", "Order cannot be paid", 400)
        book_uzs = Decimal(sub.amount_fiat).quantize(FIAT_DECIMALS)
    elif crypto_operation_id:
        topup = (
            CryptoOperation.objects.select_for_update(of=("self",))
            .filter(
                id=crypto_operation_id,
                user=user,
                op_type=CryptoOperation.OP_BALANCE_TOPUP,
            )
            .first()
        )
        if not topup:
            raise ClientError("ORDER_NOT_FOUND", "Top-up not found", 404)
        if topup.status != CryptoOperation.STATUS_PENDING:
            raise ClientError("ORDER_NOT_PAYABLE", "Top-up cannot be paid", 400)
        book_uzs = Decimal(topup.metadata.get("amount_fiat") or 0).quantize(FIAT_DECIMALS)
        if book_uzs <= 0:
            # fallback: payment.amount_fiat
            pay = topup.payments.order_by("-created_at").first()
            book_uzs = Decimal(pay.amount_fiat if pay else 0).quantize(FIAT_DECIMALS)
        if book_uzs <= 0:
            raise ClientError("INVALID_AMOUNT", "Top-up amount missing", 400)
    else:
        raise ClientError("INVALID_REQUEST", "Order id required", 400)

    cfg = get_or_create_app_config()
    fee_pct = method_fee_percent(METHOD_P2P_UZ, cfg)
    qs = _pending_payments_qs(order=buy, subscription_order=sub, crypto_operation=topup)
    pending = qs.order_by("-created_at").first()
    if _p2p_pending_reusable(pending, book_uzs=book_uzs, fee_pct=fee_pct):
        if client_fingerprint and pending is not None:
            _attach_checkout_snapshot(
                user=user,
                payment=pending,
                subject=buy or sub or topup,
                snapshot=client_fingerprint,
            )
        return {"pay_url": "", "payment_id": str(pending.id), "mode": "p2p"}

    _cancel_pending_card_payments(order=buy, subscription_order=sub, crypto_operation=topup)
    _restore_card_tg_payment(
        order=buy,
        subscription_order=sub,
        crypto_operation=topup,
        config=cfg,
        book_uzs=book_uzs,
        fee_percent=fee_pct,
    )
    restored = (
        _pending_payments_qs(order=buy, subscription_order=sub, crypto_operation=topup)
        .filter(provider=Payment.PROVIDER_CARD_TG)
        .order_by("-created_at")
        .first()
    )
    if restored is not None and client_fingerprint:
        _attach_checkout_snapshot(
            user=user,
            payment=restored,
            subject=buy or sub or topup,
            snapshot=client_fingerprint,
        )
    return {"pay_url": "", "payment_id": str(restored.id) if restored else "", "mode": "p2p"}


def _attach_checkout_snapshot(*, user, payment, subject, snapshot: dict | None) -> None:
    if not snapshot:
        return
    from .risk.fingerprint import (
        KIND_CHECKOUT,
        attach_to_metadata,
        persist_action_snapshot,
    )

    attach_to_metadata(payment, snapshot)
    if subject is not None:
        attach_to_metadata(subject, snapshot)
    persist_action_snapshot(
        user=user,
        kind=KIND_CHECKOUT,
        snapshot=snapshot,
        subject=subject or payment,
        payment_provider=getattr(payment, "provider", "") or "",
        provider_ref=getattr(payment, "provider_ref", "") or "",
        card_id=getattr(payment, "card_id", None),
    )


def start_checkout(
    *,
    user: User,
    method: str,
    order_id: str | None = None,
    subscription_order_id: str | None = None,
    crypto_operation_id: str | None = None,
    client_fingerprint: dict | None = None,
) -> dict[str, str]:
    method = (method or "").strip().lower()
    if method == METHOD_P2P_UZ:
        return _ensure_p2p_checkout(
            user=user,
            order_id=order_id,
            subscription_order_id=subscription_order_id,
            crypto_operation_id=crypto_operation_id,
            client_fingerprint=client_fingerprint,
        )
    if method not in METHOD_TO_PROVIDER:
        raise ClientError("INVALID_PAYMENT_METHOD", "Unsupported payment method", 400)
    if not _method_available(method):
        raise ClientError("PAYMENT_UNAVAILABLE", "Payment method unavailable", 400)

    buy: BuyOrder | None = None
    sub: SubscriptionOrder | None = None
    topup: CryptoOperation | None = None
    if order_id:
        buy = BuyOrder.objects.select_related("user", "asset").filter(id=order_id, user=user).first()
        if not buy:
            raise ClientError("ORDER_NOT_FOUND", "Order not found", 404)
        if buy.status != BuyOrder.STATUS_PENDING_PAYMENT:
            raise ClientError("ORDER_NOT_PAYABLE", "Order cannot be paid", 400)
        amount_uzs = Decimal(buy.amount_fiat).quantize(FIAT_DECIMALS)
        kind = "order"
        target_id = str(buy.id)
        number = buy.number
    elif subscription_order_id:
        sub = (
            SubscriptionOrder.objects.select_related("user", "plan")
            .filter(id=subscription_order_id, user=user)
            .first()
        )
        if not sub:
            raise ClientError("ORDER_NOT_FOUND", "Subscription order not found", 404)
        if sub.status != SubscriptionOrder.STATUS_PENDING_PAYMENT:
            raise ClientError("ORDER_NOT_PAYABLE", "Order cannot be paid", 400)
        amount_uzs = Decimal(sub.amount_fiat).quantize(FIAT_DECIMALS)
        kind = "subscription"
        target_id = str(sub.id)
        number = sub.number
    elif crypto_operation_id:
        topup = CryptoOperation.objects.filter(
            id=crypto_operation_id,
            user=user,
            op_type=CryptoOperation.OP_BALANCE_TOPUP,
        ).first()
        if not topup:
            raise ClientError("ORDER_NOT_FOUND", "Top-up not found", 404)
        if topup.status != CryptoOperation.STATUS_PENDING:
            raise ClientError("ORDER_NOT_PAYABLE", "Top-up cannot be paid", 400)
        amount_uzs = Decimal((topup.metadata or {}).get("amount_fiat") or 0).quantize(FIAT_DECIMALS)
        if amount_uzs <= 0:
            pay = topup.payments.order_by("-created_at").first()
            amount_uzs = Decimal(pay.amount_fiat if pay else 0).quantize(FIAT_DECIMALS)
        if amount_uzs <= 0:
            raise ClientError("INVALID_AMOUNT", "Top-up amount missing", 400)
        kind = "topup"
        target_id = str(topup.id)
        number = topup.number
    else:
        raise ClientError("INVALID_REQUEST", "Order id required", 400)

    provider = METHOD_TO_PROVIDER[method]
    cfg = get_or_create_app_config()
    from .fx import get_usd_rub_rate, get_usd_uzs_rate

    usd_uzs = get_usd_uzs_rate(cfg.usd_uzs_rate)
    usd_rub = get_usd_rub_rate(cfg.usd_rub_rate)
    charge_currency, charge_amount, fee_pct, fee_uzs = _book_charge_for_method(
        method=method,
        book_uzs=amount_uzs,
        cfg=cfg,
        usd_uzs=usd_uzs,
        usd_rub=usd_rub,
    )

    if not _acquire_checkout_lock(target_id):
        raise ClientError("PAYMENT_CAPACITY", "Checkout already in progress — try again", 409)

    try:
        # Recover money first (HTTP outside locks): pending inPAY already paid remotely.
        recovered = _recover_remote_paid_inpay(
            order=buy, subscription_order=sub, crypto_operation=topup
        )
        if recovered is not None:
            return {
                "pay_url": "",
                "payment_id": str(recovered.id),
                "mode": "already_paid",
            }

        reuse_id = None
        if method in {METHOD_CLICK, METHOD_PAYME}:
            candidate = _peek_inpay_reuse_candidate(
                order_id=str(buy.id) if buy is not None else None,
                subscription_order_id=str(sub.id) if sub is not None else None,
                crypto_operation_id=str(topup.id) if topup is not None else None,
                provider=provider,
                charge_amount=charge_amount,
            )
            if candidate is not None:
                reuse_id = candidate.id

        with transaction.atomic():
            if buy is not None:
                buy = (
                    BuyOrder.objects.select_for_update()
                    .select_related("user", "asset")
                    .filter(id=buy.id, user=user)
                    .first()
                )
                if not buy or buy.status != BuyOrder.STATUS_PENDING_PAYMENT:
                    raise ClientError("ORDER_NOT_PAYABLE", "Order cannot be paid", 400)
                amount_uzs = Decimal(buy.amount_fiat).quantize(FIAT_DECIMALS)
            elif sub is not None:
                sub = (
                    SubscriptionOrder.objects.select_for_update()
                    .select_related("user", "plan")
                    .filter(id=sub.id, user=user)
                    .first()
                )
                if not sub or sub.status != SubscriptionOrder.STATUS_PENDING_PAYMENT:
                    raise ClientError("ORDER_NOT_PAYABLE", "Order cannot be paid", 400)
                amount_uzs = Decimal(sub.amount_fiat).quantize(FIAT_DECIMALS)
            else:
                assert topup is not None
                topup = (
                    CryptoOperation.objects.select_for_update(of=("self",))
                    .filter(
                        id=topup.id,
                        user=user,
                        op_type=CryptoOperation.OP_BALANCE_TOPUP,
                        status=CryptoOperation.STATUS_PENDING,
                    )
                    .first()
                )
                if not topup:
                    raise ClientError("ORDER_NOT_PAYABLE", "Top-up cannot be paid", 400)
                amount_uzs = Decimal(
                    (topup.metadata or {}).get("amount_fiat") or amount_uzs
                ).quantize(FIAT_DECIMALS)

            charge_currency, charge_amount, fee_pct, fee_uzs = _book_charge_for_method(
                method=method,
                book_uzs=amount_uzs,
                cfg=cfg,
                usd_uzs=usd_uzs,
                usd_rub=usd_rub,
            )

            if reuse_id is not None and method in {METHOD_CLICK, METHOD_PAYME}:
                reused = (
                    Payment.objects.select_for_update(of=("self",))
                    .filter(id=reuse_id, status=Payment.STATUS_PENDING, provider=provider)
                    .first()
                )
                if reused is not None and _local_inpay_reuse_ok(reused, charge_amount):
                    _cancel_pending_card_payments(
                        order=buy,
                        subscription_order=sub,
                        crypto_operation=topup,
                        exclude_id=reused.id,
                    )
                    return {"pay_url": reused.checkout_url, "payment_id": str(reused.id)}

            _cancel_pending_card_payments(
                order=buy, subscription_order=sub, crypto_operation=topup
            )

            payment = Payment.objects.create(
                order=buy,
                subscription_order=sub,
                crypto_operation=topup,
                provider=provider,
                status=Payment.STATUS_PENDING,
                fiat_currency=charge_currency,
                amount_fiat=amount_uzs,
                amount_to_pay=charge_amount,
                payment_id=None,
                card=None,
                idempotency_key=f"ext:{provider}:{target_id}:{secrets.token_hex(8)}",
                metadata={
                    "method": method,
                    "kind": kind,
                    "book_amount_uzs": str(amount_uzs),
                    "fee_percent": str(fee_pct),
                    "fee_amount_uzs": str(fee_uzs),
                },
            )
            payment_id = payment.id
            if client_fingerprint:
                _attach_checkout_snapshot(
                    user=user,
                    payment=payment,
                    subject=buy or sub or topup,
                    snapshot=client_fingerprint,
                )

        description = f"StarPay #{number}"
        charge_uzs_int = int(
            Decimal(charge_amount).to_integral_value(rounding=ROUND_CEILING)
        )

        try:
            if method in {METHOD_CLICK, METHOD_PAYME}:
                from .providers import inpay

                result = inpay.create_payment(
                    amount_uzs=charge_uzs_int,
                    payment_method="click" if method == METHOD_CLICK else "payme",
                    callback_url=_callback_url("/api/webhooks/inpay/"),
                    description=description,
                    order_id=str(payment_id),
                )
            elif method == METHOD_WHOP_CARD:
                from .providers import whop

                result = whop.create_checkout(
                    amount_usd=charge_amount,
                    metadata={
                        "payment_id": str(payment_id),
                        "order_id": target_id,
                        "kind": kind,
                    },
                    redirect_url=_redirect_after_pay(kind=kind, order_id=target_id),
                )
            else:
                from .providers import prime

                result = prime.init_payment(
                    sum_rub=charge_amount,
                    inner_id=str(payment_id),
                    email=_synthetic_email(user),
                    comment=description,
                    pay_way="1",
                )
        except Exception:
            with transaction.atomic():
                Payment.objects.filter(id=payment_id, status=Payment.STATUS_PENDING).delete()
                _restore_card_tg_payment(
                    order=buy,
                    subscription_order=sub,
                    crypto_operation=topup,
                    config=cfg,
                    book_uzs=amount_uzs,
                    fee_percent=method_fee_percent(METHOD_P2P_UZ, cfg),
                )
            raise

        pay_url = str(result.get("pay_url") or "")
        provider_ref = str(result.get("provider_ref") or "")[:128]
        ttl_seconds = int(result.get("ttl_seconds") or INPAY_LOCAL_TTL.total_seconds())

        with transaction.atomic():
            payment = (
                Payment.objects.select_for_update(of=("self",))
                .filter(id=payment_id, status=Payment.STATUS_PENDING)
                .first()
            )
            if not payment:
                from .ops_alerts import enqueue_ops_loss_alert

                enqueue_ops_loss_alert(
                    kind=f"inpay:orphan_invoice:{provider_ref or payment_id}",
                    text=(
                        "💳 External invoice created but local payment row was cancelled\n"
                        f"Payment id: {payment_id}\n"
                        f"Provider ref: {(provider_ref or '—')[:80]}\n"
                        f"Pay URL present: {bool(pay_url)}\n"
                        "Likely concurrent checkout. If client pays, webhook may be unmatched — "
                        "reconcile manually."
                    ),
                    ttl_sec=30 * 60,
                )
                raise ClientError("PAYMENT_NOT_FOUND", "Payment not found", 404)
            payment.checkout_url = pay_url[:1024]
            payment.provider_ref = provider_ref
            if method in {METHOD_CLICK, METHOD_PAYME} and ttl_seconds > 0:
                payment.expires_at = timezone.now() + timedelta(seconds=ttl_seconds)
            payment.metadata = {
                **(payment.metadata or {}),
                "provider_create": result.get("raw") or {},
            }
            payment.save(
                update_fields=[
                    "checkout_url",
                    "provider_ref",
                    "metadata",
                    "expires_at",
                    "updated_at",
                ]
            )
        return {"pay_url": pay_url, "payment_id": str(payment_id)}
    finally:
        _release_checkout_lock(target_id)


def _restore_card_tg_payment(
    *,
    order: BuyOrder | None = None,
    subscription_order: SubscriptionOrder | None = None,
    crypto_operation: CryptoOperation | None = None,
    config,
    book_uzs: Decimal | None = None,
    fee_percent: Decimal | None = None,
) -> None:
    """Re-create P2P card payment if external checkout creation failed."""
    from .services import (
        _assign_unique_amount_to_pay,
        _create_pending_payment,
        _order_receiving_card,
        _pending_on_card,
        _pick_active_card,
        _receiver_fields,
        order_pending_ttl_minutes,
    )

    fee_pct = Decimal(fee_percent if fee_percent is not None else 0)
    if order is not None and fee_pct <= 0 and book_uzs is None:
        _create_pending_payment(
            order=order,
            config=config,
            idempotency_key=f"pay-restore:{order.id}:{secrets.token_hex(6)}",
        )
        return

    if order is not None:
        book = Decimal(book_uzs if book_uzs is not None else order.amount_fiat).quantize(FIAT_DECIMALS)
    elif subscription_order is not None:
        book = Decimal(
            book_uzs if book_uzs is not None else subscription_order.amount_fiat
        ).quantize(FIAT_DECIMALS)
    elif crypto_operation is not None:
        book = Decimal(
            book_uzs
            if book_uzs is not None
            else (crypto_operation.metadata or {}).get("amount_fiat") or 0
        ).quantize(FIAT_DECIMALS)
    else:
        return

    charge_uzs, fee_uzs = apply_checkout_fee(book, fee_pct)
    base_uzs = int(charge_uzs.to_integral_value(rounding=ROUND_CEILING))
    if base_uzs <= 0:
        return

    card = _order_receiving_card(order) if order is not None else _pick_active_card()
    ttl_min = order_pending_ttl_minutes(config)
    expires_at = timezone.now() + timedelta(minutes=ttl_min) if crypto_operation is not None else None
    target_key = (
        f"order:{order.id}"
        if order is not None
        else f"sub:{subscription_order.id}"
        if subscription_order is not None
        else f"topup:{crypto_operation.id}"
    )
    from .models import AppConfigSingleton
    from .partner_debt import release_expired_invoices
    from .services import PAYMENT_SUFFIX_MAX

    AppConfigSingleton.objects.select_for_update().get_or_create(singleton_key="default")
    release_expired_invoices()
    used_amounts = {
        Decimal(amount).quantize(FIAT_DECIMALS)
        for amount in _pending_on_card(card).values_list("amount_to_pay", flat=True)
    }
    for _attempt in range(PAYMENT_SUFFIX_MAX + 1):
        amount_to_pay, payment_id = _assign_unique_amount_to_pay(
            base_uzs=base_uzs,
            card=card,
            used_amounts=used_amounts,
        )
        try:
            with transaction.atomic():
                Payment.objects.create(
                    order=order,
                    subscription_order=subscription_order,
                    crypto_operation=crypto_operation,
                    provider=Payment.PROVIDER_CARD_TG,
                    status=Payment.STATUS_PENDING,
                    fiat_currency="UZS",
                    amount_fiat=book,
                    amount_to_pay=amount_to_pay,
                    payment_id=payment_id,
                    expires_at=expires_at,
                    **_receiver_fields(card),
                    idempotency_key=f"pay-restore:{target_key}:{secrets.token_hex(6)}"[:128],
                    metadata={
                        "method": METHOD_P2P_UZ,
                        "book_amount_uzs": str(book),
                        "fee_percent": str(fee_pct),
                        "fee_amount_uzs": str(fee_uzs),
                    },
                )
            return
        except IntegrityError:
            used_amounts.add(amount_to_pay.quantize(FIAT_DECIMALS))
    return


@transaction.atomic
def confirm_provider_payment(
    *,
    payment: Payment,
    provider_ref: str,
    metadata: dict | None = None,
    expected_amount: Decimal | str | int | float | None = None,
    expected_currency: str | None = None,
    allowed_providers: set[str] | None = None,
) -> Payment:
    """Idempotent settle for external providers → same paid/fulfill path as HUMO.

    No provider refunds. Late Click/Payme pays after a local method-switch cancel
    are recovered when the order/top-up is still awaiting payment.
    """
    from .services import _mark_order_paid
    from .subscriptions import _mark_subscription_paid
    from .webhook_security import amounts_match

    payment = (
        Payment.objects.select_for_update(of=("self",))
        .select_related(
            "order",
            "subscription_order",
            "crypto_operation",
            "order__asset",
            "subscription_order__plan",
        )
        .filter(id=payment.id)
        .first()
    )
    if not payment:
        raise ClientError("PAYMENT_NOT_FOUND", "Payment not found", 404)

    if payment.status == Payment.STATUS_SUCCEEDED:
        return payment

    late_recover = False
    if payment.status != Payment.STATUS_PENDING:
        late_recover = (
            payment.provider in _INPAY_PROVIDERS
            and payment.status
            in {Payment.STATUS_CANCELLED, Payment.STATUS_EXPIRED}
            and _inpay_target_still_awaiting(payment)
        )
        if not late_recover:
            try:
                from .ops_alerts import enqueue_ops_loss_alert

                enqueue_ops_loss_alert(
                    kind=f"provider_settle_not_payable:{payment.id}",
                    text=(
                        "💳 Provider webhook hit non-pending payment\n"
                        f"Payment: {payment.id}\n"
                        f"Provider: {payment.provider}\n"
                        f"Status: {payment.status}\n"
                        f"Ref: {(provider_ref or '')[:80]}\n"
                        "Client may have been charged while StarPay cancelled/switched the payment. "
                        "Reconcile manually (no auto-refund)."
                    ),
                    ttl_sec=30 * 60,
                )
            except Exception:  # noqa: BLE001
                logger.exception("provider_settle_ops_alert_failed")
            raise ClientError("PAYMENT_NOT_PAYABLE", "Payment cannot be confirmed", 400)

    if allowed_providers and payment.provider not in allowed_providers:
        raise ClientError("PAYMENT_PROVIDER_MISMATCH", "Payment provider mismatch", 400)

    if expected_currency and payment.fiat_currency.upper() != expected_currency.upper():
        try:
            from .ops_alerts import enqueue_ops_loss_alert

            enqueue_ops_loss_alert(
                kind=f"provider_currency_mismatch:{payment.id}",
                text=(
                    "💳 Provider currency mismatch after charge\n"
                    f"Payment: {payment.id}\n"
                    f"Expected: {payment.fiat_currency}\n"
                    f"Got: {expected_currency}\n"
                    "Reconcile manually — client may already have paid."
                ),
                ttl_sec=30 * 60,
            )
        except Exception:  # noqa: BLE001
            logger.exception("provider_currency_ops_alert_failed")
        raise ClientError("PAYMENT_CURRENCY_MISMATCH", "Payment currency mismatch", 400)

    if expected_amount is not None and not amounts_match(
        payment.amount_to_pay,
        expected_amount,
        tolerance=Decimal("1") if payment.fiat_currency.upper() == "UZS" else Decimal("0.05"),
    ):
        logger.warning(
            "payment_amount_mismatch payment=%s expected=%s got=%s currency=%s",
            payment.id,
            payment.amount_to_pay,
            expected_amount,
            payment.fiat_currency,
        )
        try:
            from .ops_alerts import enqueue_ops_loss_alert

            enqueue_ops_loss_alert(
                kind=f"provider_amount_mismatch:{payment.id}",
                text=(
                    "💳 Provider amount mismatch after charge\n"
                    f"Payment: {payment.id}\n"
                    f"Provider: {payment.provider}\n"
                    f"Expected: {payment.amount_to_pay} {payment.fiat_currency}\n"
                    f"Got: {expected_amount}\n"
                    "Order stays unpaid while provider may have charged. Reconcile manually."
                ),
                ttl_sec=30 * 60,
            )
        except Exception:  # noqa: BLE001
            logger.exception("provider_amount_ops_alert_failed")
        raise ClientError("PAYMENT_AMOUNT_MISMATCH", "Paid amount does not match", 400)

    # Amount/currency OK — revive cancelled/expired inPAY so settle can proceed.
    if late_recover:
        payment.status = Payment.STATUS_PENDING
        meta = dict(payment.metadata or {})
        meta["late_pay_recovered"] = True
        meta["late_pay_recovered_at"] = timezone.now().isoformat()
        payment.metadata = meta
        payment.save(update_fields=["status", "metadata", "updated_at"])
        _cancel_pending_card_payments(
            order=payment.order,
            subscription_order=payment.subscription_order,
            crypto_operation=payment.crypto_operation,
            exclude_id=payment.id,
        )
        try:
            from .ops_alerts import enqueue_ops_loss_alert

            enqueue_ops_loss_alert(
                kind=f"inpay:late_pay_recovered:{payment.id}",
                text=(
                    "✅ Late inPAY pay recovered (no refund)\n"
                    f"Payment: {payment.id}\n"
                    f"Provider: {payment.provider}\n"
                    f"Ref: {(provider_ref or payment.provider_ref or '')[:80]}\n"
                    "Local row was cancelled (method switch / expire) but provider "
                    "charged and the order/top-up was still awaiting payment — credited."
                ),
                ttl_sec=30 * 60,
            )
        except Exception:  # noqa: BLE001
            logger.exception("inpay_late_pay_recover_alert_failed")

    ref = (provider_ref or payment.provider_ref or str(payment.id))[:128]

    if payment.order_id and payment.order:
        order = BuyOrder.objects.select_for_update().filter(id=payment.order_id).first()
        if not order or order.status != BuyOrder.STATUS_PENDING_PAYMENT:
            try:
                from .ops_alerts import enqueue_ops_loss_alert

                enqueue_ops_loss_alert(
                    kind=f"provider_order_not_payable:{payment.id}",
                    text=(
                        "💳 Provider paid but order is not pending_payment\n"
                        f"Payment: {payment.id}\n"
                        f"Order: {payment.order_id}\n"
                        f"Order status: {getattr(order, 'status', None)}\n"
                        "Client may have been charged. Reconcile / fulfill manually."
                    ),
                    ttl_sec=30 * 60,
                )
            except Exception:  # noqa: BLE001
                logger.exception("provider_order_ops_alert_failed")
            raise ClientError("ORDER_NOT_PAYABLE", "Order cannot be paid", 400)
        _mark_order_paid(order=order, payment=payment, provider_ref=ref, metadata=metadata)
        from .risk.gates import after_buy_order_paid, extract_payment_fingerprint

        after_buy_order_paid(
            order,
            payment=payment,
            fingerprint=extract_payment_fingerprint(payment, metadata),
        )
    elif payment.subscription_order_id and payment.subscription_order:
        order = SubscriptionOrder.objects.select_for_update().filter(id=payment.subscription_order_id).first()
        if not order or order.status != SubscriptionOrder.STATUS_PENDING_PAYMENT:
            try:
                from .ops_alerts import enqueue_ops_loss_alert

                enqueue_ops_loss_alert(
                    kind=f"provider_sub_not_payable:{payment.id}",
                    text=(
                        "💳 Provider paid but subscription order is not pending\n"
                        f"Payment: {payment.id}\n"
                        f"Subscription order: {payment.subscription_order_id}\n"
                        f"Status: {getattr(order, 'status', None)}\n"
                        "Reconcile manually."
                    ),
                    ttl_sec=30 * 60,
                )
            except Exception:  # noqa: BLE001
                logger.exception("provider_sub_ops_alert_failed")
            raise ClientError("ORDER_NOT_PAYABLE", "Order cannot be paid", 400)
        if getattr(order.user, "is_blocked", False):
            try:
                from .ops_alerts import enqueue_ops_alert

                enqueue_ops_alert(
                    f"🧊 Subscription pay held — user blocked\n"
                    f"Payment: {payment.id}\nSub order: {order.id}\nUser: #{order.user_id}"
                )
            except Exception:  # noqa: BLE001
                logger.exception("sub_blocked_alert_failed")
            # Still mark payment succeeded for reconciliation, but skip activation.
            payment.status = Payment.STATUS_SUCCEEDED
            payment.provider_ref = ref[:128]
            payment.succeeded_at = timezone.now()
            payment.save(update_fields=["status", "provider_ref", "succeeded_at", "updated_at"])
            return payment
        _mark_subscription_paid(order=order, payment=payment, provider_ref=ref, metadata=metadata)
    elif payment.crypto_operation_id and payment.crypto_operation:
        from .balance_topup import complete_balance_topup_from_payment

        op = (
            CryptoOperation.objects.select_for_update(of=("self",))
            .filter(id=payment.crypto_operation_id)
            .first()
        )
        if not op or op.status != CryptoOperation.STATUS_PENDING:
            if (
                op
                and op.status == CryptoOperation.STATUS_COMPLETED
                and payment.status == Payment.STATUS_SUCCEEDED
            ):
                return payment
            if (
                op
                and op.status == CryptoOperation.STATUS_FROZEN
                and payment.status == Payment.STATUS_SUCCEEDED
            ):
                return payment
            try:
                from .ops_alerts import enqueue_ops_loss_alert

                enqueue_ops_loss_alert(
                    kind=f"provider_topup_not_payable:{payment.id}",
                    text=(
                        "💳 Provider paid but balance top-up is not pending\n"
                        f"Payment: {payment.id}\n"
                        f"Top-up: {payment.crypto_operation_id}\n"
                        f"Status: {getattr(op, 'status', None)}\n"
                        "Reconcile manually."
                    ),
                    ttl_sec=30 * 60,
                )
            except Exception:  # noqa: BLE001
                logger.exception("provider_topup_ops_alert_failed")
            raise ClientError("ORDER_NOT_PAYABLE", "Top-up cannot be paid", 400)
        complete_balance_topup_from_payment(
            op=op,
            payment=payment,
            provider_ref=ref,
            metadata=metadata,
        )
    else:
        raise ClientError("PAYMENT_NOT_FOUND", "Payment target missing", 404)

    payment.refresh_from_db()
    return payment


def _inpay_target_still_awaiting(payment: Payment) -> bool:
    """True if order/sub/top-up can still be credited (no auto-refund path)."""
    if payment.order_id:
        order = payment.order
        if order is None:
            order = BuyOrder.objects.filter(id=payment.order_id).first()
        return bool(order and order.status == BuyOrder.STATUS_PENDING_PAYMENT)
    if payment.subscription_order_id:
        sub = payment.subscription_order
        if sub is None:
            sub = SubscriptionOrder.objects.filter(id=payment.subscription_order_id).first()
        return bool(sub and sub.status == SubscriptionOrder.STATUS_PENDING_PAYMENT)
    if payment.crypto_operation_id:
        op = payment.crypto_operation
        if op is None:
            op = CryptoOperation.objects.filter(id=payment.crypto_operation_id).first()
        return bool(op and op.status == CryptoOperation.STATUS_PENDING)
    return False
