"""Fixed USD vs margin pricing for Stars / Premium / Gifts / NFT."""

from __future__ import annotations

from decimal import Decimal
from types import SimpleNamespace

from django.test import SimpleTestCase

from apps.core.exceptions import ClientError
from apps.core.services import (
    PRODUCT_GIFTS,
    PRODUCT_NFT,
    PRODUCT_PREMIUM,
    PRODUCT_STARS,
    apply_buy_margin,
    apply_volume_discount_fiat,
    charge_usdt_for_product,
    charge_uzs_for_product,
)


def _cfg(**kwargs):
    defaults = {
        "buy_price_fixed_stars": False,
        "stars_usd_per_star": Decimal("0"),
        "stars_uzs_per_star": Decimal("0"),
        "buy_price_fixed_premium": False,
        "premium_usd_price_3": Decimal("0"),
        "premium_usd_price_6": Decimal("0"),
        "premium_usd_price_12": Decimal("0"),
        "premium_uzs_price_3": Decimal("0"),
        "premium_uzs_price_6": Decimal("0"),
        "premium_uzs_price_12": Decimal("0"),
        "buy_price_fixed_gifts": False,
        "gifts_usd_per_star": Decimal("0"),
        "gifts_uzs_per_star": Decimal("0"),
        "buy_price_fixed_nft": False,
        "nft_usd_per_star": Decimal("0"),
        "nft_uzs_per_star": Decimal("0"),
        "buy_margin_percent": 3,
        "buy_margin_percent_premium": 3,
        "buy_margin_percent_gifts": 5,
        "buy_margin_percent_nft": 10,
    }
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


class FixedPricingTests(SimpleTestCase):
    def test_margin_path_unchanged_when_fixed_off(self):
        cfg = _cfg()
        cost = Decimal("1.000000")
        charged = charge_usdt_for_product(cfg, PRODUCT_STARS, usdt_cost=cost, quantity=100)
        self.assertEqual(charged, apply_buy_margin(cost, 3))

    def test_fixed_stars_per_star(self):
        cfg = _cfg(
            buy_price_fixed_stars=True,
            stars_usd_per_star=Decimal("0.015"),
        )
        charged = charge_usdt_for_product(
            cfg,
            PRODUCT_STARS,
            usdt_cost=Decimal("0.90"),
            quantity=100,
        )
        self.assertEqual(charged, Decimal("1.500000"))

    def test_fixed_gifts_uses_gift_star_rate(self):
        cfg = _cfg(
            buy_price_fixed_gifts=True,
            gifts_usd_per_star=Decimal("0.020"),
            buy_price_fixed_stars=True,
            stars_usd_per_star=Decimal("0.015"),
        )
        charged = charge_usdt_for_product(
            cfg,
            PRODUCT_GIFTS,
            usdt_cost=Decimal("1.00"),
            quantity=50,
        )
        self.assertEqual(charged, Decimal("1.000000"))

    def test_fixed_nft_per_star(self):
        cfg = _cfg(
            buy_price_fixed_nft=True,
            nft_usd_per_star=Decimal("0.025"),
        )
        charged = charge_usdt_for_product(
            cfg,
            PRODUCT_NFT,
            usdt_cost=Decimal("2.00"),
            quantity=40,
        )
        self.assertEqual(charged, Decimal("1.000000"))

    def test_fixed_premium_tiers(self):
        cfg = _cfg(
            buy_price_fixed_premium=True,
            premium_usd_price_3=Decimal("11.99"),
            premium_usd_price_6=Decimal("15.99"),
            premium_usd_price_12=Decimal("28.99"),
        )
        self.assertEqual(
            charge_usdt_for_product(cfg, PRODUCT_PREMIUM, usdt_cost=Decimal("8"), quantity=3),
            Decimal("11.990000"),
        )
        self.assertEqual(
            charge_usdt_for_product(cfg, PRODUCT_PREMIUM, usdt_cost=Decimal("11"), quantity=6),
            Decimal("15.990000"),
        )
        self.assertEqual(
            charge_usdt_for_product(cfg, PRODUCT_PREMIUM, usdt_cost=Decimal("20"), quantity=12),
            Decimal("28.990000"),
        )

    def test_fixed_zero_raises(self):
        cfg = _cfg(buy_price_fixed_stars=True, stars_usd_per_star=Decimal("0"))
        with self.assertRaises(ClientError) as ctx:
            charge_usdt_for_product(cfg, PRODUCT_STARS, usdt_cost=Decimal("1"), quantity=50)
        self.assertEqual(ctx.exception.code, "QUOTE_UNAVAILABLE")

    def test_fixed_uzs_stars_exact_qty(self):
        cfg = _cfg(
            buy_price_fixed_stars=True,
            stars_usd_per_star=Decimal("0.020000"),
            stars_uzs_per_star=Decimal("250.00"),
        )
        self.assertEqual(charge_uzs_for_product(cfg, PRODUCT_STARS, quantity=50), Decimal("12500.00"))
        self.assertEqual(charge_uzs_for_product(cfg, PRODUCT_STARS, quantity=2500), Decimal("625000.00"))

    def test_fixed_uzs_premium_exact(self):
        cfg = _cfg(
            buy_price_fixed_premium=True,
            premium_usd_price_12=Decimal("38.40"),
            premium_uzs_price_12=Decimal("480000.00"),
        )
        self.assertEqual(
            charge_uzs_for_product(cfg, PRODUCT_PREMIUM, quantity=12),
            Decimal("480000.00"),
        )

    def test_fixed_uzs_none_when_uzs_unset(self):
        cfg = _cfg(buy_price_fixed_stars=True, stars_usd_per_star=Decimal("0.02"), stars_uzs_per_star=Decimal("0"))
        self.assertIsNone(charge_uzs_for_product(cfg, PRODUCT_STARS, quantity=50))

    def test_volume_discount_fiat(self):
        self.assertEqual(
            apply_volume_discount_fiat(Decimal("625000.00"), Decimal("0")),
            Decimal("625000.00"),
        )
        self.assertEqual(
            apply_volume_discount_fiat(Decimal("625000.00"), Decimal("10")),
            Decimal("562500.00"),
        )
