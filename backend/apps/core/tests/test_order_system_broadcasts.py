from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from apps.core.models import Asset, BuyOrder, User
from apps.core.order_system_broadcasts import (
    CANCEL_REASON_TTL,
    META_COMPLETED_NOTICE_SENT,
    META_UNPAID_REMINDER_SENT,
    SYSTEM_AUTO_CANCEL,
    SYSTEM_ORDER_COMPLETED,
    SYSTEM_UNPAID_REMINDER,
    is_order_completed_notice_eligible,
    is_order_unpaid_reminder_eligible,
    is_ttl_auto_cancel_notice_eligible,
    process_pending_order_payment_reminders,
    send_auto_cancelled_order_notice,
    send_completed_order_notice,
)
from apps.core.services import get_or_create_app_config


class OrderSystemBroadcastCopyTests(TestCase):
    def test_render_includes_order_number(self):
        text = SYSTEM_UNPAID_REMINDER.render(locale="ru", number=42)
        self.assertIn("42", text)
        self.assertIn("\n\n", text)
        text2 = SYSTEM_AUTO_CANCEL.render(locale="en", number=99)
        self.assertIn("99", text2)
        self.assertIn("\n\n", text2)
        text3 = SYSTEM_ORDER_COMPLETED.render(locale="uz", number=77)
        self.assertIn("77", text3)
        self.assertIn("\n\n", text3)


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

    def test_reminder_not_sent_when_not_pending_payment(self):
        order = BuyOrder.objects.create(
            user=self.user,
            asset=self.asset,
            number=BuyOrder.objects.count() + 5001,
            status=BuyOrder.STATUS_PAID,
            amount_crypto=100,
            amount_fiat=1000,
            amount_usdt_cost=1,
            amount_usdt_charged=1,
            idempotency_key="remind-paid-1",
            created_at=timezone.now() - timedelta(minutes=16),
        )
        self.assertFalse(is_order_unpaid_reminder_eligible(order))
        with patch(
            "apps.core.order_system_broadcasts.send_unpaid_order_reminder",
            return_value=True,
        ) as send_mock:
            process_pending_order_payment_reminders()
        send_mock.assert_not_called()

    def test_auto_cancel_notice_only_for_ttl_reason(self):
        order = BuyOrder.objects.create(
            user=self.user,
            asset=self.asset,
            number=BuyOrder.objects.count() + 5002,
            status=BuyOrder.STATUS_CANCELLED,
            amount_crypto=100,
            amount_fiat=1000,
            amount_usdt_cost=1,
            amount_usdt_charged=1,
            idempotency_key="auto-cancel-1",
            metadata={"cancel_reason": "user_cancelled"},
        )
        self.assertFalse(is_ttl_auto_cancel_notice_eligible(order))
        with patch(
            "apps.core.order_system_broadcasts._bot_send_system_message",
            return_value=True,
        ) as send_mock:
            self.assertFalse(send_auto_cancelled_order_notice(order=order))
        send_mock.assert_not_called()

        order.metadata = {"cancel_reason": CANCEL_REASON_TTL}
        order.save(update_fields=["metadata", "updated_at"])
        self.assertTrue(is_ttl_auto_cancel_notice_eligible(order))
        with patch(
            "apps.core.order_system_broadcasts._bot_send_system_message",
            return_value=True,
        ) as send_mock2:
            self.assertTrue(send_auto_cancelled_order_notice(order=order))
        send_mock2.assert_called_once()

    def test_completed_notice_sent_once_and_skips_dry_run(self):
        order = BuyOrder.objects.create(
            user=self.user,
            asset=self.asset,
            number=BuyOrder.objects.count() + 5003,
            status=BuyOrder.STATUS_COMPLETED,
            dry_run=True,
            amount_crypto=100,
            amount_fiat=1000,
            amount_usdt_cost=1,
            amount_usdt_charged=1,
            idempotency_key="completed-dry-1",
        )
        self.assertFalse(is_order_completed_notice_eligible(order))
        with patch(
            "apps.core.order_system_broadcasts._bot_send_system_message",
            return_value=True,
        ) as send_mock:
            self.assertFalse(send_completed_order_notice(order_id=str(order.id)))
        send_mock.assert_not_called()

        order.dry_run = False
        order.save(update_fields=["dry_run", "updated_at"])
        self.assertTrue(is_order_completed_notice_eligible(order))
        with patch(
            "apps.core.order_system_broadcasts._bot_send_system_message",
            return_value=True,
        ) as send_mock2:
            self.assertTrue(send_completed_order_notice(order_id=str(order.id)))
            self.assertFalse(send_completed_order_notice(order_id=str(order.id)))
        send_mock2.assert_called_once()
        order.refresh_from_db()
        self.assertTrue(order.metadata.get(META_COMPLETED_NOTICE_SENT))