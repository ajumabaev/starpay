"""manual_fulfill_only blocks every system fulfill path; Mark complete still works."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from apps.core.exceptions import ClientError
from apps.core.models import Asset, BuyOrder, User
from apps.core.risk.freeze import FREEZE_SOURCE_SYSTEM, admin_unfreeze_order_and_process, mark_order_frozen
from apps.core.risk.gates import after_buy_order_paid
from apps.core.services import (
    _fulfill_prepare,
    admin_process_order,
    fulfill_order,
    retry_safe_treasury_frozen_orders,
)
from apps.core.tasks import fulfill_buy_order, retry_stale_fulfillments


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)
class ManualFulfillOnlyTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="tg_manual",
            telegram_id=940001,
            telegram_username="manualuser",
        )
        self.asset = Asset.objects.create(
            symbol="STARS",
            name="Stars",
            chain="telegram",
            is_enabled=True,
            metadata={"product_type": "stars", "provider": "fragment"},
        )
        self.order = BuyOrder.objects.create(
            user=self.user,
            asset=self.asset,
            number=99201,
            status=BuyOrder.STATUS_PAID,
            amount_crypto=Decimal("50"),
            recipient="manualuser",
            destination_address="manualuser",
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_usdt_cost=Decimal("5"),
            amount_usdt_charged=Decimal("5.5"),
            margin_percent=3,
            idempotency_key="manual-fulfill-1",
            paid_at=timezone.now(),
            manual_fulfill_only=True,
        )

    @patch("apps.core.tasks.fulfill_buy_order.delay")
    def test_after_paid_does_not_enqueue(self, delay):
        result = after_buy_order_paid(self.order)
        self.assertFalse(result.get("queued"))
        self.assertEqual(result.get("reason"), "manual_fulfill_only")
        delay.assert_not_called()

    def test_admin_process_blocked(self):
        with self.assertRaises(ClientError) as ctx:
            admin_process_order(order_id=str(self.order.id))
        self.assertEqual(ctx.exception.code, "ORDER_MANUAL_FULFILL_ONLY")

    def test_unfreeze_and_process_blocked(self):
        mark_order_frozen(
            self.order,
            code="TREASURY_NOT_FUNDED",
            reason="test",
            source=FREEZE_SOURCE_SYSTEM,
        )
        with self.assertRaises(ClientError) as ctx:
            admin_unfreeze_order_and_process(order_id=str(self.order.id))
        self.assertEqual(ctx.exception.code, "ORDER_MANUAL_FULFILL_ONLY")

    def test_fulfill_prepare_skips(self):
        out = _fulfill_prepare(str(self.order.id))
        self.assertFalse(out.get("ok"))
        self.assertEqual(out.get("error"), "manual_fulfill_only")

    def test_fulfill_order_skips_early(self):
        out = fulfill_order(str(self.order.id))
        self.assertFalse(out.get("ok"))
        self.assertEqual(out.get("error"), "manual_fulfill_only")
        self.assertTrue(out.get("skipped"))

    def test_celery_task_skips(self):
        out = fulfill_buy_order(str(self.order.id))
        self.assertFalse(out.get("ok"))
        self.assertEqual(out.get("error"), "manual_fulfill_only")

    @patch("apps.core.tasks.fulfill_buy_order.delay")
    def test_treasury_retry_skips(self, delay):
        self.order.status = BuyOrder.STATUS_FROZEN
        self.order.freeze_code = "TREASURY_NOT_FUNDED"
        self.order.freeze_source = FREEZE_SOURCE_SYSTEM
        self.order.save(
            update_fields=["status", "freeze_code", "freeze_source", "updated_at"]
        )
        out = retry_safe_treasury_frozen_orders()
        self.assertEqual(out.get("queued"), 0)
        delay.assert_not_called()

    @patch("apps.core.tasks.fulfill_buy_order.delay")
    def test_stale_requeue_skips(self, delay):
        BuyOrder.objects.filter(pk=self.order.pk).update(
            updated_at=timezone.now() - timedelta(minutes=10)
        )
        retry_stale_fulfillments()
        delay.assert_not_called()
