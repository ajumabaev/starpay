"""Fragment recipient warm on app entry — must not block HTTP handlers."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.core.fragment_client import RECIPIENT_CACHE_KEY
from apps.core.user_profile_photo import maybe_refresh_profile_photo_from_fragment


def _user(**overrides):
    data = dict(
        id=7,
        telegram_username="alice",
        telegram_photo_revision="",
        profile_photo=None,
    )
    data.update(overrides)
    return SimpleNamespace(**data)


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)
class FragmentWarmOnEntryTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_maybe_refresh_enqueues_task_not_sync_lookup(self):
        user = _user()
        with (
            patch("apps.core.tasks.warm_fragment_recipient_for_user_task") as warm_task,
            patch("apps.core.tasks.telethon_profile_photo_check_task") as _tg,
            patch("apps.core.services.lookup_stars_recipient") as lookup,
        ):
            maybe_refresh_profile_photo_from_fragment(user)
        warm_task.delay.assert_called_once_with(7)
        lookup.assert_not_called()

    def test_dedupe_skips_second_enqueue(self):
        user = _user()
        with (
            patch("apps.core.tasks.warm_fragment_recipient_for_user_task") as warm_task,
            patch("apps.core.tasks.telethon_profile_photo_check_task"),
        ):
            maybe_refresh_profile_photo_from_fragment(user)
            maybe_refresh_profile_photo_from_fragment(user)
        warm_task.delay.assert_called_once()

    def test_dedupe_by_username_not_user_id(self):
        first = _user(id=1, telegram_username="alice")
        second = _user(id=99, telegram_username="alice")
        with (
            patch("apps.core.tasks.warm_fragment_recipient_for_user_task") as warm_task,
            patch("apps.core.tasks.telethon_profile_photo_check_task"),
        ):
            maybe_refresh_profile_photo_from_fragment(first)
            maybe_refresh_profile_photo_from_fragment(second)
        warm_task.delay.assert_called_once()

    def test_skips_enqueue_when_recipient_cache_warm(self):
        user = _user()
        cache.set(
            RECIPIENT_CACHE_KEY.format(handle="alice"),
            {"recipient": "tg:1", "username": "alice", "photo_url": None},
            timeout=90,
        )
        with (
            patch("apps.core.tasks.warm_fragment_recipient_for_user_task") as warm_task,
            patch("apps.core.tasks.telethon_profile_photo_check_task"),
            patch("apps.core.user_profile_photo._enqueue_raster_avatar_sync"),
        ):
            maybe_refresh_profile_photo_from_fragment(user)
        warm_task.delay.assert_not_called()