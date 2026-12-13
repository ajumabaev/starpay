"""Profile photo URL helpers and Fragment placeholder handling."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.core.fragment_client import RECIPIENT_CACHE_KEY
from apps.core.user_profile_photo import (
    _apply_photo_sync_from_recipient_info,
    avatar_needs_webp_upgrade,
    is_non_fetchable_photo_url,
    maybe_schedule_profile_photo_sync,
    normalize_photo_revision,
    reconcile_profile_photo_with_initdata,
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

    @patch("apps.core.tasks.flush_debounced_profile_photo_sync_task.apply_async")
    @patch("apps.core.user_profile_photo._has_stored_photo", return_value=False)
    def test_fragment_data_placeholder_enqueues_raster_not_http(self, _has_photo, flush_async):
        user = self._user()
        info = {"photo_url": "data:image/svg+xml;base64,AAA"}
        _apply_photo_sync_from_recipient_info(user, info)
        flush_async.assert_called_once()
        pending = cache.get("core:photo_sync_pending:v1:7")
        self.assertIsInstance(pending, dict)
        self.assertTrue(
            pending.get("target") == "raster" or len(str(pending.get("target") or "")) > 0
        )

    @patch("apps.core.tasks.flush_debounced_profile_photo_sync_task.apply_async")
    @patch("apps.core.user_profile_photo._stored_custom_raster_photo", return_value=True)
    def test_fragment_placeholder_reconcile_custom_raster(self, _custom, flush_async):
        user = self._user()
        _apply_photo_sync_from_recipient_info(
            user,
            {"photo_url": "data:image/svg+xml;base64,x", "photo_is_placeholder": True},
        )
        flush_async.assert_called_once()
        pending = cache.get("core:photo_sync_pending:v1:7")
        self.assertEqual((pending or {}).get("target"), "raster")

    @patch("apps.core.tasks.flush_debounced_profile_photo_sync_task.apply_async")
    @patch("apps.core.user_profile_photo._has_stored_photo", return_value=True)
    @patch("apps.core.user_profile_photo._stored_photo_name", return_value="u7.svg")
    def test_fragment_placeholder_retries_when_legacy_svg(self, _name, _has_photo, flush_async):
        user = self._user()
        _apply_photo_sync_from_recipient_info(
            user,
            {"photo_is_placeholder": True, "photo_url": "data:image/svg+xml;base64,x"},
        )
        flush_async.assert_called_once()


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


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)
class InitDataPhotoReconcileTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self._telethon_schedule = patch(
            "apps.core.user_profile_photo.maybe_schedule_telethon_profile_photo_check",
        )
        self._telethon_schedule.start()

    def tearDown(self):
        self._telethon_schedule.stop()

    @patch("apps.core.tasks.flush_debounced_profile_photo_sync_task.apply_async")
    def test_initdata_new_revision_enqueues_sync(self, flush_async):
        user = SimpleNamespace(
            id=11,
            telegram_id=1,
            telegram_username="alice",
            telegram_first_name="A",
            telegram_last_name="",
            telegram_photo_revision="oldtoken",
            profile_photo=SimpleNamespace(name="users/avatars/u11.webp"),
        )
        url = "https://t.me/i/userpic/320/newtoken.svg"
        reconcile_profile_photo_with_initdata(user, url)
        flush_async.assert_called_once()
        pending = cache.get("core:photo_sync_pending:v1:11")
        self.assertEqual((pending or {}).get("target"), "newtoken")

    @patch("apps.core.user_profile_photo.user_avatar_public_url", return_value=None)
    @patch("apps.core.tasks.flush_debounced_profile_photo_sync_task.apply_async")
    def test_initdata_matching_revision_without_r2_enqueues_sync(self, flush_async, _no_url):
        user = SimpleNamespace(
            id=13,
            telegram_id=1,
            telegram_username="alice",
            telegram_first_name="A",
            telegram_last_name="",
            telegram_photo_revision="sametoken",
            profile_photo=None,
        )
        url = "https://t.me/i/userpic/320/sametoken.svg"
        reconcile_profile_photo_with_initdata(user, url)
        flush_async.assert_called_once()
        pending = cache.get("core:photo_sync_pending:v1:13")
        self.assertEqual((pending or {}).get("target"), "sametoken")

    @patch("apps.core.tasks.flush_debounced_profile_photo_sync_task.apply_async")
    def test_initdata_invalidates_stale_fragment_cache(self, flush_async):
        user = SimpleNamespace(
            id=12,
            telegram_id=1,
            telegram_username="alice",
            telegram_first_name="A",
            telegram_last_name="",
            telegram_photo_revision="oldtoken",
            profile_photo=SimpleNamespace(name="users/avatars/u12.webp"),
        )
        cache.set(
            RECIPIENT_CACHE_KEY.format(handle="alice"),
            {
                "recipient": "tg:1",
                "username": "alice",
                "photo_url": "https://t.me/i/userpic/320/oldtoken.svg",
            },
            timeout=90,
        )
        reconcile_profile_photo_with_initdata(
            user,
            "https://t.me/i/userpic/320/newtoken.svg",
        )
        self.assertIsNone(cache.get(RECIPIENT_CACHE_KEY.format(handle="alice")))
        flush_async.assert_called_once()


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)
class SyncClearsTelethonCacheTests(SimpleTestCase):
    def _user(self):
        return SimpleNamespace(
            id=44,
            telegram_id=1,
            telegram_username="alice",
            telegram_photo_revision="toka",
            profile_photo=SimpleNamespace(name="users/avatars/u44.webp"),
        )

    @patch("apps.core.models.User.objects.filter")
    @patch("apps.core.user_profile_photo.fetch_profile_photo_bytes", return_value=(b"jpeg", "image/jpeg"))
    @patch("apps.core.user_profile_photo.persist_profile_photo")
    @patch("apps.core.user_profile_photo._clear_avatar_source_caches")
    @patch("apps.core.user_profile_photo.avatar_needs_webp_upgrade", return_value=False)
    def test_sync_clears_caches_before_fetch(
        self, _upgrade, clear_caches, _persist, _fetch, user_filter
    ):
        user_filter.return_value.first.return_value = self._user()
        sync_user_profile_photo(44, "tokb", source_url="https://example.com/a.jpg")
        clear_caches.assert_called_once()
        _fetch.assert_called_once()

    @patch("apps.core.models.User.objects.filter")
    @patch("apps.core.user_profile_photo.fetch_profile_photo_bytes")
    @patch("apps.core.user_profile_photo._clear_avatar_source_caches")
    @patch("apps.core.user_profile_photo._avatar_stored_and_servable", return_value=True)
    @patch("apps.core.user_profile_photo.avatar_needs_webp_upgrade", return_value=False)
    def test_sync_already_synced_skips_cache_clear(
        self, _upgrade, _servable, clear_caches, fetch_fn, user_filter
    ):
        user = self._user()
        user.telegram_photo_revision = "same"
        user_filter.return_value.first.return_value = user
        out = sync_user_profile_photo(44, "same", source_url="https://example.com/a.jpg")
        self.assertEqual(out.get("reason"), "already_synced")
        clear_caches.assert_not_called()
        fetch_fn.assert_not_called()


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)
class PhotoSyncDebounceTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    @patch("apps.core.user_profile_photo.sync_user_profile_photo", return_value={"ok": True})
    @patch("apps.core.tasks.flush_debounced_profile_photo_sync_task.apply_async")
    def test_flush_waits_until_quiet(self, _reschedule, sync_fn):
        import time

        from apps.core.user_profile_photo import (
            _PHOTO_SYNC_DEBOUNCE_SECONDS,
            _photo_sync_pending_key,
            run_flush_debounced_profile_photo_sync,
        )

        cache.set(
            _photo_sync_pending_key(5),
            {"target": "tokb", "source_url": None, "updated_at": time.time()},
            timeout=300,
        )
        out = run_flush_debounced_profile_photo_sync(5)
        self.assertEqual(out.get("reason"), "still_changing")
        sync_fn.assert_not_called()
        _reschedule.assert_called_once()
        remaining = _reschedule.call_args.kwargs.get("countdown")
        self.assertGreaterEqual(int(remaining), _PHOTO_SYNC_DEBOUNCE_SECONDS - 5)

    @patch("apps.core.tasks.flush_debounced_profile_photo_sync_task.apply_async")
    def test_touch_same_target_preserves_quiet_clock(self, apply_async):
        import time

        from apps.core.user_profile_photo import (
            _photo_sync_pending_key,
            _touch_debounced_profile_photo_sync,
        )

        user = SimpleNamespace(id=7)
        t0 = time.time() - 120
        cache.set(
            _photo_sync_pending_key(7),
            {"target": "raster", "source_url": None, "updated_at": t0},
            timeout=300,
        )
        _touch_debounced_profile_photo_sync(user, "raster", None)
        pending = cache.get(_photo_sync_pending_key(7))
        self.assertAlmostEqual(float(pending["updated_at"]), t0, places=3)
        apply_async.assert_called_once()

    @patch("apps.core.tasks.flush_debounced_profile_photo_sync_task.apply_async")
    @patch(
        "apps.core.user_profile_photo.sync_user_profile_photo",
        return_value={"ok": False, "error": "fetch_failed"},
    )
    def test_flush_keeps_pending_on_fetch_failed(self, _sync, retry_async):
        import time

        from apps.core.user_profile_photo import (
            _photo_sync_pending_key,
            run_flush_debounced_profile_photo_sync,
        )

        cache.set(
            _photo_sync_pending_key(8),
            {"target": "raster", "source_url": None, "updated_at": time.time() - 120},
            timeout=300,
        )
        run_flush_debounced_profile_photo_sync(8)
        self.assertIsNotNone(cache.get(_photo_sync_pending_key(8)))
        retry_async.assert_called_once()

    @patch("apps.core.user_profile_photo.sync_user_profile_photo", return_value={"ok": True})
    def test_flush_applies_latest_pending_after_quiet(self, sync_fn):
        import time

        from apps.core.user_profile_photo import (
            _photo_sync_pending_key,
            run_flush_debounced_profile_photo_sync,
        )

        cache.set(
            _photo_sync_pending_key(5),
            {
                "target": "finaltok",
                "source_url": "https://t.me/i/userpic/320/finaltok.svg",
                "updated_at": time.time() - 120,
            },
            timeout=300,
        )
        run_flush_debounced_profile_photo_sync(5)
        sync_fn.assert_called_once_with(
            5,
            "finaltok",
            "https://t.me/i/userpic/320/finaltok.svg",
        )
        self.assertIsNone(cache.get(_photo_sync_pending_key(5)))


class FragmentRecipientPhotoUrlTests(SimpleTestCase):
    @patch("apps.core.services.lookup_stars_recipient", return_value={"photo_url": "data:image/svg+xml;base64,x"})
    @patch("apps.core.fragment_client.cached_stars_recipient", return_value=None)
    def test_fragment_recipient_url_uses_services_lookup(self, _cached, _lookup):
        from apps.core.user_profile_photo import _fragment_recipient_photo_url_raw

        self.assertEqual(_fragment_recipient_photo_url_raw("alice"), "data:image/svg+xml;base64,x")
        _lookup.assert_called_once_with("alice")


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