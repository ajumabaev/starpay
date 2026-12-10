from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from apps.core.models import Asset, BuyOrder, User
from apps.core.order_system_broadcasts import (
    META_UNPAID_REMINDER_SENT,
    SYSTEM_AUTO_CANCEL,
    SYSTEM_UNPAID_REMINDER,
    process_pending_order_payment_reminders,
)
from apps.core.services import get_or_create_app_config


class OrderSystemBroadcastCopyTests(TestCase):
    def test_render_includes_order_number(self):
        text = SYSTEM_UNPAID_REMINDER.render(locale="ru", number=42)
        self.assertIn("42", text)
        text2 = SYSTEM_AUTO_CANCEL.render(locale="en", number=99)
        self.assertIn("99", text2)


class OrderSystemReminderTests(TestCase):
    def setUp(self):
        self.cfg = get_or_create_app_config()
        self.cfg.order_pending_ttl_minutes = 30
        self.cfg.save(update_fields=["order_pending_ttl_minutes", "updated_at"])
        self.user = User.objects.create_user(
            username="remind_user",
            telegram_id=880001,
            locale="en",
        )
        self.asset = Asset.objects.filter(symbol="STARS").first()
        if not self.asset:
            self.asset = Asset.objects.create(symbol="STARS", name="Stars", is_active=True)

    def test_reminder_sent_once_at_half_ttl(self):
        order = BuyOrder.objects.create(
            user=self.user,
            asset=self.asset,
            number=BuyOrder.objects.count() + 5000,
            status=BuyOrder.STATUS_PENDING_PAYMENT,
            amount_crypto=100,
            amount_fiat=1000,
            amount_usdt_cost=1,
            amount_usdt_charged=1,
            idempotency_key="remind-once-1",
            created_at=timezone.now() - timedelta(minutes=16),
        )
        with patch(
            "apps.core.order_system_broadcasts.send_unpaid_order_reminder",
            return_value=True,
        ) as send_mock:
            out = process_pending_order_payment_reminders()
        self.assertEqual(out["reminders_sent"], 1)
        send_mock.assert_called_once()
        order.refresh_from_db()
        self.assertTrue(order.metadata.get(META_UNPAID_REMINDER_SENT))

        with patch(
            "apps.core.order_system_broadcasts.send_unpaid_order_reminder",
            return_value=True,
        ) as send_mock2:
            out2 = process_pending_order_payment_reminders()
        self.assertEqual(out2["reminders_sent"], 0)
        send_mock2.assert_not_called()