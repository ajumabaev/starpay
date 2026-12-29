from decimal import Decimal

from django.test import TestCase

from apps.core.models import SubscriptionOrder, SubscriptionPlan, User
from apps.core.subscriptions import (
    activate_subscription_from_order,
    create_subscription_order,
    serialize_active_subscription_plan,
    subscription_discount_for_user,
)


class SubscriptionSnapshotImmutabilityTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="sub_snap_user",
            telegram_id=990100,
            locale="ru",
        )
        self.plan, _ = SubscriptionPlan.objects.update_or_create(
            code="snap_plus",
            defaults={
                "title": "Plus",
                "description": "10% off",
                "discount_percent": Decimal("10.00"),
                "price_uzs": Decimal("35000.00"),
                "duration_days": 30,
                "is_enabled": True,
            },
        )

    def test_active_subscription_terms_stay_frozen_after_plan_edit_and_disable(self):
        order = SubscriptionOrder.objects.create(
            number=990001,
            user=self.user,
            plan=self.plan,
            status=SubscriptionOrder.STATUS_PAID,
            fiat_currency="UZS",
            amount_fiat=self.plan.price_uzs,
            discount_percent=self.plan.discount_percent,
            duration_days=self.plan.duration_days,
            idempotency_key="sub-snap-order-1",
        )
        sub = activate_subscription_from_order(order)

        # Admin edits plan price, discount, title, duration, and disables it.
        self.plan.title = "Plus v2"
        self.plan.discount_percent = Decimal("2.00")
        self.plan.price_uzs = Decimal("99000.00")
        self.plan.duration_days = 7
        self.plan.is_enabled = False
        self.plan.save()

        pct, _ = subscription_discount_for_user(self.user)
        self.assertEqual(pct, Decimal("10.00"))

        serialized = serialize_active_subscription_plan(sub)
        self.assertEqual(serialized["title"], "Plus")
        self.assertEqual(Decimal(serialized["discount_percent"]), Decimal("10.00"))
        self.assertEqual(Decimal(serialized["price_uzs"]), Decimal("35000.00"))
        self.assertEqual(serialized["duration_days"], 30)

        # Re-enabling with new terms must apply only to new orders.
        self.plan.is_enabled = True
        self.plan.save(update_fields=["is_enabled"])
        sub.status = sub.STATUS_EXPIRED
        sub.save(update_fields=["status"])

        new_order = create_subscription_order(
            user=self.user,
            plan_code=self.plan.code,
            idempotency_key="sub-snap-order-2",
        )
        self.assertEqual(new_order.discount_percent, Decimal("2.00"))
        self.assertEqual(new_order.amount_fiat, Decimal("99000.00"))
        self.assertEqual(new_order.duration_days, 7)
