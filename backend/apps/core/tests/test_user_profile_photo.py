"""Telegram profile photo revision + scheduling."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.core.user_profile_photo import (
    fetch_profile_photo_bytes,
    normalize_photo_revision,
    maybe_schedule_profile_photo_sync,
    user_avatar_api_path,
    user_avatar_public_url,
)


class NormalizePhotoRevisionTests(SimpleTestCase):
    def test_empty_when_no_url(self):
        self.assertEqual(normalize_photo_revision(None), "")
        self.assertEqual(normalize_photo_revision(""), "")
        self.assertEqual(normalize_photo_revision("   "), "")

    def test_userpic_token(self):
        url = "https://t.me/i/userpic/320/AbCdEfGhIjKl.svg"
        self.assertEqual(normalize_photo_revision(url), "AbCdEfGhIjKl")

    def test_fallback_path_tail(self):
        self.assertEqual(normalize_photo_revision("https://cdn.example/x/y/photo123.jpg"), "photo123.jpg")


class FetchProfilePhotoBytesTests(SimpleTestCase):
    def test_prefers_bot_jpeg_over_telegram_userpic_svg(self):
        svg_url = "https://t.me/i/userpic/320/AbCdEfGhIjKl.svg"
        jpeg = b"\xff\xd8\xff\xe0" + b"\x00" * 20

        with patch("apps.core.user_profile_photo._download_url") as dl:
            with patch("apps.core.user_profile_photo._raster_profile_photo_sources", return_value=(jpeg, "image/jpeg")):
                out = fetch_profile_photo_bytes(
                    telegram_id=123,
                    telegram_username="alice",
                    source_url=svg_url,
                )
        self.assertEqual(out, (jpeg, "image/jpeg"))
        dl.assert_not_called()

    def test_falls_back_to_userpic_svg_when_no_raster(self):
        svg_url = "https://t.me/i/userpic/320/AbCdEfGhIjKl.svg"
        svg_body = b"<svg xmlns='http://www.w3.org/2000/svg'></svg>"

        with patch(
            "apps.core.user_profile_photo._raster_profile_photo_sources",
            return_value=None,
        ):
            with patch("apps.core.user_profile_photo._download_url", return_value=svg_body):
                out = fetch_profile_photo_bytes(
                    telegram_id=123,
                    telegram_username="alice",
                    source_url=svg_url,
                )
        self.assertIsNotNone(out)
        data, ct = out
        self.assertEqual(data, svg_body)
        self.assertEqual(ct, "image/svg+xml")


class UserAvatarPathTests(SimpleTestCase):
    def test_cdn_when_file_on_r2(self):
        user = SimpleNamespace(
            id=3,
            telegram_photo_revision="rev1",
            profile_photo=SimpleNamespace(name="users/avatars/u3.jpg"),
            telegram_id=11,
        )

        def exists(name):
            return name == "users/avatars/u3.jpg"

        with patch("django.core.files.storage.default_storage.exists", side_effect=exists):
            with patch(
                "config.storage_backends.stored_media_public_url",
                return_value="https://media.market.jumabaev.com/users/avatars/u3.jpg",
            ):
                url = user_avatar_public_url(user)
        self.assertEqual(
            url,
            "https://media.market.jumabaev.com/users/avatars/u3.jpg?v=rev1",
        )

    def test_none_without_photo(self):
        user = SimpleNamespace(id=5, telegram_photo_revision="", profile_photo=None, telegram_id=None)
        self.assertIsNone(user_avatar_api_path(user))

    def test_versioned_path(self):
        user = SimpleNamespace(id=5, telegram_photo_revision="abc", profile_photo="x", telegram_id=1)
        self.assertEqual(user_avatar_api_path(user), "/api/users/5/avatar?v=abc")

    def test_cold_user_with_telegram_id(self):
        user = SimpleNamespace(id=9, telegram_photo_revision="", profile_photo=None, telegram_id=100)
        self.assertEqual(user_avatar_api_path(user), "/api/users/9/avatar")


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)
class SchedulePhotoSyncTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_retries_when_revision_matches_but_file_missing(self):
        user = SimpleNamespace(
            id=7,
            telegram_id=99,
            telegram_photo_revision="tok",
            profile_photo=None,
            telegram_username="alice",
            save=MagicMock(),
        )
        with patch("apps.core.tasks.sync_user_profile_photo_task") as task:
            maybe_schedule_profile_photo_sync(
                user,
                {"photo_url": "https://t.me/i/userpic/320/tok.svg"},
            )
        task.delay.assert_called_once()

    def test_schedules_when_revision_changes(self):
        user = SimpleNamespace(
            id=7,
            telegram_id=99,
            telegram_photo_revision="old",
            profile_photo=None,
            telegram_username="alice",
            save=MagicMock(),
        )
        with patch("apps.core.tasks.sync_user_profile_photo_task") as task:
            maybe_schedule_profile_photo_sync(
                user,
                {"photo_url": "https://t.me/i/userpic/320/NewToken.svg"},
            )
        task.delay.assert_called_once()
        args = task.delay.call_args.args
        self.assertEqual(args[0], 7)
        self.assertEqual(args[1], "NewToken")

    def test_clears_when_photo_removed(self):
        user = SimpleNamespace(
            id=7,
            telegram_id=99,
            telegram_photo_revision="was",
            profile_photo=MagicMock(delete=MagicMock()),
            profile_photo_updated_at=None,
            save=MagicMock(),
        )
        with patch("apps.core.tasks.sync_user_profile_photo_task") as task:
            maybe_schedule_profile_photo_sync(user, {})
        task.delay.assert_not_called()
        user.save.assert_called_once()
        self.assertEqual(user.telegram_photo_revision, "")