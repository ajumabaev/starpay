"""Fragment auto-login: one poll, lock, cooldown — notify only after failure."""

from __future__ import annotations

from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.core.exceptions import ClientError
from apps.core.fragment_client import (
    AUTH_COOLDOWN_KEY,
    AUTH_LOCK_KEY,
    _is_fragment_auth_expiry,
    _map_fragment_error,
    _run_with_client,
    _try_auto_authenticate,
    probe_fragment_session,
)
from apps.core.outbound_proxy import FragmentHttpBlocked, fragment_http_error_for_status


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)
class FragmentExpiryClassificationTests(SimpleTestCase):
    def test_http_500_with_cookie_wording_is_not_expiry(self):
        class FragmentPageError(Exception):
            pass

        exc = FragmentPageError(
            "Fragment returned HTTP 500 for https://fragment.com. "
            "Cookies may be invalid or expired."
        )
        self.assertFalse(_is_fragment_auth_expiry(exc))
        self.assertEqual(_map_fragment_error(exc).code, "FRAGMENT_BLOCKED")

    def test_curl_timeout_is_not_expiry(self):
        exc = RuntimeError(
            "Failed to perform, curl: (28) Connection timed out after 30000 milliseconds."
        )
        self.assertFalse(_is_fragment_auth_expiry(exc))
        self.assertEqual(_map_fragment_error(exc).code, "FRAGMENT_BLOCKED")

    def test_waf_block_is_not_expiry(self):
        blocked = FragmentHttpBlocked(403, "updateStarsPrices", "<html>")
        self.assertFalse(_is_fragment_auth_expiry(blocked))
        self.assertEqual(_map_fragment_error(blocked).code, "FRAGMENT_BLOCKED")

    def test_cookie_error_without_http_is_expiry(self):
        class CookieError(Exception):
            pass

        exc = CookieError("cookies may be invalid")
        self.assertTrue(_is_fragment_auth_expiry(exc))
        self.assertEqual(_map_fragment_error(exc).code, "FRAGMENT_AUTH_REQUIRED")

    def test_cookie_error_http_500_is_not_expiry(self):
        class CookieError(Exception):
            pass

        exc = CookieError(
            "Fragment returned HTTP 500 for https://fragment.com. "
            "Cookies may be invalid or expired."
        )
        self.assertFalse(_is_fragment_auth_expiry(exc))
        self.assertEqual(_map_fragment_error(exc).code, "FRAGMENT_BLOCKED")

    def test_landing_5xx_maps_to_blocked(self):
        err = fragment_http_error_for_status(500, "https://fragment.com", "oops")
        self.assertIsInstance(err, FragmentHttpBlocked)
        self.assertFalse(_is_fragment_auth_expiry(err))

    def test_landing_401_is_expiry_when_cookie_error_available(self):
        err = fragment_http_error_for_status(401, "https://fragment.com")
        if isinstance(err, FragmentHttpBlocked):
            self.skipTest("FragmentAPI CookieError not importable")
        self.assertTrue(_is_fragment_auth_expiry(err))


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)
class FragmentAutoAuthTests(SimpleTestCase):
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

    def test_failed_auto_auth_notifies_after_failure_and_sets_cooldown(self):
        with patch(
            "apps.core.fragment_client.authenticate",
            side_effect=ClientError("FRAGMENT_AUTH_TIMEOUT", "no confirm", 504),
        ):
            with patch("apps.core.fragment_client._notify_fragment_auth_required") as notify:
                with self.assertRaises(ClientError) as ctx:
                    _try_auto_authenticate()
        self.assertEqual(ctx.exception.code, "FRAGMENT_AUTH_TIMEOUT")
        self.assertTrue(cache.get(AUTH_COOLDOWN_KEY))
        notify.assert_called_once()

        with patch("apps.core.fragment_client.authenticate") as auth:
            with patch("apps.core.fragment_client._notify_fragment_auth_required") as notify2:
                with self.assertRaises(ClientError) as ctx:
                    _try_auto_authenticate()
        self.assertEqual(ctx.exception.code, "FRAGMENT_AUTH_REQUIRED")
        auth.assert_not_called()
        notify2.assert_not_called()

    def test_does_not_notify_until_reauth_fails(self):
        order = []

        def _auth():
            order.append("auth")
            raise ClientError("FRAGMENT_AUTH_TIMEOUT", "no confirm", 504)

        def _notify(**_kwargs):
            order.append("notify")

        with patch("apps.core.fragment_client.authenticate", side_effect=_auth):
            with patch("apps.core.fragment_client._notify_fragment_auth_required", side_effect=_notify):
                with self.assertRaises(ClientError):
                    _try_auto_authenticate()
        self.assertEqual(order, ["auth", "notify"])

    def test_successful_auto_auth_does_not_notify(self):
        with patch("apps.core.fragment_client.authenticate", return_value={"stel_token": "x"}):
            with patch("apps.core.fragment_client._notify_fragment_auth_required") as notify:
                _try_auto_authenticate()
        notify.assert_not_called()
        self.assertFalse(cache.get(AUTH_COOLDOWN_KEY))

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
                    result = _run_with_client(_fn, require_cookies=True, allow_auto_auth=True)
        self.assertEqual(result, "ok")
        self.assertEqual(calls["n"], 2)
        auto.assert_called_once()

    def test_http_500_does_not_trigger_reauth_even_on_fulfill(self):
        class FragmentPageError(Exception):
            pass

        def _fn(_client):
            raise FragmentPageError(
                "Fragment returned HTTP 500 for https://fragment.com. "
                "Cookies may be invalid or expired."
            )

        with patch(
            "apps.core.fragment_client._client_kwargs",
            return_value={"cookies": {"stel_token": "x"}},
        ):
            with patch("apps.core.fragment_client._run", side_effect=lambda coro: _fn(None)):
                with patch("apps.core.fragment_client._try_auto_authenticate") as auto:
                    with self.assertRaises(ClientError) as ctx:
                        _run_with_client(_fn, require_cookies=True, allow_auto_auth=True)
        self.assertEqual(ctx.exception.code, "FRAGMENT_BLOCKED")
        auto.assert_not_called()

    def test_quotes_never_start_oauth(self):
        class CookieError(Exception):
            pass

        def _fn(_client):
            raise CookieError("cookies may be invalid")

        with patch(
            "apps.core.fragment_client._client_kwargs",
            return_value={"cookies": {"stel_token": "x"}},
        ):
            with patch("apps.core.fragment_client._run", side_effect=lambda coro: _fn(None)):
                with patch("apps.core.fragment_client._try_auto_authenticate") as auto:
                    with self.assertRaises(ClientError) as ctx:
                        _run_with_client(_fn, require_cookies=True, allow_auto_auth=False)
        self.assertEqual(ctx.exception.code, "FRAGMENT_AUTH_REQUIRED")
        auto.assert_not_called()

    def test_cooldown_does_not_block_successful_purchase_with_old_cookies(self):
        cache.set(AUTH_COOLDOWN_KEY, "FRAGMENT_AUTH_TIMEOUT", timeout=600)

        def _fn(_client):
            return "bought"

        with patch(
            "apps.core.fragment_client._client_kwargs",
            return_value={"cookies": {"stel_token": "x"}},
        ):
            with patch("apps.core.fragment_client._run", side_effect=lambda coro: _fn(None)):
                with patch("apps.core.fragment_client._try_auto_authenticate") as auto:
                    result = _run_with_client(_fn, require_cookies=True, allow_auto_auth=True)
        self.assertEqual(result, "bought")
        auto.assert_not_called()

    def test_cooldown_maps_http_500_to_blocked_not_auth(self):
        cache.set(AUTH_COOLDOWN_KEY, "FRAGMENT_AUTH_TIMEOUT", timeout=600)

        class FragmentPageError(Exception):
            pass

        def _fn(_client):
            raise FragmentPageError(
                "Fragment returned HTTP 500 for https://fragment.com. "
                "Cookies may be invalid or expired."
            )

        with patch(
            "apps.core.fragment_client._client_kwargs",
            return_value={"cookies": {"stel_token": "x"}},
        ):
            with patch("apps.core.fragment_client._run", side_effect=lambda coro: _fn(None)):
                with patch("apps.core.fragment_client._try_auto_authenticate") as auto:
                    with self.assertRaises(ClientError) as ctx:
                        _run_with_client(_fn, require_cookies=True, allow_auto_auth=True)
        self.assertEqual(ctx.exception.code, "FRAGMENT_BLOCKED")
        auto.assert_not_called()

    def test_cooldown_skips_oauth_and_keeps_cookie_error_mapping(self):
        cache.set(AUTH_COOLDOWN_KEY, "FRAGMENT_AUTH_TIMEOUT", timeout=600)

        class CookieError(Exception):
            pass

        def _fn(_client):
            raise CookieError("cookies may be invalid")

        with patch(
            "apps.core.fragment_client._client_kwargs",
            return_value={"cookies": {"stel_token": "x"}},
        ):
            with patch("apps.core.fragment_client._run", side_effect=lambda coro: _fn(None)):
                with patch("apps.core.fragment_client._try_auto_authenticate") as auto:
                    with self.assertRaises(ClientError) as ctx:
                        _run_with_client(_fn, require_cookies=True, allow_auto_auth=True)
        self.assertEqual(ctx.exception.code, "FRAGMENT_AUTH_REQUIRED")
        self.assertNotIn("auto-login recently failed", ctx.exception.client_message)
        auto.assert_not_called()

    def test_probe_uses_search_recipient_without_oauth(self):
        wallet = type(
            "Wallet",
            (),
            {"mnemonic": "word " * 12, "fragment_cookies": {"stel_token": "x"}},
        )()

        with patch("apps.core.fragment_client._wallet_row", return_value=wallet):
            with patch(
                "apps.core.fragment_client._run_with_client",
                return_value=True,
            ) as run:
                result = probe_fragment_session()
        self.assertTrue(result["ok"])
        run.assert_called_once()
        self.assertTrue(run.call_args.kwargs.get("require_cookies"))
        self.assertFalse(run.call_args.kwargs.get("allow_auto_auth"))
        import inspect

        self.assertIn("searchStarsRecipient", inspect.getsource(run.call_args.args[0]))

    def test_probe_maps_blocked_without_calling_session_ok(self):
        wallet = type(
            "Wallet",
            (),
            {"mnemonic": "word " * 12, "fragment_cookies": {"stel_token": "x"}},
        )()

        with patch("apps.core.fragment_client._wallet_row", return_value=wallet):
            with patch(
                "apps.core.fragment_client._run_with_client",
                side_effect=ClientError(
                    "FRAGMENT_BLOCKED",
                    "Fragment temporarily blocked this request — try again shortly",
                    502,
                ),
            ):
                result = probe_fragment_session()
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "FRAGMENT_BLOCKED")
