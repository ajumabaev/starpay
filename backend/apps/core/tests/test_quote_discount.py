"""Quote discount consistency + order pricing snapshot (Stars / Fragment)."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from apps.core.models import Asset, PaymentCard, SubscriptionPlan, User, UserSubscription
from apps.core.services import (
    PRODUCT_GIFTS,
    PRODUCT_NFT,
    PRODUCT_PREMIUM,
    PRODUCT_STARS,
    build_quote,
    buy_margin_for_product,
    create_buy_order,
    get_or_create_app_config,
)
from apps.core.subscriptions import seed_subscription_plans


@override_settings(DEBUG=True)
class QuoteDiscountSnapshotTests(TestCase):
    def setUp(self):
        seed_subscription_plans()
        self.user = User.objects.create_user(
            username="tg_quote",
            telegram_id=501,
            telegram_username="quoteuser",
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
        PaymentCard.objects.create(number="8600123412347777", first_name="A", last_name="B")
        cfg = get_or_create_app_config()
        cfg.buy_margin_percent = 10
        cfg.usd_uzs_rate = Decimal("12500")
        cfg.save()

        plan = SubscriptionPlan.objects.get(code="basic")
        plan.discount_percent = Decimal("5")
        plan.save(update_fields=["discount_percent"])
        now = timezone.now()
        UserSubscription.objects.create(
            user=self.user,
            plan=plan,
            status=UserSubscription.STATUS_ACTIVE,
            starts_at=now,
            ends_at=now + timedelta(days=30),
        )

    @patch("apps.core.services.fragment_client.get_stars_usd_price", return_value=Decimal("10"))
    @patch("apps.core.services.validate_recipient_username", return_value="quoteuser")
    def test_quantity_has_before_and_after_discount(self, _validate, _price):
        quote = build_quote(
            asset_symbol="STARS",
            fiat_currency="UZS",
            quantity=50,
            user=self.user,
        )
        before = Decimal(quote["amount_fiat_before_discount"])
        after = Decimal(quote["amount_fiat"])
        self.assertGreater(before, after)
        self.assertEqual(Decimal(quote["subscription_discount_percent"]), Decimal("5"))
        expected = (before * Decimal("0.95")).quantize(Decimal("0.01"))
        self.assertLessEqual(abs(after - expected), Decimal("2"))
        charged = Decimal(quote["amount_usdt_charged"])
        full = Decimal(quote["amount_usdt_charged_full"])
        self.assertEqual(full, Decimal("11.000000"))  # 10 * 1.10 margin
        self.assertEqual(charged, Decimal("10.450000"))  # 11 * 0.95

    @patch("apps.core.services.fragment_client.get_stars_usd_price", return_value=Decimal("10"))
    @patch("apps.core.services.validate_recipient_username", return_value="quoteuser")
    def test_create_order_stores_pricing_snapshot(self, _validate, _price):
        order = create_buy_order(
            user=self.user,
            asset_symbol="STARS",
            fiat_currency="UZS",
            recipient="quoteuser",
            idempotency_key="quote-snap-1",
            quantity=50,
            validate_recipient_live=False,
        )
        pricing = (order.stonfi_raw or {}).get("pricing") or {}
        self.assertIn("amount_usdt_gas", pricing)
        self.assertIn("amount_usdt_margin", pricing)
        self.assertIn("amount_usdt_charged_full", pricing)
        self.assertIn("usd_uzs_rate", pricing)
        self.assertEqual(pricing.get("subscription_plan_code"), "basic")
        self.assertEqual(Decimal(str(pricing.get("subscription_discount_percent"))), Decimal("5"))
        self.assertIsNotNone(order.amount_fiat_before_discount)
        self.assertEqual(order.subscription_discount_percent, Decimal("5"))
        self.assertEqual(order.subscription_plan_id, SubscriptionPlan.objects.get(code="basic").id)
        self.assertEqual(order.stonfi_raw.get("provider"), "fragment")


@override_settings(DEBUG=True)
class PremiumQuoteDiscountTests(TestCase):
    def setUp(self):
        seed_subscription_plans()
        self.user = User.objects.create_user(
            username="tg_prem",
            telegram_id=503,
            telegram_username="premuser",
        )
        Asset.objects.update_or_create(
            symbol="PREMIUM",
            defaults={
                "name": "Telegram Premium",
                "is_enabled": True,
                "min_buy_amount": Decimal("3"),
                "max_buy_amount": Decimal("12"),
                "metadata": {"product_type": "premium", "provider": "fragment"},
            },
        )
        PaymentCard.objects.create(number="8600123412346666", first_name="A", last_name="B")
        cfg = get_or_create_app_config()
        cfg.buy_margin_percent = 10
        cfg.buy_margin_percent_premium = 10
        cfg.usd_uzs_rate = Decimal("12500")
        cfg.save()

        plan = SubscriptionPlan.objects.get(code="basic")
        plan.discount_percent = Decimal("5")
        plan.save(update_fields=["discount_percent"])
        now = timezone.now()
        UserSubscription.objects.create(
            user=self.user,
            plan=plan,
            status=UserSubscription.STATUS_ACTIVE,
            starts_at=now,
            ends_at=now + timedelta(days=30),
        )

    @patch("apps.core.services.fragment_client.get_premium_usd_price", return_value=Decimal("20"))
    def test_premium_months_apply_subscription_discount(self, _price):
        quote = build_quote(
            asset_symbol="PREMIUM",
            fiat_currency="UZS",
            quantity=6,
            user=self.user,
        )
        self.assertEqual(quote["product_type"], "premium")
        self.assertEqual(quote["quantity"], 6)
        self.assertEqual(Decimal(quote["amount_usdt_charged_full"]), Decimal("22.000000"))
        self.assertEqual(Decimal(quote["amount_usdt_charged"]), Decimal("20.900000"))
        self.assertEqual(Decimal(quote["subscription_discount_percent"]), Decimal("5"))
        before = Decimal(quote["amount_fiat_before_discount"])
        after = Decimal(quote["amount_fiat"])
        self.assertGreater(before, after)

    @patch("apps.core.services.fragment_client.get_premium_usd_price", return_value=Decimal("20"))
    @patch("apps.core.services.fragment_client.validate_premium_recipient", return_value={"username": "premuser"})
    def test_create_premium_order_metadata(self, _validate, _price):
        order = create_buy_order(
            user=self.user,
            asset_symbol="PREMIUM",
            fiat_currency="UZS",
            recipient="premuser",
            idempotency_key="prem-snap-1",
            quantity=3,
            validate_recipient_live=False,
        )
        self.assertEqual((order.metadata or {}).get("product_type"), "premium")
        self.assertEqual(order.quantity, 3)
        self.assertEqual(order.subscription_discount_percent, Decimal("5"))
        self.assertEqual(order.stonfi_raw.get("product_type"), "premium")


@override_settings(DEBUG=True)
class PerProductMarginTests(TestCase):
    def test_buy_margin_for_product_reads_separate_fields(self):
        cfg = get_or_create_app_config()
        cfg.buy_margin_percent = 3
        cfg.buy_margin_percent_premium = 7
        cfg.buy_margin_percent_gifts = 12
        cfg.buy_margin_percent_nft = 9
        cfg.save()
        self.assertEqual(buy_margin_for_product(cfg, PRODUCT_STARS), 3)
        self.assertEqual(buy_margin_for_product(cfg, PRODUCT_PREMIUM), 7)
        self.assertEqual(buy_margin_for_product(cfg, PRODUCT_GIFTS), 12)
        self.assertEqual(buy_margin_for_product(cfg, PRODUCT_NFT), 9)

    @patch("apps.core.services.fragment_client.get_premium_usd_price", return_value=Decimal("10"))
    def test_premium_quote_uses_premium_margin_only(self, _price):
        Asset.objects.update_or_create(
            symbol="PREMIUM",
            defaults={
                "name": "Telegram Premium",
                "is_enabled": True,
                "min_buy_amount": Decimal("3"),
                "max_buy_amount": Decimal("12"),
                "metadata": {"product_type": "premium", "provider": "fragment"},
            },
        )
        cfg = get_or_create_app_config()
        cfg.buy_margin_percent = 1
        cfg.buy_margin_percent_premium = 20
        cfg.buy_margin_percent_gifts = 50
        cfg.usd_uzs_rate = Decimal("12500")
        cfg.save()
        quote = build_quote(asset_symbol="PREMIUM", fiat_currency="UZS", quantity=3)
        self.assertEqual(int(quote["margin_percent"]), 20)
        self.assertEqual(Decimal(quote["amount_usdt_charged_full"]), Decimal("12.000000"))


@override_settings(DEBUG=True)
class QuoteDiscountBelowCostTests(TestCase):
    """Margin 3% + plan 15%: full discount must push charged below Fragment cost."""

    def setUp(self):
        seed_subscription_plans()
        self.user = User.objects.create_user(
            username="tg_rt",
            telegram_id=502,
            telegram_username="rtuser",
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
        PaymentCard.objects.create(number="8600123412348888", first_name="A", last_name="B")
        cfg = get_or_create_app_config()
        cfg.buy_margin_percent = 3
        cfg.usd_uzs_rate = Decimal("12500")
        cfg.save()

        plan = SubscriptionPlan.objects.get(code="basic")
        plan.discount_percent = Decimal("15")
        plan.save(update_fields=["discount_percent"])
        now = timezone.now()
        UserSubscription.objects.create(
            user=self.user,
            plan=plan,
            status=UserSubscription.STATUS_ACTIVE,
            starts_at=now,
            ends_at=now + timedelta(days=30),
        )

    @patch("apps.core.services.fragment_client.get_stars_usd_price", return_value=Decimal("10"))
    def test_full_fifteen_percent_off_goes_below_cost(self, _price):
        quote = build_quote(
            asset_symbol="STARS",
            fiat_currency="UZS",
            quantity=50,
            user=self.user,
        )
        before = Decimal(quote["amount_fiat_before_discount"])
        after = Decimal(quote["amount_fiat"])
        expected = (before * Decimal("0.85")).quantize(Decimal("0.01"))
        self.assertLessEqual(abs(after - expected), Decimal("2"))
        charged = Decimal(quote["amount_usdt_charged"])
        floor = Decimal(quote["amount_usdt_cost"]) + Decimal(quote["amount_usdt_gas"])
        self.assertLess(charged, floor)
        # 10 * 1.03 = 10.30 full; * 0.85 = 8.755 charged < 10 cost
        self.assertEqual(Decimal(quote["amount_usdt_charged_full"]), Decimal("10.300000"))
        self.assertEqual(charged, Decimal("8.755000"))
