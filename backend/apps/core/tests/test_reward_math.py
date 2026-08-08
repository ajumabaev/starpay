"""Pure unit tests for reward / subscription math (no DB)."""

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from apps.core.rewards import compute_reward_stars, referral_base_stars
from apps.core.subscriptions import apply_subscription_discount


class RewardMathTests(SimpleTestCase):
    def test_compute_reward_stars_rounds_down_to_whole(self):
        self.assertEqual(compute_reward_stars(Decimal("100"), Decimal("5")), Decimal("5"))
        self.assertEqual(compute_reward_stars(Decimal("50"), Decimal("5")), Decimal("2"))
        self.assertEqual(compute_reward_stars(Decimal("10"), Decimal("1")), Decimal("0"))

    def test_referral_base_stars_uses_amount_crypto(self):
        order = SimpleNamespace(
            amount_crypto=Decimal("100"),
            amount_usdt_charged=Decimal("1.03"),
            metadata={},
            asset_id=None,
        )
        self.assertEqual(referral_base_stars(order), Decimal("100"))

    @patch("apps.core.fragment_client.get_stars_usd_price", return_value=Decimal("2.00"))
    def test_referral_base_premium_converts_usdt_not_months(self, _price):
        order = SimpleNamespace(
            amount_crypto=Decimal("12"),
            amount_usdt_charged=Decimal("20"),
            metadata={"product_type": "premium"},
            asset_id=None,
        )
        # unit = 2/100 = 0.02 → 20/0.02 = 1000
        self.assertEqual(referral_base_stars(order), Decimal("1000"))

    def test_subscription_discount_full_percent(self):
        charged = apply_subscription_discount(
            usdt_charged=Decimal("10"),
            usdt_cost_floor=Decimal("9"),
            discount_percent=Decimal("10"),
        )
        self.assertEqual(charged, Decimal("9.000000"))

    def test_subscription_discount_may_go_below_cost_floor(self):
        # Same policy as bitz: advertised % is exact; cost floor is ignored.
        charged = apply_subscription_discount(
            usdt_charged=Decimal("10.30"),
            usdt_cost_floor=Decimal("10"),
            discount_percent=Decimal("15"),
        )
        self.assertEqual(charged, Decimal("8.755000"))
        self.assertLess(charged, Decimal("10"))

    def test_admin_adjust_form_requires_whole_stars(self):
        from apps.core.admin import AdminRewardAdjustForm

        bad = AdminRewardAdjustForm(
            data={"direction": "increase", "amount": "1.5", "note": ""}
        )
        self.assertFalse(bad.is_valid())
        good = AdminRewardAdjustForm(
            data={"direction": "increase", "amount": "10", "note": ""}
        )
        self.assertTrue(good.is_valid())
        self.assertEqual(good.cleaned_data["amount"], Decimal("10"))
