"""Profile photo URL helpers and Fragment placeholder handling."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.core.user_profile_photo import (
    _apply_photo_sync_from_recipient_info,
    is_non_fetchable_photo_url,
    normalize_photo_revision,
)


class ProfilePhotoUrlTests(SimpleTestCase):
    def test_non_fetchable_data_url(self):
        raw = "data:image/svg+xml;base64,PHN2Zy8+"
        self.assertTrue(is_non_fetchable_photo_url(raw))
        self.assertEqual(normalize_photo_revision(raw), "")

    def test_http_userpic_revision(self):
        url = "https://t.me/i/userpic/320/abc123token.svg"
        self.assertFalse(is_non_fetchable_photo_url(url))
        self.assertEqual(normalize_photo_revision(url), "abc123token")


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)
class FragmentPlaceholderSyncTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def _user(self, **kwargs):
        data = dict(
            id=7,
            telegram_id=99,
            telegram_username="alice",
            telegram_photo_revision="",
            profile_photo=None,
        )
        data.update(kwargs)
        return SimpleNamespace(**data)

    @patch("apps.core.user_profile_photo._has_stored_photo", return_value=False)
    @patch("apps.core.tasks.sync_user_profile_photo_task")
    def test_fragment_data_placeholder_enqueues_raster_not_http(self, sync_task, _has_photo):
        user = self._user()
        info = {"photo_url": "data:image/svg+xml;base64,AAA"}
        _apply_photo_sync_from_recipient_info(user, info)
        sync_task.delay.assert_called_once()
        args = sync_task.delay.call_args[0]
        self.assertEqual(args[0], 7)
        self.assertEqual(args[1], "raster")
        self.assertIsNone(args[2])

    @patch("apps.core.user_profile_photo._has_stored_photo", return_value=True)
    @patch("apps.core.user_profile_photo._stored_photo_name", return_value="avatars/u7.webp")
    @patch("apps.core.tasks.sync_user_profile_photo_task")
    def test_fragment_placeholder_skips_when_webp_stored(self, sync_task, _name, _has_photo):
        user = self._user()
        _apply_photo_sync_from_recipient_info(
            user,
            {"photo_url": "data:image/svg+xml;base64,x", "photo_is_placeholder": True},
        )
        sync_task.delay.assert_not_called()

    @patch("apps.core.user_profile_photo._has_stored_photo", return_value=True)
    @patch("apps.core.user_profile_photo._stored_photo_name", return_value="u7.svg")
    @patch("apps.core.tasks.sync_user_profile_photo_task")
    def test_fragment_placeholder_retries_when_legacy_svg(self, sync_task, _name, _has_photo):
        user = self._user()
        _apply_photo_sync_from_recipient_info(
            user,
            {"photo_is_placeholder": True, "photo_url": "data:image/svg+xml;base64,x"},
        )
        sync_task.delay.assert_called_once()