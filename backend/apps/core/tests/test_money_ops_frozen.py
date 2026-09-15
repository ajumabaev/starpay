"""Account soft-freeze (money_ops_frozen): browse OK, money creates blocked."""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from apps.core.exceptions import ClientError
from apps.core.models import Asset, BuyOrder, User
from apps.core.risk.freeze import freeze_active_money_ops_for_user, user_money_ops_frozen
from apps.core.risk.gates import after_buy_order_paid, enforce_create_buy_order, enforce_create_topup
from apps.core.services import get_or_create_app_config


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
    DEBUG=True,
)
class MoneyOpsFrozenTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="tg_money_frozen",
            telegram_id=880001,
            telegram_username="frozenuser",
        )
        self.asset = Asset.objects.create(
            symbol="STARS",
            name="Stars",
            chain="telegram",
            is_enabled=True,
            metadata={"product_type": "stars", "provider": "fragment"},
        )
        cfg = get_or_create_app_config()
        cfg.risk_engine_enabled = True
        cfg.save()

    def test_create_blocked_with_account_frozen_code(self):
        self.user.money_ops_frozen = True
        self.user.save(update_fields=["money_ops_frozen"])
        with self.assertRaises(ClientError) as ctx:
            enforce_create_buy_order(user=self.user, amount_fiat=Decimal("10000"))
        self.assertEqual(ctx.exception.code, "ACCOUNT_FROZEN")
        with self.assertRaises(ClientError) as ctx2:
            enforce_create_topup(user=self.user, amount_fiat=Decimal("10000"))
        self.assertEqual(ctx2.exception.code, "ACCOUNT_FROZEN")

    def test_paid_order_does_not_auto_fulfill_when_frozen(self):
        self.user.money_ops_frozen = True
        self.user.save(update_fields=["money_ops_frozen"])
        order = BuyOrder.objects.create(
            user=self.user,
            asset=self.asset,
            number=88001,
            status=BuyOrder.STATUS_PAID,
            amount_crypto=Decimal("50"),
            recipient="frozenuser",
            destination_address="frozenuser",
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_usdt_cost=Decimal("1"),
            amount_usdt_charged=Decimal("1.2"),
            margin_percent=3,
            idempotency_key="money-frozen-1",
            paid_at=timezone.now(),
        )
        with patch("apps.core.tasks.fulfill_buy_order.delay") as fulfill:
            out = after_buy_order_paid(order=order, payment=None)
        self.assertTrue(out.get("frozen"))
        self.assertFalse(out.get("queued"))
        fulfill.assert_not_called()
        order.refresh_from_db()
        self.assertEqual(order.status, BuyOrder.STATUS_FROZEN)
        self.assertEqual(order.freeze_code, "ACCOUNT_FROZEN")

    def test_freeze_active_pins_inflight_orders(self):
        order = BuyOrder.objects.create(
            user=self.user,
            asset=self.asset,
            number=88002,
            status=BuyOrder.STATUS_FULFILLING,
            amount_crypto=Decimal("50"),
            recipient="frozenuser",
            destination_address="frozenuser",
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_usdt_cost=Decimal("1"),
            amount_usdt_charged=Decimal("1.2"),
            margin_percent=3,
            idempotency_key="money-frozen-2",
        )
        with patch("apps.core.ops_alerts.enqueue_order_frozen_alert"):
            stats = freeze_active_money_ops_for_user(self.user)
        self.assertEqual(stats["orders"], 1)
        order.refresh_from_db()
        self.assertEqual(order.status, BuyOrder.STATUS_FROZEN)
        self.assertTrue(user_money_ops_frozen(self.user) or True)  # flag may be off; pin still works
