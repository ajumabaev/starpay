"""Telegram profile sync: clear removed username, keep locale sticky."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.core.telegram_profile import (
    apply_telegram_profile,
    apply_tg_user_snapshot,
    maybe_sync_user_from_init_data,
    snapshot_from_tg_user,
)


def _user(**overrides):
    data = dict(
        id=1,
        telegram_id=42,
        telegram_first_name="A",
        telegram_last_name="",
        telegram_username="alice",
        locale="ru",
        timezone="UTC",
        preferred_currency="UZS",
    )
    data.update(overrides)
    return SimpleNamespace(**data, save=MagicMock())


class TelegramProfileSyncTests(SimpleTestCase):
    def test_snapshot_missing_username_is_empty(self):
        snap = snapshot_from_tg_user({"id": 1, "first_name": "Bob"})
        self.assertEqual(snap["telegram_username"], "")
        self.assertEqual(snap["first_name"], "Bob")
        self.assertEqual(snap["last_name"], "")

    def test_clears_stale_username_from_tg_snapshot(self):
        user = _user(telegram_username="old_handle")
        updated = apply_tg_user_snapshot(
            user,
            {"id": 42, "first_name": "A", "last_name": "B"},  # no username key
        )
        self.assertEqual(user.telegram_username, "")
        self.assertIn("telegram_username", updated)

    def test_updates_changed_username(self):
        user = _user(telegram_username="old")
        updated = apply_tg_user_snapshot(
            user,
            {"id": 42, "first_name": "A", "username": "newname"},
        )
        self.assertEqual(user.telegram_username, "newname")
        self.assertIn("telegram_username", updated)

    def test_none_skips_username_clear(self):
        """Partial patch with None must not wipe username (non-snapshot callers)."""
        user = _user(telegram_username="keep_me")
        updated = apply_telegram_profile(user, first_name="Z", telegram_username=None)
        self.assertEqual(user.telegram_username, "keep_me")
        self.assertNotIn("telegram_username", updated)
        self.assertEqual(user.telegram_first_name, "Z")

    def test_locale_sticky(self):
        user = _user(locale="ru")
        updated = apply_telegram_profile(user, locale="en")
        self.assertEqual(user.locale, "ru")
        self.assertNotIn("locale", updated)

    def test_locale_fills_when_empty(self):
        user = _user(locale="")
        updated = apply_telegram_profile(user, locale="uz")
        self.assertEqual(user.locale, "uz")
        self.assertIn("locale", updated)


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)
class TelegramInitDataThrottleTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_same_init_data_skips_second_verify(self):
        user = _user()
        request = SimpleNamespace(headers={"X-Telegram-Init-Data": "query_id=1&hash=abc"})
        tg = {"id": 42, "first_name": "A", "username": "alice"}
        with (
            patch(
                "apps.core.telegram_profile.verify_telegram_webapp_init_data",
                return_value=tg,
            ) as verify,
            patch("apps.core.tasks.warm_fragment_recipient_for_user_task"),
        ):
            maybe_sync_user_from_init_data(request, user)
            maybe_sync_user_from_init_data(request, user)
        self.assertEqual(verify.call_count, 1)

    def test_same_init_data_still_schedules_fragment_warm(self):
        user = _user()
        request = SimpleNamespace(headers={"X-Telegram-Init-Data": "query_id=1&hash=abc"})
        tg = {"id": 42, "first_name": "A", "username": "alice"}
        with (
            patch(
                "apps.core.telegram_profile.verify_telegram_webapp_init_data",
                return_value=tg,
            ),
            patch("apps.core.tasks.warm_fragment_recipient_for_user_task") as warm_task,
        ):
            maybe_sync_user_from_init_data(request, user)
            warm_task.delay.assert_called_once_with(1)
            warm_task.delay.reset_mock()
            maybe_sync_user_from_init_data(request, user)
        warm_task.delay.assert_not_called()

    def test_clears_username_via_init_data_path(self):
        user = _user(telegram_username="stale")
        request = SimpleNamespace(headers={"X-Telegram-Init-Data": "query_id=2&hash=def"})
        with (
            patch(
                "apps.core.telegram_profile.verify_telegram_webapp_init_data",
                return_value={"id": 42, "first_name": "A"},
            ),
            patch("apps.core.tasks.warm_fragment_recipient_for_user_task"),
        ):
            maybe_sync_user_from_init_data(request, user)
        self.assertEqual(user.telegram_username, "")
        user.save.assert_called_once()
        self.assertIn("telegram_username", user.save.call_args.kwargs["update_fields"])
