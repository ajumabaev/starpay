"""Balance top-up (UZS card → RewardBalance STARS) tests."""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone
from datetime import timedelta

from apps.core.balance_topup import (
    cancel_balance_topup,
    complete_balance_topup_from_payment,
    create_balance_topup,
    get_user_pending_balance_topup,
    quote_balance_topup,
)
from apps.core.models import (
    Asset,
    CryptoOperation,
    Payment,
    PaymentCard,
    RewardBalance,
    RewardLedgerEntry,
    User,
)
from apps.core.services import confirm_card_payment_match, get_or_create_app_config


@override_settings(CELERY_TASK_ALWAYS_EAGER=True)
class BalanceTopupTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="tg_topup",
            telegram_id=910001,
            telegram_username="topup_user",
        )
        Asset.objects.update_or_create(
            symbol="STARS",
            defaults={
                "name": "Telegram Stars",
                "is_enabled": True,
                "min_buy_amount": Decimal("50"),
                "max_buy_amount": Decimal("3000"),
            },
        )
        PaymentCard.objects.create(number="8600123412349999", first_name="A", last_name="B")
        cfg = get_or_create_app_config()
        cfg.buy_uzs_enabled = True
        cfg.buy_price_fixed_stars = True
        cfg.stars_uzs_per_star = Decimal("250")
        cfg.stars_usd_per_star = Decimal("0.02")
        cfg.usd_uzs_rate = Decimal("12500")
        cfg.save()

    @patch("apps.core.fragment_client.get_stars_usd_price", return_value=Decimal("1.00"))
    def test_quote_fixed_uzs(self, _mock_price):
        q = quote_balance_topup(quantity=50)
        self.assertEqual(q["quantity"], 50)
        self.assertEqual(q["amount_fiat"], "12500.00")
        self.assertEqual(q["fiat_currency"], "UZS")

    @patch("apps.core.fragment_client.get_stars_usd_price", return_value=Decimal("1.00"))
    def test_create_and_complete_credits_balance(self, _mock_price):
        op = create_balance_topup(user=self.user, quantity=50, idempotency_key="bt-1")
        self.assertEqual(op.op_type, CryptoOperation.OP_BALANCE_TOPUP)
        self.assertEqual(op.status, CryptoOperation.STATUS_PENDING)
        payment = op.payments.get()
        self.assertEqual(payment.status, Payment.STATUS_PENDING)
        self.assertEqual(payment.amount_fiat, Decimal("12500.00"))

        matched = confirm_card_payment_match(
            amount=payment.amount_to_pay,
            card_last4=payment.card.last4,
            telegram_message_id=4242,
        )
        self.assertIsNotNone(matched)
        op.refresh_from_db()
        self.assertEqual(op.status, CryptoOperation.STATUS_COMPLETED)
        bal = RewardBalance.objects.get(user=self.user, asset_symbol="STARS")
        self.assertEqual(bal.available, Decimal("50"))
        entry = RewardLedgerEntry.objects.get(idempotency_key=f"balance_topup:{op.id}")
        self.assertEqual(entry.reason, RewardLedgerEntry.REASON_BALANCE_TOPUP)
        self.assertEqual(entry.entry_type, RewardLedgerEntry.CREDIT)

        # Idempotent re-complete
        complete_balance_topup_from_payment(
            op=op,
            payment=payment,
            provider_ref="again",
        )
        bal.refresh_from_db()
        self.assertEqual(bal.available, Decimal("50"))
        self.assertEqual(
            RewardLedgerEntry.objects.filter(reason=RewardLedgerEntry.REASON_BALANCE_TOPUP).count(),
            1,
        )

    @patch("apps.core.fragment_client.get_stars_usd_price", return_value=Decimal("1.00"))
    def test_pending_topup_expires_on_read(self, _mock_price):
        op = create_balance_topup(user=self.user, quantity=50, idempotency_key="bt-expire")
        payment = op.payments.get()
        payment.expires_at = timezone.now() - timedelta(minutes=1)
        payment.save(update_fields=["expires_at", "updated_at"])

        from apps.core.balance_topup import get_user_pending_balance_topup, serialize_balance_topup

        self.assertIsNone(get_user_pending_balance_topup(user=self.user))
        op.refresh_from_db()
        self.assertEqual(op.status, CryptoOperation.STATUS_CANCELLED)
        payload = serialize_balance_topup(op)
        self.assertFalse(payload["can_pay"])
        self.assertEqual(payload["status"], CryptoOperation.STATUS_CANCELLED)

    @patch("apps.core.fragment_client.get_stars_usd_price", return_value=Decimal("1.00"))
    def test_pending_topup_and_cancel(self, _mock_price):
        op = create_balance_topup(user=self.user, quantity=50, idempotency_key="bt-cancel")
        pending = get_user_pending_balance_topup(user=self.user)
        self.assertIsNotNone(pending)
        self.assertEqual(pending.id, op.id)

        cancelled = cancel_balance_topup(user=self.user, operation_id=str(op.id))
        self.assertEqual(cancelled.status, CryptoOperation.STATUS_CANCELLED)
        payment = op.payments.get()
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.STATUS_CANCELLED)
        self.assertIsNone(get_user_pending_balance_topup(user=self.user))

    @patch("apps.core.fragment_client.get_stars_usd_price", return_value=Decimal("1.00"))
    def test_admin_cancel_topup_no_stars_mint(self, _mock_price):
        from apps.core.balance_topup import admin_cancel_balance_topup
        from apps.core.exceptions import ClientError
        from apps.core.rewards import admin_cancel_crypto_operation

        op = create_balance_topup(user=self.user, quantity=50, idempotency_key="bt-admin-cancel")
        Payment.objects.create(
            crypto_operation=op,
            provider=Payment.PROVIDER_INPAY_CLICK,
            status=Payment.STATUS_PENDING,
            fiat_currency="UZS",
            amount_fiat=Decimal("10000"),
            amount_to_pay=Decimal("10500"),
            checkout_url="https://inpay.uz/pay/topup-click",
            provider_ref="topup-click-ref",
            idempotency_key="bt-admin-click",
        )
        with self.assertRaises(ClientError) as ctx:
            admin_cancel_crypto_operation(operation_id=str(op.id))
        self.assertEqual(ctx.exception.code, "CRYPTO_OP_NOT_CANCELLABLE")

        bal_before = RewardBalance.objects.filter(user=self.user).first()
        before = bal_before.available if bal_before else Decimal("0")
        admin_cancel_balance_topup(operation_id=str(op.id))
        op.refresh_from_db()
        self.assertEqual(op.status, CryptoOperation.STATUS_CANCELLED)
        self.assertEqual(
            op.payments.filter(status=Payment.STATUS_CANCELLED).count(),
            2,
        )
        click = op.payments.get(provider=Payment.PROVIDER_INPAY_CLICK)
        self.assertTrue((click.metadata or {}).get("locally_superseded"))
        bal_after = RewardBalance.objects.filter(user=self.user).first()
        after = bal_after.available if bal_after else Decimal("0")
        self.assertEqual(before, after)
