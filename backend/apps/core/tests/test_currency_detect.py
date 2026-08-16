"""Timezone-only preferred currency detection (create-time + first real TZ)."""

from __future__ import annotations

from django.test import SimpleTestCase

from apps.core.currency_detect import (
    auto_currency_upgrade,
    detect_preferred_currency,
    is_placeholder_timezone,
)


class DetectPreferredCurrencyTests(SimpleTestCase):
    def test_tashkent_uzs(self):
        self.assertEqual(detect_preferred_currency(timezone_name="Asia/Tashkent"), "UZS")

    def test_samarkand_uzs(self):
        self.assertEqual(detect_preferred_currency(timezone_name="Asia/Samarkand"), "UZS")

    def test_moscow_rub(self):
        self.assertEqual(detect_preferred_currency(timezone_name="Europe/Moscow"), "RUB")

    def test_yekaterinburg_rub(self):
        self.assertEqual(detect_preferred_currency(timezone_name="Asia/Yekaterinburg"), "RUB")

    def test_khandyga_rub(self):
        self.assertEqual(detect_preferred_currency(timezone_name="Asia/Khandyga"), "RUB")

    def test_new_york_usd(self):
        self.assertEqual(detect_preferred_currency(timezone_name="America/New_York"), "USD")

    def test_utc_and_empty_usd(self):
        self.assertEqual(detect_preferred_currency(timezone_name="UTC"), "USD")
        self.assertEqual(detect_preferred_currency(timezone_name=""), "USD")
        self.assertEqual(detect_preferred_currency(timezone_name=None), "USD")

    def test_rejects_locale_kwarg(self):
        with self.assertRaises(TypeError):
            detect_preferred_currency(locale="ru", timezone_name="America/New_York")  # type: ignore[call-arg]


class AutoCurrencyUpgradeTests(SimpleTestCase):
    def test_bot_utc_usd_upgrades_on_tashkent(self):
        self.assertEqual(
            auto_currency_upgrade(
                previous_timezone="UTC",
                previous_currency="USD",
                new_timezone="Asia/Tashkent",
            ),
            "UZS",
        )

    def test_bot_empty_tz_upgrades_on_moscow(self):
        self.assertEqual(
            auto_currency_upgrade(
                previous_timezone="",
                previous_currency="USD",
                new_timezone="Europe/Moscow",
            ),
            "RUB",
        )

    def test_manual_usd_in_tashkent_not_overwritten(self):
        self.assertIsNone(
            auto_currency_upgrade(
                previous_timezone="Asia/Tashkent",
                previous_currency="USD",
                new_timezone="Asia/Tashkent",
            )
        )

    def test_existing_uzs_not_flipped_on_travel(self):
        self.assertIsNone(
            auto_currency_upgrade(
                previous_timezone="Asia/Tashkent",
                previous_currency="UZS",
                new_timezone="Europe/Moscow",
            )
        )

    def test_placeholder_helpers(self):
        self.assertTrue(is_placeholder_timezone("UTC"))
        self.assertTrue(is_placeholder_timezone("Etc/GMT+5"))
        self.assertFalse(is_placeholder_timezone("Asia/Samarkand"))
