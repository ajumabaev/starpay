"""Profile photo URL helpers and Fragment placeholder handling."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.core.user_profile_photo import (
    _apply_photo_sync_from_recipient_info,
    avatar_needs_webp_upgrade,
    is_non_fetchable_photo_url,
    maybe_schedule_profile_photo_sync,
    normalize_photo_revision,
    sync_user_profile_photo,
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


class AvatarWebpUpgradeTests(SimpleTestCase):
    def test_svg_on_storage_needs_webp_upgrade(self):
        user = SimpleNamespace(profile_photo=SimpleNamespace(name="users/avatars/u3.svg"))
        self.assertTrue(avatar_needs_webp_upgrade(user))

    def test_webp_with_thumb_does_not_need_upgrade(self):
        user = SimpleNamespace(
            id=3,
            profile_photo=SimpleNamespace(name="users/avatars/u3.webp"),
        )
        with patch("django.core.files.storage.default_storage.exists", return_value=True):
            with patch(
                "apps.core.user_profile_photo._stored_photo_name",
                return_value="users/avatars/u3.webp",
            ):
                self.assertFalse(avatar_needs_webp_upgrade(user))


class SyncSvgProfilePhotoTests(SimpleTestCase):
    @patch("apps.core.models.User")
    @patch("apps.core.user_profile_photo.upgrade_user_avatar_webp_from_storage")
    def test_sync_does_not_skip_legacy_svg_when_revision_unchanged(self, upgrade, user_model):
        user = SimpleNamespace(
            id=9,
            telegram_id=1,
            telegram_username="bob",
            telegram_photo_revision="abc",
            profile_photo=SimpleNamespace(name="users/avatars/u9.svg"),
        )
        user_model.objects.filter.return_value.first.return_value = user
        upgrade.return_value = {"ok": True, "user_id": 9, "upgraded": True}

        result = sync_user_profile_photo(9, "abc", source_url="data:image/svg+xml;base64,x")

        upgrade.assert_called_once_with(user)
        self.assertTrue(result.get("upgraded"))
        self.assertNotEqual(result.get("reason"), "already_synced")


class WidgetLoginAvatarScheduleTests(SimpleTestCase):
    @patch("apps.core.user_profile_photo.clear_user_profile_photo")
    @patch("apps.core.user_profile_photo._enqueue_raster_avatar_sync")
    @patch("apps.core.user_profile_photo._has_stored_photo", return_value=False)
    def test_empty_photo_url_with_username_enqueues_raster(self, _has, raster, clear):
        user = SimpleNamespace(
            id=3,
            telegram_id=99,
            telegram_username="alice",
            telegram_photo_revision="",
            profile_photo=None,
        )
        maybe_schedule_profile_photo_sync(user, {"photo_url": "", "id": 99})
        raster.assert_called_once()
        clear.assert_not_called()


class FragmentPhotoHtmlParseTests(SimpleTestCase):
    def test_data_svg_placeholder_extracted(self):
        from apps.core.fragment_client import _photo_url_from_fragment_html

        html = (
            '<img src="data:image/svg+xml;base64,PHN2Zy8+" '
            'class="tm-stars-recipient-photo"/>'
        )
        url = _photo_url_from_fragment_html(html)
        self.assertTrue(url and url.startswith("data:image/svg+xml"))