"""Unit tests for order completion Telegram notifications (no live Telegram / DB for most)."""

from __future__ import annotations

from datetime import datetime, timezone as dt_timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from apps.core.order_notify import (
    _member_can_post,
    catalog_product_type,
    format_order_completed_message,
    is_order_notify_eligible,
    normalize_order_notify_chat,
    order_notify_is_ok,
    payment_method_label_ru,
    verify_order_notify_chat,
)


class OrderNotifyFormatTests(SimpleTestCase):
    def _order(self, **kwargs):
        user = SimpleNamespace(
            telegram_first_name=kwargs.pop("first_name", "Ali"),
            telegram_last_name=kwargs.pop("last_name", "Karimov"),
            telegram_username=kwargs.pop("username", "ali"),
        )
        completed = kwargs.pop(
            "completed_at",
            datetime(2026, 7, 2, 4, 47, 20, tzinfo=dt_timezone.utc),  # 09:47 Tashkent
        )
        asset = SimpleNamespace(symbol=kwargs.pop("symbol", "STARS"))
        order = SimpleNamespace(
            id="ord-1",
            number=kwargs.pop("number", 415),
            user=user,
            asset=asset,
            asset_id=1,
            amount_crypto=Decimal(str(kwargs.pop("amount_crypto", 50))),
            amount_fiat=Decimal(str(kwargs.pop("amount_fiat", "11550"))),
            fiat_currency=kwargs.pop("fiat_currency", "UZS"),
            completed_at=completed,
            metadata=kwargs.pop("metadata", {"product_type": "stars"}),
            quantity=int(kwargs.pop("quantity", kwargs.get("amount_crypto", 50))),
        )
        # quantity property simulation
        if "quantity" not in kwargs:
            order.quantity = int(order.amount_crypto)
        return order

    @patch("apps.core.order_notify.Payment.objects")
    def test_stars_message_tashkent_and_spacing(self, payment_qs):
        payment_qs.filter.return_value.order_by.return_value.first.return_value = SimpleNamespace(
            provider="card_tg"
        )
        order = self._order()
        # Fix quantity attribute used by _product_lines via order.quantity
        text = format_order_completed_message(order)
        self.assertIn("Заказ №415 🆔", text)
        self.assertIn("Покупатель: Ali Karimov", text)
        self.assertIn("Время: 02-07-2026 09:47:20", text)
        self.assertIn("Тип: Звёзды ⭐", text)
        self.assertIn("Количество: 50 звёзд", text)
        self.assertIn("Способ оплаты: Карта 💳", text)
        self.assertIn("Итого: 11 550 UZS 🏷️", text)

    @patch("apps.core.order_notify.Payment.objects")
    def test_premium_message(self, payment_qs):
        payment_qs.filter.return_value.order_by.return_value.first.return_value = SimpleNamespace(
            provider="inpay_click"
        )
        order = self._order(
            amount_crypto=12,
            quantity=12,
            metadata={"product_type": "premium"},
            symbol="PREMIUM",
            amount_fiat="250000",
        )
        text = format_order_completed_message(order)
        self.assertIn("Тип: Premium 👑", text)
        self.assertIn("Период: 1 год", text)
        self.assertNotIn("Количество:", text)
        self.assertIn("Способ оплаты: Click", text)
        self.assertIn("Итого: 250 000 UZS 🏷️", text)

    @patch("apps.core.order_notify.Payment.objects")
    def test_gift_message_no_gift_details(self, payment_qs):
        payment_qs.filter.return_value.order_by.return_value.first.return_value = SimpleNamespace(
            provider="card_tg"
        )
        order = self._order(
            amount_crypto=75,
            quantity=75,
            metadata={
                "product_type": "gifts",
                "telegram_gift_id": "555",
                "gift_titles": {"ru": "Секретная роза", "en": "Secret Rose"},
            },
            symbol="GIFTS",
            amount_fiat="99000",
            stonfi_raw={
                "gift": {
                    "telegram_gift_id": "555",
                    "title_ru": "Секретная роза",
                    "title_en": "Secret Rose",
                }
            },
        )
        # Attach snapshot attr like BuyOrder.stonfi_raw
        order.stonfi_raw = {
            "gift": {
                "telegram_gift_id": "555",
                "title_ru": "Секретная роза",
                "title_en": "Secret Rose",
            }
        }
        text = format_order_completed_message(order)
        self.assertIn("Тип: Подарки 🎁", text)
        self.assertIn("Количество: 1 подарок", text)
        self.assertNotIn("Секретная роза", text)
        self.assertNotIn("Secret Rose", text)
        self.assertNotIn("555", text)
        self.assertNotIn("Период:", text)
        self.assertIn("Итого: 99 000 UZS 🏷️", text)

    @patch("apps.core.order_notify.Payment.objects")
    def test_buyer_falls_back_to_username(self, payment_qs):
        payment_qs.filter.return_value.order_by.return_value.first.return_value = None
        order = self._order(first_name="", last_name="", username="buyer_x")
        text = format_order_completed_message(order)
        self.assertIn("Покупатель: @buyer_x", text)

    def test_payment_labels(self):
        self.assertEqual(payment_method_label_ru("card_tg"), "Карта 💳")
        self.assertEqual(payment_method_label_ru("mock"), "Карта 💳")
        self.assertEqual(payment_method_label_ru("inpay_click"), "Click")
        self.assertEqual(payment_method_label_ru("inpay_payme"), "Payme")
        self.assertEqual(payment_method_label_ru("whop"), "Карта 💳")

    def test_normalize_chat(self):
        self.assertEqual(normalize_order_notify_chat("@MyGroup"), "@MyGroup")
        self.assertEqual(normalize_order_notify_chat("-1001234567890"), "-1001234567890")
        self.assertEqual(normalize_order_notify_chat(""), "")

    def test_status_ok_prefix(self):
        self.assertTrue(order_notify_is_ok("ok: Ops"))
        self.assertFalse(order_notify_is_ok("Bot is not admin"))
        self.assertFalse(order_notify_is_ok(""))

    def test_eligibility_only_stars_premium_buy_orders(self):
        stars = SimpleNamespace(
            status="completed",
            dry_run=False,
            metadata={"product_type": "stars"},
            asset_id=1,
            asset=SimpleNamespace(symbol="STARS"),
        )
        premium = SimpleNamespace(
            status="completed",
            dry_run=False,
            metadata={"product_type": "premium"},
            asset_id=2,
            asset=SimpleNamespace(symbol="PREMIUM"),
        )
        other = SimpleNamespace(
            status="completed",
            dry_run=False,
            metadata={"product_type": "wallet"},
            asset_id=3,
            asset=SimpleNamespace(symbol="USDT"),
        )
        nft = SimpleNamespace(
            status="completed",
            dry_run=False,
            metadata={"product_type": "nft"},
            asset_id=4,
            asset=SimpleNamespace(symbol="NFT"),
        )
        self.assertEqual(catalog_product_type(stars), "stars")
        self.assertEqual(catalog_product_type(premium), "premium")
        self.assertEqual(catalog_product_type(nft), "nft")
        self.assertEqual(catalog_product_type(other), "")
        self.assertTrue(is_order_notify_eligible(stars))
        self.assertTrue(is_order_notify_eligible(premium))
        self.assertTrue(is_order_notify_eligible(nft))
        self.assertFalse(is_order_notify_eligible(other))
        dry = SimpleNamespace(
            status="completed",
            dry_run=True,
            metadata={"product_type": "stars"},
            asset_id=1,
            asset=SimpleNamespace(symbol="STARS"),
            user=SimpleNamespace(privacy_show_purchases_stars=True),
        )
        self.assertFalse(is_order_notify_eligible(dry))
        private = SimpleNamespace(
            status="completed",
            dry_run=False,
            metadata={"product_type": "stars"},
            asset_id=1,
            asset=SimpleNamespace(symbol="STARS"),
            user=SimpleNamespace(privacy_show_purchases_stars=False),
        )
        self.assertFalse(is_order_notify_eligible(private))


