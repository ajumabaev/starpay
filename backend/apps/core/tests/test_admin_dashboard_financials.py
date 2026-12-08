"""Admin dashboard UZS revenue / profit aggregation."""

from __future__ import annotations

from decimal import Decimal

from django.test import SimpleTestCase

from apps.core.admin_dashboard import order_fiat_margin_uzs


class OrderFiatMarginTests(SimpleTestCase):
    def test_uses_pricing_snapshot_margin(self):
        margin = order_fiat_margin_uzs(
            amount_fiat="100000",
            amount_usdt_cost="10",
            stonfi_raw={"pricing": {"amount_fiat_margin": "5500.01"}},
            fiat_currency="UZS",
        )
        self.assertEqual(margin, Decimal("5500.01"))

    def test_fallback_fiat_cost_from_pricing(self):
        margin = order_fiat_margin_uzs(
            amount_fiat="11550",
            amount_usdt_cost="1",
            stonfi_raw={
                "pricing": {
                    "amount_fiat": "11550",
                    "amount_fiat_cost": "11000",
                }
            },
            fiat_currency="UZS",
        )
        self.assertEqual(margin, Decimal("550.00"))

    def test_fallback_usdt_cost_with_order_rate(self):
        margin = order_fiat_margin_uzs(
            amount_fiat="11550",
            amount_usdt_cost="1",
            stonfi_raw={"pricing": {"usd_uzs_rate": "11000"}},
            fiat_currency="UZS",
        )
        # cost = ceil(1 * 11000) = 11000, margin = 11550 - 11000
        self.assertEqual(margin, Decimal("550.00"))

    def test_negative_margin_clamped_to_zero(self):
        margin = order_fiat_margin_uzs(
            amount_fiat="10000",
            amount_usdt_cost="1",
            stonfi_raw={"pricing": {"amount_fiat_margin": "-50"}},
            fiat_currency="UZS",
        )
        self.assertEqual(margin, Decimal("0"))

    def test_non_uzs_currency_excluded(self):
        margin = order_fiat_margin_uzs(
            amount_fiat="100",
            amount_usdt_cost="1",
            stonfi_raw={"pricing": {"amount_fiat_margin": "10"}},
            fiat_currency="USD",
        )
        self.assertEqual(margin, Decimal("0"))