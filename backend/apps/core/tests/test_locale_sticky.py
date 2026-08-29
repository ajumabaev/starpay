"""Locale must stay sticky once saved — Telegram language_code must not overwrite."""

from __future__ import annotations

from types import SimpleNamespace

from django.test import SimpleTestCase

from apps.core.telegram_profile import apply_telegram_profile


class LocaleStickyTests(SimpleTestCase):
    def test_does_not_overwrite_saved_locale(self):
        user = SimpleNamespace(
            telegram_first_name="A",
            telegram_last_name="",
            telegram_username="alice",
            locale="ru",
            timezone="UTC",
            preferred_currency="UZS",
        )
        updated = apply_telegram_profile(user, locale="en")
        self.assertEqual(user.locale, "ru")
        self.assertNotIn("locale", updated)

    def test_fills_locale_only_when_empty(self):
        user = SimpleNamespace(
            telegram_first_name="A",
            telegram_last_name="",
            telegram_username="alice",
            locale="",
            timezone="UTC",
            preferred_currency="UZS",
        )
        updated = apply_telegram_profile(user, locale="uz")
        self.assertEqual(user.locale, "uz")
        self.assertIn("locale", updated)

    def test_still_syncs_username(self):
        user = SimpleNamespace(
            telegram_first_name="A",
            telegram_last_name="",
            telegram_username="old",
            locale="ru",
            timezone="UTC",
            preferred_currency="UZS",
        )
        updated = apply_telegram_profile(user, telegram_username="newname", locale="en")
        self.assertEqual(user.telegram_username, "newname")
        self.assertEqual(user.locale, "ru")
        self.assertIn("telegram_username", updated)
        self.assertNotIn("locale", updated)

    def test_empty_username_clears_stale(self):
        user = SimpleNamespace(
            telegram_first_name="A",
            telegram_last_name="",
            telegram_username="stale",
            locale="ru",
            timezone="UTC",
            preferred_currency="UZS",
        )
        updated = apply_telegram_profile(user, telegram_username="")
        self.assertEqual(user.telegram_username, "")
        self.assertIn("telegram_username", updated)
