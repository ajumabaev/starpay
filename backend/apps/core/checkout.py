"""Start external checkout sessions (Click / Payme / Whop / Prime) for pending orders."""

from __future__ import annotations

import logging
import secrets
from decimal import ROUND_CEILING, Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .exceptions import ClientError
from .models import BuyOrder, Payment, SubscriptionOrder, User
from .payment_methods import (
    METHOD_CLICK,
    METHOD_PAYME,
    METHOD_P2P_UZ,
    METHOD_TO_PROVIDER,
    METHOD_WHOP_CARD,
    list_payment_methods,
)
from .services import FIAT_DECIMALS, get_or_create_app_config

logger = logging.getLogger(__name__)


def _method_available(method_id: str) -> bool:
    return any(m["id"] == method_id and m["available"] for m in list_payment_methods())


def _uzs_to_usd(amount_uzs: Decimal, usd_uzs_rate: Decimal) -> Decimal:
    if usd_uzs_rate <= 0:
        raise ClientError("PAYMENT_UNAVAILABLE", "FX rate unavailable", 503)
    return (amount_uzs / usd_uzs_rate).quantize(Decimal("0.01"))


def _uzs_to_rub(amount_uzs: Decimal, usd_uzs_rate: Decimal, usd_rub_rate: Decimal) -> Decimal:
    usd = _uzs_to_usd(amount_uzs, usd_uzs_rate)
    if usd_rub_rate <= 0:
        raise ClientError("PAYMENT_UNAVAILABLE", "FX rate unavailable", 503)
    return (usd * usd_rub_rate).quantize(Decimal("0.01"))


def _cancel_pending_card_payments(*, order: BuyOrder | None, subscription_order: SubscriptionOrder | None) -> None:
    qs = Payment.objects.select_for_update(of=("self",)).filter(status=Payment.STATUS_PENDING)
    if order is not None:
        qs = qs.filter(order=order)
    else:
        qs = qs.filter(subscription_order=subscription_order)
    now = timezone.now()
    for payment in qs:
        payment.status = Payment.STATUS_CANCELLED
        payment.archived_payment_id = payment.payment_id
        payment.payment_id = None
        payment.updated_at = now
        payment.save(
            update_fields=["status", "archived_payment_id", "payment_id", "updated_at"]
        )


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
    return f"{origin}/orders/{order_id}/success"


def _ensure_p2p_checkout(
    *,
    user: User,
    order_id: str | None,
    subscription_order_id: str | None,
) -> dict[str, str]:
    """Ensure a pending card_tg payment exists (restore after abandoned external checkout)."""
    if not _method_available(METHOD_P2P_UZ):
        raise ClientError("PAYMENT_UNAVAILABLE", "Payment method unavailable", 400)

    buy: BuyOrder | None = None
    sub: SubscriptionOrder | None = None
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
    else:
        raise ClientError("INVALID_REQUEST", "Order id required", 400)

    cfg = get_or_create_app_config()
    qs = Payment.objects.select_for_update(of=("self",)).filter(status=Payment.STATUS_PENDING)
    qs = qs.filter(order=buy) if buy is not None else qs.filter(subscription_order=sub)
    pending = qs.order_by("-created_at").first()
    if (
        pending
        and pending.provider == Payment.PROVIDER_CARD_TG
        and pending.card_id
        and pending.fiat_currency == "UZS"
    ):
        return {"pay_url": "", "payment_id": str(pending.id), "mode": "p2p"}

    _cancel_pending_card_payments(order=buy, subscription_order=sub)
    _restore_card_tg_payment(order=buy, subscription_order=sub, config=cfg)
    restored = (
        Payment.objects.filter(
            status=Payment.STATUS_PENDING,
            provider=Payment.PROVIDER_CARD_TG,
            **({"order": buy} if buy is not None else {"subscription_order": sub}),
        )
        .order_by("-created_at")
        .first()
    )
    return {"pay_url": "", "payment_id": str(restored.id) if restored else "", "mode": "p2p"}


