"""Guards: one checkout settles once; product is not purchased twice."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from apps.core.exceptions import ClientError
from apps.core.models import (
    Asset,
    BuyOrder,
    OnChainTransfer,
    Payment,
    PaymentCard,
    User,
)
from apps.core.services import (
    _fulfill_prepare,
    _mark_order_paid,
    confirm_card_payment_match,
    get_or_create_app_config,
)


class DoubleSettleGuardsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="tg_dbl",
            telegram_id=920001,
            telegram_username="dbluser",
        )
        self.asset = Asset.objects.create(
            symbol="STARS",
            name="Stars",
            chain="telegram",
            is_enabled=True,
            metadata={"product_type": "stars", "provider": "fragment"},
        )
        self.card = PaymentCard.objects.create(
            number="8600123412342222", first_name="A", last_name="B"
        )
        cfg = get_or_create_app_config()
        cfg.buy_uzs_enabled = True
        cfg.usd_uzs_rate = Decimal("12500")
        cfg.save()
        self.order = BuyOrder.objects.create(
            user=self.user,
            asset=self.asset,
            number=99001,
            status=BuyOrder.STATUS_PENDING_PAYMENT,
            amount_crypto=Decimal("50"),
            recipient="dbluser",
            destination_address="dbluser",
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_usdt_cost=Decimal("1"),
            amount_usdt_charged=Decimal("1.2"),
            margin_percent=3,
            idempotency_key="dbl-order-1",
        )

    def _pending_p2p(self, *, amount: Decimal = Decimal("15000"), key: str = "p2p") -> Payment:
        return Payment.objects.create(
            order=self.order,
            provider=Payment.PROVIDER_CARD_TG,
            status=Payment.STATUS_PENDING,
            fiat_currency="UZS",
            amount_fiat=amount,
            amount_to_pay=amount,
            card=self.card,
            idempotency_key=key,
        )

    def test_mark_order_paid_rejects_when_order_already_paid(self):
        p1 = self._pending_p2p(amount=Decimal("15000.00"), key="p1")
        p2 = self._pending_p2p(amount=Decimal("15001.00"), key="p2")
        _mark_order_paid(order=self.order, payment=p1, provider_ref="first")
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, BuyOrder.STATUS_PAID)
        p2.refresh_from_db()
        self.assertEqual(p2.status, Payment.STATUS_CANCELLED)

        p2.status = Payment.STATUS_PENDING
        p2.save(update_fields=["status"])
        with self.assertRaises(ClientError) as ctx:
            _mark_order_paid(order=self.order, payment=p2, provider_ref="second")
        self.assertEqual(ctx.exception.code, "ORDER_NOT_PAYABLE")
        p2.refresh_from_db()
        self.assertEqual(p2.status, Payment.STATUS_PENDING)

    @patch("apps.core.ops_alerts.enqueue_ops_loss_alert")
    @patch("apps.core.ops_alerts.enqueue_ops_alert")
    def test_humo_does_not_match_after_order_already_paid(self, _ops, _loss):
        click = Payment.objects.create(
            order=self.order,
            provider=Payment.PROVIDER_INPAY_CLICK,
            status=Payment.STATUS_PENDING,
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_to_pay=Decimal("15750"),
            idempotency_key="click-first",
        )
        p2p = self._pending_p2p(amount=Decimal("15751"), key="humo-sib")
        _mark_order_paid(order=self.order, payment=click, provider_ref="click-ref")
        p2p.refresh_from_db()
        self.assertEqual(p2p.status, Payment.STATUS_CANCELLED)

        # Simulate leftover pending row after another method already paid.
        p2p.status = Payment.STATUS_PENDING
        p2p.amount_to_pay = Decimal("15750")
        p2p.save(update_fields=["status", "amount_to_pay"])

        matched = confirm_card_payment_match(
            amount=Decimal("15750"),
            card_last4=self.card.last4,
            telegram_message_id=777001,
        )
        self.assertIsNone(matched)
        p2p.refresh_from_db()
        self.assertEqual(p2p.status, Payment.STATUS_PENDING)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, BuyOrder.STATUS_PAID)
    @patch("apps.core.tasks.fulfill_buy_order.delay")
    @patch("apps.core.ops_alerts.enqueue_ops_loss_alert")
    def test_provider_second_payment_refused_after_order_paid(self, alert, _fulfill):
        from apps.core.checkout import confirm_provider_payment

        first = Payment.objects.create(
            order=self.order,
            provider=Payment.PROVIDER_INPAY_CLICK,
            status=Payment.STATUS_PENDING,
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_to_pay=Decimal("15750"),
            provider_ref="first-ref",
            idempotency_key="prov-1",
        )
        second = Payment.objects.create(
            order=self.order,
            provider=Payment.PROVIDER_INPAY_PAYME,
            status=Payment.STATUS_PENDING,
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_to_pay=Decimal("15750"),
            provider_ref="second-ref",
            idempotency_key="prov-2",
        )
        confirm_provider_payment(
            payment=first,
            provider_ref="first-ref",
            expected_amount=15750,
            expected_currency="UZS",
            allowed_providers={Payment.PROVIDER_INPAY_CLICK, Payment.PROVIDER_INPAY_PAYME},
        )
        self.order.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(self.order.status, BuyOrder.STATUS_PAID)
        self.assertEqual(second.status, Payment.STATUS_CANCELLED)

        second.status = Payment.STATUS_PENDING
        second.save(update_fields=["status"])
        with self.assertRaises(ClientError) as ctx:
            confirm_provider_payment(
                payment=second,
                provider_ref="second-ref",
                expected_amount=15750,
                expected_currency="UZS",
                allowed_providers={Payment.PROVIDER_INPAY_CLICK, Payment.PROVIDER_INPAY_PAYME},
            )
        self.assertEqual(ctx.exception.code, "ORDER_NOT_PAYABLE")
        second.refresh_from_db()
        self.assertEqual(second.status, Payment.STATUS_PENDING)

    @patch("apps.core.services.fragment_client.is_configured", return_value=True)
    @patch("apps.core.services.execution_enabled", return_value=True)
    @patch("apps.core.ops_alerts.enqueue_ops_loss_alert")
    @patch(
        "apps.core.services.fragment_client.payment_methods_to_try",
        return_value=["usdt_ton"],
    )
    @patch(
        "apps.core.services.fragment_client.get_wallet_balances",
        return_value={"balance_usdt": Decimal("20"), "balance_ton": Decimal("1")},
    )
    def test_fulfill_prepare_blocks_invoked_empty_claim(
        self, _bal, _methods, alert, _exec, _frag
    ):
        self.order.status = BuyOrder.STATUS_PAID
        self.order.paid_at = timezone.now()
        self.order.save(update_fields=["status", "paid_at", "updated_at"])
        OnChainTransfer.objects.create(
            order=self.order,
            kind=OnChainTransfer.KIND_PAYOUT,
            status=OnChainTransfer.STATUS_SUBMITTED,
            asset_symbol="STARS",
            amount=self.order.amount_crypto,
            from_address="fragment:wallet",
            to_address="dbluser",
            tx_hash="",
            idempotency_key=f"payout:{self.order.id}",
            metadata={"claim": True, "fragment_invoke_started": True},
        )
        first = _fulfill_prepare(str(self.order.id))
        self.assertFalse(first.get("ok"))
        self.assertEqual(first.get("error"), "fulfill_claim_no_hash")
        second = _fulfill_prepare(str(self.order.id))
        self.assertEqual(second.get("error"), "fulfill_claim_no_hash")
        kinds = [c.kwargs.get("kind", "") for c in alert.call_args_list]
        self.assertTrue(any(str(k).startswith("fulfill_claim_no_hash:") for k in kinds))

    @patch("apps.core.tasks.fulfill_buy_order.delay")
    def test_stale_retry_skips_invoked_claim_without_hash(self, delay):
        from apps.core.tasks import retry_stale_fulfillments

        self.order.status = BuyOrder.STATUS_FULFILLING
        self.order.updated_at = timezone.now() - timedelta(hours=2)
        self.order.save(update_fields=["status", "updated_at"])
        OnChainTransfer.objects.create(
            order=self.order,
            kind=OnChainTransfer.KIND_PAYOUT,
            status=OnChainTransfer.STATUS_SUBMITTED,
            asset_symbol="STARS",
            amount=self.order.amount_crypto,
            from_address="fragment:wallet",
            to_address="dbluser",
            tx_hash="",
            idempotency_key=f"payout:{self.order.id}",
            metadata={"claim": True, "fragment_invoke_started": True},
        )
        with patch("apps.core.ops_alerts.enqueue_ops_loss_alert"):
            out = retry_stale_fulfillments()
        self.assertEqual(out["queued"], 0)
        delay.assert_not_called()
