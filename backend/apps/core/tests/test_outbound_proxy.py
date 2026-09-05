"""Unit tests for outbound proxy profile builders (no network)."""

from __future__ import annotations

from django.test import SimpleTestCase, override_settings


class OutboundProxyTests(SimpleTestCase):
    @override_settings(
        DATAIMPULSE_LOGIN="diuser",
        DATAIMPULSE_PASSWORD="secret",
        DATAIMPULSE_HOST="gw.dataimpulse.com",
        DATAIMPULSE_COUNTRY="",
        FRAGMENT_HTTP_PROXY="",
        FRAGMENT_PROXY_ENABLED="",
        FRAGMENT_PROXY_PORT="823",
        TELETHON_PROXY_ENABLED="",
        TELETHON_PROXY_PORT_BASE="10000",
        TELETHON_PROXY_SESSTTL="60",
        TELETHON_PROXY_PROTOCOL="socks5",
    )
    def test_fragment_rotating_url(self):
        from apps.core.outbound_proxy import fragment_proxy_enabled, fragment_proxy_url

        self.assertTrue(fragment_proxy_enabled())
        url = fragment_proxy_url()
        assert url is not None
        self.assertTrue(url.startswith("http://"))
        self.assertIn("gw.dataimpulse.com:823", url)
        self.assertIn("diuser", url)
        self.assertNotIn(":10000", url)
        sticky = fragment_proxy_url(sticky_session="abc123")
        assert sticky is not None
        self.assertIn("session.abc123", sticky)
        self.assertIn("sessttl.", sticky)

    @override_settings(
        DATAIMPULSE_LOGIN="diuser",
        DATAIMPULSE_PASSWORD="secret",
        DATAIMPULSE_HOST="gw.dataimpulse.com",
        DATAIMPULSE_COUNTRY="",
        FRAGMENT_HTTP_PROXY="",
        FRAGMENT_PROXY_ENABLED="1",
        FRAGMENT_PROXY_PORT="823",
        FRAGMENT_PROXY_SESSTTL="45",
    )
    def test_fragment_http_blocked_not_auth_expiry(self):
        from apps.core.fragment_client import _is_fragment_auth_expiry, _map_fragment_error
        from apps.core.outbound_proxy import FragmentHttpBlocked, fragment_http_error_for_status

        blocked = FragmentHttpBlocked(403, "updateStarsPrices", "<html>")
        self.assertFalse(_is_fragment_auth_expiry(blocked))
        mapped = _map_fragment_error(blocked)
        self.assertEqual(mapped.code, "FRAGMENT_BLOCKED")
        self.assertEqual(mapped.status_code, 502)
        five_hundred = fragment_http_error_for_status(500, "https://fragment.com", "oops")
        self.assertIsInstance(five_hundred, FragmentHttpBlocked)
        self.assertFalse(_is_fragment_auth_expiry(five_hundred))

    @override_settings(
        CACHES={
            "default": {
                "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                "LOCATION": "fragment-stale-test",
            }
        }
    )
    def test_stars_quote_serves_last_good_on_live_fail(self):
        from decimal import Decimal
        from unittest.mock import patch

        from django.core.cache import cache

        from apps.core.exceptions import ClientError
        from apps.core.fragment_client import (
            STARS_PRICE_LAST_GOOD_KEY,
            get_stars_price_quote,
        )

        cache.clear()
        cache.set(
            STARS_PRICE_LAST_GOOD_KEY.format(qty=50),
            {"usd": "1.234000", "ton": "0.500000"},
            timeout=3600,
        )
        with patch(
            "apps.core.fragment_client._run_with_client",
            side_effect=ClientError("FRAGMENT_BLOCKED", "blocked", 502),
        ):
            quote = get_stars_price_quote(50)
        self.assertEqual(quote["usd"], Decimal("1.234000"))
        self.assertEqual(quote["ton"], Decimal("0.500000"))

    @override_settings(
        DATAIMPULSE_LOGIN="diuser",
        DATAIMPULSE_PASSWORD="secret",
        DATAIMPULSE_HOST="gw.dataimpulse.com",
        DATAIMPULSE_COUNTRY="uz",
        FRAGMENT_HTTP_PROXY="",
        FRAGMENT_PROXY_ENABLED="1",
        FRAGMENT_PROXY_PORT="823",
        TELETHON_PROXY_ENABLED="1",
        TELETHON_PROXY_PORT_BASE="10000",
        TELETHON_PROXY_SESSTTL="60",
        TELETHON_PROXY_PROTOCOL="socks5",
        TELETHON_PROXY_ROLES="all",
    )
    def test_telethon_sticky_differs_by_account(self):
        from apps.core.outbound_proxy import telethon_proxy_dict, telethon_sticky_port

        a = telethon_proxy_dict(1)
        b = telethon_proxy_dict(2)
        assert a is not None and b is not None
        self.assertEqual(a["proxy_type"], "socks5")
        self.assertEqual(a["port"], telethon_sticky_port(1))
        self.assertEqual(b["port"], telethon_sticky_port(2))
        self.assertNotEqual(a["port"], b["port"])
        self.assertIn("sessttl.60", a["username"])
        self.assertIn("cr.uz", a["username"])
        # Rotating Fragment port must never be used for Telethon.
        self.assertGreaterEqual(a["port"], 10000)

    @override_settings(
        DATAIMPULSE_LOGIN="diuser",
        DATAIMPULSE_PASSWORD="secret",
        TELETHON_PROXY_ENABLED="1",
        TELETHON_PROXY_ROLES="nft_parse",
        TELETHON_PROXY_PORT_BASE="10000",
        TELETHON_PROXY_SESSTTL="60",
        TELETHON_PROXY_PROTOCOL="socks5",
    )
    def test_gift_ops_skips_proxy_by_default(self):
        from types import SimpleNamespace

        from apps.core.outbound_proxy import (
            fragment_proxy_hosts,
            telethon_proxy_dict,
            _fragment_mounts,
        )

        gift = SimpleNamespace(pk=5, nft_parse=False, gift_ops=True, monitor_enabled=False)
        parse = SimpleNamespace(pk=6, nft_parse=True, gift_ops=False, monitor_enabled=False)
        dual = SimpleNamespace(pk=2, nft_parse=True, gift_ops=True, monitor_enabled=False)
        self.assertIsNone(telethon_proxy_dict(5, account=gift))
        self.assertIsNotNone(telethon_proxy_dict(6, account=parse))
        # Dual-role: purpose wins — gift/monitor stay direct; nft_parse still proxied.
        self.assertIsNone(telethon_proxy_dict(2, account=dual, purpose="gift_ops"))
        self.assertIsNone(telethon_proxy_dict(2, account=dual, purpose="monitor"))
        self.assertIsNotNone(telethon_proxy_dict(2, account=dual, purpose="nft_parse"))
        # Legacy callers without purpose still key off account flags.
        self.assertIsNotNone(telethon_proxy_dict(2, account=dual))
        mounts = _fragment_mounts("http://u:p@gw.dataimpulse.com:823")
        joined = " ".join(mounts.keys())
        self.assertNotIn("nft.fragment.com", joined)
        self.assertIn("fragment.com", joined)
        self.assertEqual(fragment_proxy_hosts(), frozenset({"fragment.com", "www.fragment.com"}))

    @override_settings(
        DATAIMPULSE_LOGIN="",
        DATAIMPULSE_PASSWORD="",
        FRAGMENT_HTTP_PROXY="",
        FRAGMENT_PROXY_ENABLED="",
        TELETHON_PROXY_ENABLED="",
    )
    def test_disabled_without_credentials(self):
        from apps.core.outbound_proxy import (
            fragment_proxy_enabled,
            fragment_proxy_url,
            telethon_proxy_dict,
            telethon_proxy_enabled,
        )

        self.assertFalse(fragment_proxy_enabled())
        self.assertIsNone(fragment_proxy_url())
        self.assertFalse(telethon_proxy_enabled())
        self.assertIsNone(telethon_proxy_dict(1, account=None))

    @override_settings(
        DATAIMPULSE_LOGIN="diuser",
        DATAIMPULSE_PASSWORD="secret",
        DATAIMPULSE_HOST="gw.dataimpulse.com",
        FRAGMENT_HTTP_PROXY="",
        FRAGMENT_PROXY_ENABLED="1",
        TELETHON_PROXY_ENABLED="1",
    )
    def test_bypass_forces_direct(self):
        from apps.core.outbound_proxy import (
            clear_proxy_bypass,
            force_proxy_bypass,
            fragment_proxy_enabled,
            is_proxy_bypassed,
            is_proxy_transport_failure,
            telethon_proxy_enabled,
        )

        clear_proxy_bypass()
        self.assertTrue(fragment_proxy_enabled())
        self.assertTrue(telethon_proxy_enabled())
        force_proxy_bypass("fragment", ttl_sec=60)
        force_proxy_bypass("telethon", ttl_sec=60)
        self.assertTrue(is_proxy_bypassed("fragment"))
        self.assertFalse(fragment_proxy_enabled())
        self.assertFalse(telethon_proxy_enabled())
        clear_proxy_bypass()
        self.assertTrue(fragment_proxy_enabled())

        self.assertTrue(
            is_proxy_transport_failure(
                RuntimeError("Failed to perform, curl: (28) Connection timed out")
            )
        )
        self.assertTrue(
            is_proxy_transport_failure(
                RuntimeError(
                    "BoringSSL SSL_read: OPENSSL_internal:WRONG_VERSION_NUMBER"
                )
            )
        )
        self.assertFalse(
            is_proxy_transport_failure(RuntimeError("cookies may be invalid or expired"))
        )

    @override_settings(
        CACHES={
            "default": {
                "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                "LOCATION": "proxy-bypass-share-test",
            }
        }
    )
    def test_bypass_shared_via_cache(self):
        from apps.core.outbound_proxy import (
            _PROXY_BYPASS_UNTIL,
            clear_proxy_bypass,
            force_proxy_bypass,
            is_proxy_bypassed,
        )

        clear_proxy_bypass("fragment")
        force_proxy_bypass("fragment", ttl_sec=60)
        # Simulate another worker: local TTL cleared, cache still armed.
        _PROXY_BYPASS_UNTIL["fragment"] = 0.0
        self.assertTrue(is_proxy_bypassed("fragment"))
        clear_proxy_bypass("fragment")
        self.assertFalse(is_proxy_bypassed("fragment"))

    @override_settings(
        CACHES={
            "default": {
                "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
                "LOCATION": "fragment-stale-scale-test",
            }
        }
    )
    def test_stars_quote_scales_from_min_last_good(self):
        from decimal import Decimal
        from unittest.mock import patch

        from django.core.cache import cache

        from apps.core.exceptions import ClientError
        from apps.core.fragment_client import (
            STARS_MIN,
            STARS_PRICE_LAST_GOOD_KEY,
            get_stars_price_quote,
        )

        cache.clear()
        cache.set(
            STARS_PRICE_LAST_GOOD_KEY.format(qty=STARS_MIN),
            {"usd": "1.000000", "ton": "0.400000"},
            timeout=3600,
        )
        with patch(
            "apps.core.fragment_client._run_with_client",
            side_effect=ClientError("FRAGMENT_BLOCKED", "blocked", 502),
        ):
            quote = get_stars_price_quote(100)
        # 100 / 50 * 1.0 = 2.0
        self.assertEqual(quote["usd"], Decimal("2.000000"))
        self.assertEqual(quote["ton"], Decimal("0.800000"))
