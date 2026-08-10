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
        self.assertIsNone(telethon_proxy_dict(1))