@transaction.atomic
def start_checkout(
    *,
    user: User,
    method: str,
    order_id: str | None = None,
    subscription_order_id: str | None = None,
) -> dict[str, str]:
    method = (method or "").strip().lower()
    if method == METHOD_P2P_UZ:
        return _ensure_p2p_checkout(
            user=user, order_id=order_id, subscription_order_id=subscription_order_id
        )
    if method not in METHOD_TO_PROVIDER:
        raise ClientError("INVALID_PAYMENT_METHOD", "Unsupported payment method", 400)
    if not _method_available(method):
        raise ClientError("PAYMENT_UNAVAILABLE", "Payment method unavailable", 400)

    buy: BuyOrder | None = None
    sub: SubscriptionOrder | None = None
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
        amount_uzs = Decimal(buy.amount_fiat).quantize(FIAT_DECIMALS)
        kind = "order"
        target_id = str(buy.id)
        number = buy.number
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
        amount_uzs = Decimal(sub.amount_fiat).quantize(FIAT_DECIMALS)
        kind = "subscription"
        target_id = str(sub.id)
        number = sub.number
    else:
        raise ClientError("INVALID_REQUEST", "Order id required", 400)

    provider = METHOD_TO_PROVIDER[method]
    cfg = get_or_create_app_config()
    from .fx import get_usd_rub_rate, get_usd_uzs_rate

    usd_uzs = get_usd_uzs_rate(cfg.usd_uzs_rate)
    usd_rub = get_usd_rub_rate(cfg.usd_rub_rate)

    _cancel_pending_card_payments(order=buy, subscription_order=sub)

    if method in {METHOD_CLICK, METHOD_PAYME}:
        charge_currency = "UZS"
        charge_amount = Decimal(int(amount_uzs.to_integral_value(rounding=ROUND_CEILING)))
    elif method == METHOD_WHOP_CARD:
        charge_currency = "USD"
        charge_amount = _uzs_to_usd(amount_uzs, usd_uzs)
    else:
        charge_currency = "RUB"
        charge_amount = _uzs_to_rub(amount_uzs, usd_uzs, usd_rub)

    payment = Payment.objects.create(
        order=buy,
        subscription_order=sub,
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
        },
    )

    description = f"StarPay #{number}"

    try:
        if method in {METHOD_CLICK, METHOD_PAYME}:
            from .providers import inpay

            result = inpay.create_payment(
                amount_uzs=int(charge_amount),
                payment_method="click" if method == METHOD_CLICK else "payme",
                callback_url=_callback_url("/api/webhooks/inpay/"),
                description=description,
                order_id=str(payment.id),
            )
        elif method == METHOD_WHOP_CARD:
            from .providers import whop

            result = whop.create_checkout(
                amount_usd=charge_amount,
                metadata={
                    "payment_id": str(payment.id),
                    "order_id": target_id,
                    "kind": kind,
                },
                redirect_url=_redirect_after_pay(kind=kind, order_id=target_id),
            )
        else:
            from .providers import prime

            result = prime.init_payment(
                sum_rub=charge_amount,
                inner_id=str(payment.id),
                email=_synthetic_email(user),
                comment=description,
                pay_way="1",
            )
    except Exception:
        payment.delete()
        _restore_card_tg_payment(order=buy, subscription_order=sub, config=cfg)
        raise

    pay_url = str(result.get("pay_url") or "")
    provider_ref = str(result.get("provider_ref") or "")[:128]
    payment.checkout_url = pay_url[:1024]
    payment.provider_ref = provider_ref
    payment.metadata = {
        **(payment.metadata or {}),
        "provider_create": result.get("raw") or {},
    }
    payment.save(update_fields=["checkout_url", "provider_ref", "metadata", "updated_at"])
    return {"pay_url": pay_url, "payment_id": str(payment.id)}


def _restore_card_tg_payment(*, order: BuyOrder | None, subscription_order: SubscriptionOrder | None, config) -> None:
    """Re-create P2P card payment if external checkout creation failed."""
    from .services import (
        _assign_unique_amount_to_pay,
        _create_pending_payment,
        _pick_active_card,
    )

    if order is not None:
        _create_pending_payment(
            order=order,
            config=config,
            idempotency_key=f"pay-restore:{order.id}:{secrets.token_hex(6)}",
        )
        return
    if subscription_order is None:
        return
    card = _pick_active_card()
    base_uzs = int(Decimal(subscription_order.amount_fiat).to_integral_value(rounding=ROUND_CEILING))
    amount_to_pay, payment_id = _assign_unique_amount_to_pay(base_uzs=base_uzs)
    Payment.objects.create(
        order=None,
        subscription_order=subscription_order,
        provider=Payment.PROVIDER_CARD_TG,
        status=Payment.STATUS_PENDING,
        fiat_currency="UZS",
        amount_fiat=subscription_order.amount_fiat,
        amount_to_pay=amount_to_pay,
        payment_id=payment_id,
        card=card,
        expires_at=None,
        idempotency_key=f"subpay-restore:{subscription_order.id}:{secrets.token_hex(6)}",
    )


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
    """Idempotent settle for external providers → same paid/fulfill path as HUMO."""
    from .services import _mark_order_paid
    from .subscriptions import _mark_subscription_paid
    from .tasks import fulfill_buy_order
    from .webhook_security import amounts_match

    payment = (
        Payment.objects.select_for_update(of=("self",))
        .select_related("order", "subscription_order", "order__asset", "subscription_order__plan")
        .filter(id=payment.id)
        .first()
    )
    if not payment:
        raise ClientError("PAYMENT_NOT_FOUND", "Payment not found", 404)

    if payment.status == Payment.STATUS_SUCCEEDED:
        return payment
    if payment.status != Payment.STATUS_PENDING:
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
                    "Reconcile manually."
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
        fulfill_buy_order.delay(str(order.id))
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
        _mark_subscription_paid(order=order, payment=payment, provider_ref=ref, metadata=metadata)
    else:
        raise ClientError("PAYMENT_NOT_FOUND", "Payment target missing", 404)

    payment.refresh_from_db()
    return payment
