"""Fast recipient validate: hash cache + no OAuth on blur lookup."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.core.fragment_client import (
    FRAGMENT_HASH_CACHE_KEY,
    _fragment_hash_cached,
    invalidate_fragment_hash_cache,
    validate_premium_recipient,
    validate_stars_recipient,
)
from apps.core.outbound_proxy import FragmentHttpBlocked


@override_settings(
    CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "recipient-validate-speed",
        }
    }
)
class FragmentHashCacheTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    def test_hash_cache_hit_skips_second_fetch(self):
        async def _run():
            with patch(
                "apps.core.fragment_client._fetch_fragment_hash_live",
                new_callable=AsyncMock,
                return_value="abc123hash",
            ) as fetch:
                first = await _fragment_hash_cached({}, {}, "https://fragment.com/stars", 8.0)
                second = await _fragment_hash_cached({}, {}, "https://fragment.com/premium", 8.0)
            self.assertEqual(first, "abc123hash")
            self.assertEqual(second, "abc123hash")
            self.assertEqual(fetch.await_count, 1)
            self.assertEqual(cache.get(FRAGMENT_HASH_CACHE_KEY), "abc123hash")

        asyncio.run(_run())

    def test_hash_fetch_failure_clears_cache(self):
        async def _run():
            cache.delete(FRAGMENT_HASH_CACHE_KEY)
            with patch(
                "apps.core.fragment_client._fetch_fragment_hash_live",
                new_callable=AsyncMock,
                side_effect=FragmentHttpBlocked(403, "hash", "blocked"),
            ):
                with self.assertRaises(FragmentHttpBlocked):
                    await _fragment_hash_cached({}, {}, "https://fragment.com/stars", 8.0)

        asyncio.run(_run())
        self.assertIsNone(cache.get(FRAGMENT_HASH_CACHE_KEY))

    def test_hash_timeout_serves_last_good(self):
        from apps.core.fragment_client import FRAGMENT_HASH_LAST_GOOD_KEY

        async def _run():
            cache.delete(FRAGMENT_HASH_CACHE_KEY)
            cache.set(FRAGMENT_HASH_LAST_GOOD_KEY, "stalehash", timeout=600)
            with patch(
                "apps.core.fragment_client._fetch_fragment_hash_live",
                new_callable=AsyncMock,
                side_effect=TimeoutError("curl: (28) Operation timed out"),
            ) as fetch:
                value = await _fragment_hash_cached({}, {}, "https://fragment.com/stars", 8.0)
            self.assertEqual(value, "stalehash")
            self.assertGreaterEqual(fetch.await_count, 1)

        asyncio.run(_run())

    def test_invalidate_fragment_hash_cache(self):
        cache.set(FRAGMENT_HASH_CACHE_KEY, "x", timeout=90)
        invalidate_fragment_hash_cache()
        self.assertIsNone(cache.get(FRAGMENT_HASH_CACHE_KEY))


@override_settings(
    CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "recipient-validate-auth",
        }
    }
)
class ValidateNoOAuthTests(SimpleTestCase):
    def test_stars_validate_disables_auto_auth(self):
        with patch(
            "apps.core.fragment_client._run_with_client",
            return_value={
                "username": "alice",
                "name": "Alice",
                "recipient": "ok",
                "photo_url": None,
                "myself": False,
            },
        ) as run:
            out = validate_stars_recipient("alice")
        self.assertEqual(out["username"], "alice")
        self.assertFalse(run.call_args.kwargs.get("allow_auto_auth"))
        self.assertTrue(run.call_args.kwargs.get("require_cookies"))

    def test_premium_validate_disables_auto_auth(self):
        with patch(
            "apps.core.fragment_client._run_with_client",
            return_value={
                "username": "bobby",
                "name": "Bob",
                "recipient": "ok",
                "photo_url": None,
                "myself": False,
            },
        ) as run:
            out = validate_premium_recipient("bobby", months=3)
        self.assertEqual(out["username"], "bobby")
        self.assertFalse(run.call_args.kwargs.get("allow_auto_auth"))
        self.assertTrue(run.call_args.kwargs.get("require_cookies"))
