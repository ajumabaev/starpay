"""Antifraud: frozen status, block holes, risk hold, client masking."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from apps.core.balance_topup import complete_balance_topup_from_payment
from apps.core.exceptions import ClientError
from apps.core.models import (
    Asset,
    BuyOrder,
    CryptoOperation,
    Payment,
    PaymentCard,
    RewardBalance,
    RewardLedgerEntry,
    User,
)
from apps.core.rewards import REWARD_ASSET, apply_reward_ledger_entry, create_reward_withdraw
from apps.core.risk.freeze import (
    admin_freeze_order,
    can_freeze_order,
    client_order_status,
    mark_order_frozen,
)
from apps.core.risk.gates import after_buy_order_paid, should_credit_balance_topup
from apps.core.services import (
    _mark_order_failed,
    serialize_order,
    get_or_create_app_config,
)


@override_settings(DEBUG=True)
class AntifraudRiskTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="tg_risk",
            telegram_id=930001,
            telegram_username="riskuser",
        )
        self.user.date_joined = timezone.now() - timedelta(minutes=10)
        self.user.save(update_fields=["date_joined"])
        self.asset = Asset.objects.create(
            symbol="STARS",
            name="Stars",
            chain="telegram",
            is_enabled=True,
            min_buy_amount=Decimal("50"),
            max_buy_amount=Decimal("10000"),
            metadata={"product_type": "stars", "provider": "fragment"},
        )
        self.card = PaymentCard.objects.create(
            number="8600123412343333", first_name="A", last_name="B"
        )
        cfg = get_or_create_app_config()
        cfg.buy_uzs_enabled = True
        cfg.reward_withdraw_enabled = True
        cfg.risk_engine_enabled = True
        cfg.risk_hold_amount_uzs = Decimal("500000")
        cfg.risk_new_account_hours = 24
        cfg.usd_uzs_rate = Decimal("12500")
        cfg.save()

    def _order(self, *, amount_fiat: Decimal = Decimal("600000"), number: int = 99101) -> BuyOrder:
        return BuyOrder.objects.create(
            user=self.user,
            asset=self.asset,
            number=number,
            status=BuyOrder.STATUS_PENDING_PAYMENT,
            amount_crypto=Decimal("100"),
            recipient="riskuser",
            destination_address="riskuser",
            fiat_currency="UZS",
            amount_fiat=amount_fiat,
            amount_usdt_cost=Decimal("5"),
            amount_usdt_charged=Decimal("6"),
            margin_percent=3,
            idempotency_key=f"risk-order-{number}",
        )

    def test_blocked_user_late_pay_freezes_no_fulfill(self):
        order = self._order(amount_fiat=Decimal("15000"), number=99102)
        order.status = BuyOrder.STATUS_PAID
        order.paid_at = timezone.now()
        order.save(update_fields=["status", "paid_at", "updated_at"])
        self.user.is_blocked = True
        self.user.save(update_fields=["is_blocked"])

        with patch("apps.core.tasks.fulfill_buy_order.delay") as fulfill:
            result = after_buy_order_paid(order)
        self.assertTrue(result.get("frozen"))
        fulfill.assert_not_called()
        order.refresh_from_db()
        self.assertEqual(order.status, BuyOrder.STATUS_FROZEN)
        self.assertEqual(order.freeze_code, "USER_BLOCKED")

    def test_large_amount_new_user_holds(self):
        order = self._order(amount_fiat=Decimal("3000000"), number=99103)
        order.status = BuyOrder.STATUS_PAID
        order.save(update_fields=["status", "updated_at"])

        with patch("apps.core.tasks.fulfill_buy_order.delay") as fulfill:
            result = after_buy_order_paid(order)
        self.assertTrue(result.get("frozen"))
        fulfill.assert_not_called()
        order.refresh_from_db()
        self.assertEqual(order.status, BuyOrder.STATUS_FROZEN)

    def test_client_serialize_masks_frozen(self):
        order = self._order(amount_fiat=Decimal("15000"), number=99104)
        order.status = BuyOrder.STATUS_PAID
        order.save(update_fields=["status"])
        mark_order_frozen(
            order,
            code="RISK_HOLD",
            reason="test hold",
            source="risk_engine",
            alert=False,
        )
        payload = serialize_order(order)
        self.assertEqual(payload["status"], "fulfilling")
        self.assertEqual(payload["failure_code"], "")
        self.assertNotIn("freeze_reason", payload)
        self.assertEqual(client_order_status(order), "fulfilling")

    def test_treasury_error_goes_frozen(self):
        order = self._order(amount_fiat=Decimal("15000"), number=99105)
        order.status = BuyOrder.STATUS_FULFILLING
        order.save(update_fields=["status"])
        with patch("apps.core.ops_alerts.enqueue_order_frozen_alert"):
            _mark_order_failed(order, code="INSUFFICIENT_TREASURY", reason="no funds")
        order.refresh_from_db()
        self.assertEqual(order.status, BuyOrder.STATUS_FROZEN)
        self.assertEqual(order.freeze_code, "INSUFFICIENT_TREASURY")
        payload = serialize_order(order)
        self.assertEqual(payload["status"], "fulfilling")

    def test_cannot_freeze_completed(self):
        order = self._order(amount_fiat=Decimal("15000"), number=99106)
        order.status = BuyOrder.STATUS_COMPLETED
        order.save(update_fields=["status"])
        self.assertFalse(can_freeze_order(order))
        with self.assertRaises(ClientError) as ctx:
            admin_freeze_order(order_id=str(order.id))
        self.assertEqual(ctx.exception.code, "ORDER_NOT_FREEZABLE")

    def test_topup_risk_hold_no_credit(self):
        apply_reward_ledger_entry(
            user=self.user,
            entry_type=RewardLedgerEntry.CREDIT,
            amount=Decimal("10"),
            reason=RewardLedgerEntry.REASON_ADMIN_ADJUST,
            idempotency_key="risk-seed-bal",
        )
        op = CryptoOperation.objects.create(
            user=self.user,
            number=77001,
            op_type=CryptoOperation.OP_BALANCE_TOPUP,
            status=CryptoOperation.STATUS_PENDING,
            asset_symbol=REWARD_ASSET,
            amount=Decimal("500"),
            idempotency_key="risk-topup-1",
            metadata={"amount_fiat": "3000000", "quantity": 500},
        )
        payment = Payment.objects.create(
            crypto_operation=op,
            provider=Payment.PROVIDER_CARD_TG,
            status=Payment.STATUS_PENDING,
            fiat_currency="UZS",
            amount_fiat=Decimal("3000000"),
            amount_to_pay=Decimal("3000000"),
            card=self.card,
            idempotency_key="risk-topup-pay-1",
        )
        with patch("apps.core.ops_alerts.enqueue_ops_alert"):
            complete_balance_topup_from_payment(
                op=op,
                payment=payment,
                provider_ref="humo:1",
            )
        op.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.STATUS_SUCCEEDED)
        self.assertEqual(op.status, CryptoOperation.STATUS_FROZEN)
        bal = RewardBalance.objects.get(user=self.user, asset_symbol=REWARD_ASSET)
        self.assertEqual(bal.available, Decimal("10"))

    @patch("apps.core.rewards.effective_reward_withdraw_min", return_value=Decimal("50"))
    @patch("apps.core.rewards.effective_reward_withdraw_max", return_value=Decimal("10000"))
    def test_withdraw_high_risk_creates_then_execution_holds(self, _max, _min):
        apply_reward_ledger_entry(
            user=self.user,
            entry_type=RewardLedgerEntry.CREDIT,
            amount=Decimal("200"),
            reason=RewardLedgerEntry.REASON_ADMIN_ADJUST,
            idempotency_key="risk-wd-credit",
        )
        from apps.core.risk.engine import get_or_create_risk_profile
        from apps.core.risk.gates import gate_withdraw_execution

        profile = get_or_create_risk_profile(self.user)
        profile.manual_override_level = "HIGH"
        profile.risk_level = "HIGH"
        profile.save(update_fields=["manual_override_level", "risk_level", "updated_at"])

        # Create must succeed (soft-hold); money leaves only if execution allows.
        op = create_reward_withdraw(
            user=self.user,
            amount=Decimal("50"),
            destination_address="riskuser",
            idempotency_key="risk-wd-1",
        )
        self.assertEqual(op.status, CryptoOperation.STATUS_PENDING)
        self.assertTrue((op.metadata or {}).get("risk_hold_inherited"))
        with patch("apps.core.ops_alerts.enqueue_ops_alert"):
            allowed = gate_withdraw_execution(op)
        self.assertFalse(allowed)
        op.refresh_from_db()
        self.assertEqual(op.status, CryptoOperation.STATUS_FROZEN)

    def test_reward_balance_frozen_blocks_topup_credit(self):
        self.user.reward_balance_frozen = True
        self.user.save(update_fields=["reward_balance_frozen"])
        op = CryptoOperation.objects.create(
            user=self.user,
            number=77002,
            op_type=CryptoOperation.OP_BALANCE_TOPUP,
            status=CryptoOperation.STATUS_PENDING,
            asset_symbol=REWARD_ASSET,
            amount=Decimal("50"),
            idempotency_key="risk-topup-frozen-bal",
            metadata={"amount_fiat": "10000"},
        )
        payment = Payment.objects.create(
            crypto_operation=op,
            provider=Payment.PROVIDER_CARD_TG,
            status=Payment.STATUS_SUCCEEDED,
            fiat_currency="UZS",
            amount_fiat=Decimal("10000"),
            amount_to_pay=Decimal("10000"),
            card=self.card,
            idempotency_key="risk-topup-pay-2",
        )
        allow, _ = should_credit_balance_topup(op=op, payment=payment)
        self.assertFalse(allow)
        op.refresh_from_db()
        self.assertEqual(op.status, CryptoOperation.STATUS_FROZEN)

    def test_risk_freeze_sets_account_hold_and_blocks_second_order(self):
        from apps.core.risk.engine import get_or_create_risk_profile
        from apps.core.risk.freeze import user_has_risk_hold

        order = self._order(amount_fiat=Decimal("15000"), number=99110)
        order.status = BuyOrder.STATUS_PAID
        order.save(update_fields=["status", "updated_at"])
        with patch("apps.core.ops_alerts.enqueue_order_frozen_alert"):
            mark_order_frozen(
                order,
                code="RISK_HOLD",
                reason="test risk",
                source="risk_engine",
                alert=False,
            )
        self.assertTrue(user_has_risk_hold(self.user))
        profile = get_or_create_risk_profile(self.user)
        self.assertTrue(profile.risk_hold_active)

        second = self._order(amount_fiat=Decimal("10000"), number=99111)
        second.status = BuyOrder.STATUS_PAID
        second.metadata = {"risk_hold_inherited": True}
        second.save(update_fields=["status", "metadata", "updated_at"])
        with patch("apps.core.tasks.fulfill_buy_order.delay") as fulfill:
            with patch("apps.core.ops_alerts.enqueue_order_frozen_alert"):
                result = after_buy_order_paid(second)
        self.assertTrue(result.get("frozen"))
        fulfill.assert_not_called()
        second.refresh_from_db()
        self.assertEqual(second.status, BuyOrder.STATUS_FROZEN)
        self.assertEqual(second.freeze_source, "risk_engine")

    def test_system_treasury_freeze_does_not_set_account_hold(self):
        from apps.core.risk.freeze import user_has_risk_hold

        order = self._order(amount_fiat=Decimal("15000"), number=99112)
        order.status = BuyOrder.STATUS_FULFILLING
        order.save(update_fields=["status"])
        with patch("apps.core.ops_alerts.enqueue_order_frozen_alert"):
            _mark_order_failed(order, code="INSUFFICIENT_TREASURY", reason="no funds")
        order.refresh_from_db()
        self.assertEqual(order.status, BuyOrder.STATUS_FROZEN)
        self.assertEqual(order.freeze_source, "system")
        self.assertFalse(user_has_risk_hold(self.user))

        small = self._order(amount_fiat=Decimal("12000"), number=99113)
        small.status = BuyOrder.STATUS_PAID
        small.metadata = {"risk_admin_approved": True}
        small.save(update_fields=["status", "metadata", "updated_at"])
        with patch("apps.core.tasks.fulfill_buy_order.delay") as fulfill:
            result = after_buy_order_paid(small)
        self.assertTrue(result.get("queued"))
        fulfill.assert_called_once()

    def test_action_snapshot_persist_and_attach(self):
        from apps.core.models import ActionSnapshot
        from apps.core.risk.fingerprint import (
            KIND_CREATE_ORDER,
            attach_to_metadata,
            persist_action_snapshot,
        )

        order = self._order(amount_fiat=Decimal("15000"), number=99120)
        snap = {"device_id": "dev-abc", "client_ip": "1.2.3.4", "user_agent": "test"}
        attach_to_metadata(order, snap)
        persist_action_snapshot(
            user=self.user, kind=KIND_CREATE_ORDER, snapshot=snap, subject=order
        )
        order.refresh_from_db()
        self.assertIn("client_snapshot", order.metadata)
        self.assertEqual(order.metadata["client_snapshot"]["device_id"], "dev-abc")
        self.assertTrue(
            ActionSnapshot.objects.filter(
                user=self.user, kind="create_order", device_id="dev-abc"
            ).exists()
        )

    def test_client_serialize_risk_review_no_freeze_leak(self):
        from apps.core.risk.freeze import activate_account_risk_hold

        order = self._order(amount_fiat=Decimal("15000"), number=99121)
        order.metadata = {"risk_hold_inherited": True}
        order.save(update_fields=["metadata"])
        activate_account_risk_hold(self.user, code="RISK_HOLD", reason="test", order=order)
        payload = serialize_order(order)
        self.assertTrue(payload.get("risk_review"))
        self.assertNotIn("freeze_reason", payload)
        self.assertNotIn("freeze_code", payload)
        self.assertNotIn("risk_score", payload)