class OrderNotifyVerifyTests(SimpleTestCase):
    def test_member_can_post_channel_requires_flag(self):
        self.assertFalse(
            _member_can_post(
                chat_type="channel",
                member={"status": "administrator", "can_post_messages": False},
            )
        )
        self.assertTrue(
            _member_can_post(
                chat_type="channel",
                member={"status": "administrator", "can_post_messages": True},
            )
        )
        self.assertTrue(
            _member_can_post(chat_type="supergroup", member={"status": "administrator"})
        )
        self.assertFalse(_member_can_post(chat_type="supergroup", member={"status": "member"}))

    @patch("apps.core.order_notify._tg_api")
    def test_verify_requires_admin(self, tg_api):
        cfg = MagicMock()
        cfg.pk = 1
        cfg.order_notify_chat = "-1001"
        cfg.bot_token = "123:ABC"

        def side_effect(_token, method, payload):
            if method == "getMe":
                return {"id": 99, "username": "bot"}
            if method == "getChat":
                return {"id": -1001, "type": "supergroup", "title": "Ops"}
            if method == "getChatMember":
                return {"status": "member"}
            raise AssertionError(method)

        tg_api.side_effect = side_effect
        with patch("apps.core.order_notify.transaction.atomic"):
            with patch("apps.core.order_notify.AppConfigSingleton.objects") as objs:
                locked = MagicMock()
                objs.select_for_update.return_value.filter.return_value.first.return_value = locked
                result = verify_order_notify_chat(cfg, persist=True)
        self.assertFalse(result["ok"])
        self.assertIn("not admin", result["reason"].lower())

    @patch("apps.core.order_notify._tg_api")
    def test_verify_ok_persists(self, tg_api):
        cfg = MagicMock()
        cfg.pk = 1
        cfg.order_notify_chat = "-1001"
        cfg.bot_token = "123:ABC"

        def side_effect(_token, method, payload):
            if method == "getMe":
                return {"id": 99}
            if method == "getChat":
                return {"id": -1001, "type": "supergroup", "title": "Orders"}
            if method == "getChatMember":
                return {"status": "administrator"}
            raise AssertionError(method)

        tg_api.side_effect = side_effect
        locked = MagicMock()
        locked.order_notify_chat = "-1001"
        with patch("apps.core.order_notify.transaction.atomic"):
            with patch("apps.core.order_notify.AppConfigSingleton.objects") as objs:
                objs.select_for_update.return_value.filter.return_value.first.return_value = locked
                result = verify_order_notify_chat(cfg, persist=True)
        self.assertTrue(result["ok"])
        self.assertEqual(locked.order_notify_chat_id, -1001)
        self.assertTrue(str(locked.order_notify_status).startswith("ok:"))


