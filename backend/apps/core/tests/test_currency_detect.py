"""Timezone-only preferred currency detection (create-time)."""

from __future__ import annotations

from django.test import SimpleTestCase

from apps.core.currency_detect import detect_preferred_currency


class DetectPreferredCurrencyTests(SimpleTestCase):
    def test_tashkent_uzs(self):
        self.assertEqual(detect_preferred_currency(timezone_name="Asia/Tashkent"), "UZS")

    def test_moscow_rub(self):
        self.assertEqual(detect_preferred_currency(timezone_name="Europe/Moscow"), "RUB")

    def test_yekaterinburg_rub(self):
        self.assertEqual(detect_preferred_currency(timezone_name="Asia/Yekaterinburg"), "RUB")

    def test_new_york_usd(self):
        self.assertEqual(detect_preferred_currency(timezone_name="America/New_York"), "USD")

    def test_utc_and_empty_usd(self):
        self.assertEqual(detect_preferred_currency(timezone_name="UTC"), "USD")
        self.assertEqual(detect_preferred_currency(timezone_name=""), "USD")
        self.assertEqual(detect_preferred_currency(timezone_name=None), "USD")

    def test_rejects_locale_kwarg(self):
        # Locale must not influence detection — signature is timezone-only.
        with self.assertRaises(TypeError):
            detect_preferred_currency(locale="ru", timezone_name="America/New_York")  # type: ignore[call-arg]
