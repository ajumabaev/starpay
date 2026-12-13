"""Background Telethon profile photo fingerprint (R2 reconcile)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.core.user_profile_photo import (
    _TELETHON_PHOTO_FP_PREFIX,
    maybe_schedule_telethon_profile_photo_check,
    run_telethon_profile_photo_check,
)


def _user(**overrides):
    data = dict(
        id=42,
        telegram_id=1001,
        telegram_username="alice",
        telegram_photo_revision="tok",
        profile_photo=None,
    )
    data.update(overrides)
    return SimpleNamespace(**data)


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)
class TelethonProfilePhotoCheckTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    @patch("apps.core.tasks.telethon_profile_photo_check_task")
    def test_schedule_throttled(self, task):
        user = _user()
        maybe_schedule_telethon_profile_photo_check(user)
        maybe_schedule_telethon_profile_photo_check(user)
        task.delay.assert_called_once_with(42)

    @patch(
        "apps.core.telethon_gifts.entry_self_telethon_warm",
        return_value=({"telegram_id": 1001, "username": "alice"}, "mt:9:100"),
    )
    @patch("apps.core.user_profile_photo._enqueue_raster_avatar_sync")
    @patch("apps.core.models.User")
    def test_bootstrap_does_not_enqueue_sync(self, user_model, raster, _entry):
        user = _user()
        qs = MagicMock()
        qs.only.return_value.first.return_value = user
        user_model.objects.filter.return_value = qs
        out = run_telethon_profile_photo_check(42)
        self.assertTrue(out.get("bootstrapped"))
        raster.assert_not_called()
        self.assertEqual(cache.get(f"{_TELETHON_PHOTO_FP_PREFIX}42"), "mt:9:100")
        _entry.assert_called_once()

    @patch(
        "apps.core.telethon_gifts.entry_self_telethon_warm",
        return_value=({"telegram_id": 1001, "username": "alice"}, "mt:10:200"),
    )
    @patch("apps.core.user_profile_photo._enqueue_raster_avatar_sync")
    @patch("apps.core.models.User")
    def test_change_enqueues_raster_sync(self, user_model, raster, _entry):
        user = _user()
        qs = MagicMock()
        qs.only.return_value.first.return_value = user
        user_model.objects.filter.return_value = qs
        cache.set(f"{_TELETHON_PHOTO_FP_PREFIX}42", "mt:9:100", timeout=3600)
        out = run_telethon_profile_photo_check(42)
        self.assertTrue(out.get("changed"))
        raster.assert_called_once_with(user)