class OrderNotifyEnqueueGatingTests(SimpleTestCase):
    def test_enqueue_calls_celery(self):
        from apps.core.order_notify import enqueue_order_completed_notify

        with patch("apps.core.tasks.send_order_completed_notify_task") as celery_task:
            enqueue_order_completed_notify("abc")
            celery_task.delay.assert_called_once_with("abc")


class CompleteOrderNotifyHookTests(SimpleTestCase):
    @patch("apps.core.rewards.schedule_referral_accrual")
    @patch("apps.core.order_notify.enqueue_order_completed_notify")
    def test_complete_enqueues_notify_when_not_dry_run(self, enqueue, _ref):
        from apps.core.services import _complete_order_from_transfers

        order = MagicMock()
        order.status = "pending"
        order.swap_tx_hash = ""
        order.payout_tx_hash = ""
        order.user_id = 1
        order.user = MagicMock()
        order.id = "oid"

        with patch("apps.core.services.publish_user_event"):
            with patch("apps.core.task_progress.on_buy_completed"):
                _complete_order_from_transfers(
                    order, dry_run=False, swap_tx="a", payout_tx="b"
                )
        enqueue.assert_called_once_with("oid")

    @patch("apps.core.rewards.schedule_referral_accrual")
    @patch("apps.core.order_notify.enqueue_order_completed_notify")
    def test_complete_skips_notify_on_dry_run(self, enqueue, _ref):
        from apps.core.services import _complete_order_from_transfers

        order = MagicMock()
        order.status = "pending"
        order.swap_tx_hash = ""
        order.payout_tx_hash = ""
        order.user_id = 1
        order.user = MagicMock()
        order.id = "oid"

        with patch("apps.core.services.publish_user_event"):
            _complete_order_from_transfers(
                order, dry_run=True, swap_tx="a", payout_tx="b"
            )
        enqueue.assert_not_called()
