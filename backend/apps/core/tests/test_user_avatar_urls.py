"""Public avatar URLs are omitted until R2 thumb/preview exists."""

from unittest.mock import patch

from django.test import SimpleTestCase


class UserAvatarPublicUrlTests(SimpleTestCase):
    def test_leaderboard_url_none_without_stored_thumb(self):
        from apps.core.user_profile_photo import user_avatar_leaderboard_url

        user = type(
            "U",
            (),
            {
                "id": 42,
                "telegram_id": 999,
                "telegram_photo_revision": "abc",
                "profile_photo": type("F", (), {"name": ""})(),
            },
        )()

        with patch(
            "apps.core.user_profile_photo._has_stored_photo",
            return_value=False,
        ):
            self.assertIsNone(user_avatar_leaderboard_url(user))

        with patch(
            "apps.core.user_profile_photo._has_stored_photo",
            return_value=True,
        ), patch("django.core.files.storage.default_storage.exists", return_value=False):
            self.assertIsNone(user_avatar_leaderboard_url(user))