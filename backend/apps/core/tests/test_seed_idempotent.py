"""Seeds must be create-if-missing so admin edits survive redeploy."""

from __future__ import annotations

from decimal import Decimal

from django.core.management import call_command
from django.test import TestCase

from apps.core.models import Asset, StarsPackage, SubscriptionPlan, TaskDefinition
from apps.core.subscriptions import seed_subscription_plans
from apps.core.task_progress import seed_default_tasks


class SeedAssetsIdempotentTests(TestCase):
    def test_custom_min_buy_survives_reseed(self):
        Asset.objects.create(
            symbol="STARS",
            name="Custom Stars",
            chain="telegram",
            min_buy_amount=Decimal("77"),
            max_buy_amount=Decimal("2500"),
            is_enabled=True,
            metadata={"product_type": "stars", "provider": "fragment"},
        )
        call_command("seed_assets")
        stars = Asset.objects.get(symbol="STARS")
        self.assertEqual(stars.min_buy_amount, Decimal("77"))
        self.assertEqual(stars.max_buy_amount, Decimal("2500"))
        self.assertEqual(stars.name, "Custom Stars")

    def test_missing_premium_created(self):
        self.assertFalse(Asset.objects.filter(symbol="PREMIUM").exists())
        call_command("seed_assets")
        premium = Asset.objects.get(symbol="PREMIUM")
        self.assertEqual(premium.min_buy_amount, Decimal("3"))
        self.assertEqual(premium.max_buy_amount, Decimal("12"))
        self.assertTrue(premium.is_enabled)

    def test_disabled_package_stays_disabled(self):
        StarsPackage.objects.create(quantity=50, sort_order=0, is_enabled=False, is_default=False)
        call_command("seed_assets")
        pkg = StarsPackage.objects.get(quantity=50)
        self.assertFalse(pkg.is_enabled)


class SeedSubscriptionPlansIdempotentTests(TestCase):
    def test_custom_price_survives_reseed(self):
        SubscriptionPlan.objects.create(
            code="basic",
            title="Admin Basic",
            description="custom",
            discount_percent=Decimal("7"),
            price_uzs=Decimal("99999"),
            duration_days=30,
            is_enabled=True,
            sort_order=0,
        )
        seed_subscription_plans()
        plan = SubscriptionPlan.objects.get(code="basic")
        self.assertEqual(plan.price_uzs, Decimal("99999"))
        self.assertEqual(plan.discount_percent, Decimal("7"))
        self.assertEqual(plan.title, "Admin Basic")


class SeedDefaultTasksIdempotentTests(TestCase):
    def test_custom_reward_survives_reseed(self):
        TaskDefinition.objects.create(
            code="invite_1",
            title="Admin invite",
            cadence=TaskDefinition.CADENCE_ONCE,
            metric=TaskDefinition.METRIC_INVITE_COUNT,
            target_count=9,
            reward_amount=Decimal("99"),
            reward_asset="STARS",
            is_enabled=False,
            sort_order=0,
        )
        seed_default_tasks()
        task = TaskDefinition.objects.get(code="invite_1")
        self.assertEqual(task.reward_amount, Decimal("99"))
        self.assertEqual(task.title, "Admin invite")
        self.assertEqual(task.target_count, 9)
        self.assertFalse(task.is_enabled)

    def test_fills_missing_channel_username_only(self):
        TaskDefinition.objects.create(
            code="channel_join_1",
            title="Join news",
            cadence=TaskDefinition.CADENCE_ONCE,
            metric=TaskDefinition.METRIC_CHANNEL_JOIN,
            target_count=1,
            reward_amount=Decimal("3"),
            reward_asset="STARS",
            is_enabled=True,
            sort_order=21,
            metadata={},
        )
        seed_default_tasks()
        task = TaskDefinition.objects.get(code="channel_join_1")
        self.assertEqual(task.title, "Join news")
        self.assertEqual(task.metadata.get("channel_username"), "")
