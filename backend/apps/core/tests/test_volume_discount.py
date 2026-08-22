"""Volume discount tier resolution for Stars / Premium."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

from django.test import SimpleTestCase

from apps.core.services import (
    PRODUCT_PREMIUM,
    PRODUCT_STARS,
    apply_volume_discount,
    build_auto_stars_volume_tiers,
    parse_volume_discount_tiers,
    volume_discount_percent,
)


class VolumeDiscountTests(SimpleTestCase):
    def test_parse_and_nearest_lower_tier(self):
        cfg = SimpleNamespace(
            stars_volume_max_percent=Decimal("0"),
            stars_volume_discounts=[
                {"min_qty": 50, "percent": 0},
                {"min_qty": 500, "percent": 5},
                {"min_qty": 2500, "percent": 10},
            ],
            premium_volume_discounts=[
                {"min_qty": 3, "percent": 0},
                {"min_qty": 12, "percent": 7},
            ],
        )
        self.assertEqual(volume_discount_percent(cfg, PRODUCT_STARS, 100), Decimal("0"))
        self.assertEqual(volume_discount_percent(cfg, PRODUCT_STARS, 500), Decimal("5"))
        self.assertEqual(volume_discount_percent(cfg, PRODUCT_STARS, 700), Decimal("5"))
        self.assertEqual(volume_discount_percent(cfg, PRODUCT_STARS, 2500), Decimal("10"))
        self.assertEqual(volume_discount_percent(cfg, PRODUCT_PREMIUM, 6), Decimal("0"))
        self.assertEqual(volume_discount_percent(cfg, PRODUCT_PREMIUM, 12), Decimal("7"))

    def test_auto_stars_max_overrides_json(self):
        packages = [50, 100, 250, 500, 1000, 1500, 2000, 2500, 3000]
        tiers = build_auto_stars_volume_tiers(Decimal("5"), quantities=packages)
        self.assertEqual(tiers[0], (50, Decimal("0.5")))
        self.assertEqual(tiers[-1], (3000, Decimal("5")))
        percents = [p for _, p in tiers]
        self.assertTrue(all(p > 0 for p in percents))
        self.assertTrue(all(percents[i] <= percents[i + 1] for i in range(len(percents) - 1)))
        self.assertTrue(all((p * 2) == (p * 2).to_integral_value() for p in percents))

        from unittest.mock import patch

        cfg = SimpleNamespace(
            stars_volume_max_percent=Decimal("5"),
            stars_volume_discounts=[{"min_qty": 50, "percent": 99}],
            premium_volume_discounts=[],
        )
        with patch(
            "apps.core.services.list_stars_packages",
            return_value=[{"quantity": q} for q in packages],
        ):
            self.assertEqual(volume_discount_percent(cfg, PRODUCT_STARS, 50), Decimal("0.5"))
            self.assertEqual(volume_discount_percent(cfg, PRODUCT_STARS, 3000), Decimal("5"))
            self.assertNotEqual(volume_discount_percent(cfg, PRODUCT_STARS, 50), Decimal("99"))

    def test_auto_stars_single_package_gets_max(self):
        tiers = build_auto_stars_volume_tiers(Decimal("3"), quantities=[500])
        self.assertEqual(tiers, [(500, Decimal("3"))])

    def test_auto_stars_zero_max_empty(self):
        self.assertEqual(build_auto_stars_volume_tiers(0, quantities=[50, 100]), [])

    def test_apply_volume_discount(self):
        self.assertEqual(
            apply_volume_discount(Decimal("10.000000"), Decimal("10")),
            Decimal("9.000000"),
        )

    def test_volume_and_subscription_stack_multiplicatively(self):
        """5% volume then 10% subscription → pay 85.5% of retail (not a merged badge)."""
        from apps.core.services import apply_fiat_percent_discount, apply_volume_discount_fiat

        retail = Decimal("100000.00")
        after_volume = apply_volume_discount_fiat(retail, Decimal("5"))
        after_both = apply_fiat_percent_discount(after_volume, Decimal("10"))
        self.assertEqual(after_volume, Decimal("95000.00"))
        self.assertEqual(after_both, Decimal("85500.00"))

    def test_parse_tolerates_junk(self):
        self.assertEqual(parse_volume_discount_tiers(None), [])
        self.assertEqual(parse_volume_discount_tiers("not-json"), [])
        tiers = parse_volume_discount_tiers([{"min_qty": 100, "percent": 60}])
        self.assertEqual(tiers[0][1], Decimal("50"))
