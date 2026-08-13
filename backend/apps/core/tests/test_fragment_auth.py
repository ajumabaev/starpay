"""Fragment auto-login: one poll, lock, cooldown — no OAuth storm."""

from __future__ import annotations

from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings

from apps.core.exceptions import ClientError
from apps.core.fragment_client import (
    AUTH_COOLDOWN_KEY,
    AUTH_LOCK_KEY,
    _run_with_client,
    _try_auto_authenticate,
)


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)
class FragmentAutoAuthTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_cooldown_skips_authenticate(self):
        cache.set(AUTH_COOLDOWN_KEY, "FRAGMENT_AUTH_TIMEOUT", timeout=600)
        with patch("apps.core.fragment_client.authenticate") as auth:
            with self.assertRaises(ClientError) as ctx:
                _try_auto_authenticate()
        self.assertEqual(ctx.exception.code, "FRAGMENT_AUTH_REQUIRED")
        auth.assert_not_called()

    def test_lock_skips_second_poll(self):
        cache.set(AUTH_LOCK_KEY, "1", timeout=90)
        with patch("apps.core.fragment_client.authenticate") as auth:
            with self.assertRaises(ClientError) as ctx:
                _try_auto_authenticate()
        self.assertEqual(ctx.exception.code, "FRAGMENT_AUTH_IN_PROGRESS")
        auth.assert_not_called()

    def test_failed_auto_auth_sets_cooldown(self):
        with patch(
            "apps.core.fragment_client.authenticate",
            side_effect=ClientError("FRAGMENT_AUTH_TIMEOUT", "no confirm", 504),
        ):
            with patch("apps.core.fragment_client._notify_fragment_auth_required"):
                with self.assertRaises(ClientError) as ctx:
                    _try_auto_authenticate()
        self.assertEqual(ctx.exception.code, "FRAGMENT_AUTH_TIMEOUT")
        self.assertTrue(cache.get(AUTH_COOLDOWN_KEY))

        with patch("apps.core.fragment_client.authenticate") as auth:
            with self.assertRaises(ClientError) as ctx:
                _try_auto_authenticate()
        self.assertEqual(ctx.exception.code, "FRAGMENT_AUTH_REQUIRED")
        auth.assert_not_called()

    def test_run_with_client_retries_once_after_auto_auth(self):
        class CookieError(Exception):
            pass

        calls = {"n": 0}

        def _fn(_client):
            calls["n"] += 1
            if calls["n"] == 1:
                raise CookieError("cookies may be invalid")
            return "ok"

        with patch(
            "apps.core.fragment_client._client_kwargs",
            return_value={"cookies": {"stel_token": "x"}},
        ):
            with patch("apps.core.fragment_client._run", side_effect=lambda coro: _fn(None)):
                with patch("apps.core.fragment_client._try_auto_authenticate") as auto:
                    result = _run_with_client(_fn, require_cookies=True)
        self.assertEqual(result, "ok")
        self.assertEqual(calls["n"], 2)
        auto.assert_called_once()
