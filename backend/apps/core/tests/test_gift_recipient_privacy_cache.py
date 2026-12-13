"""Telethon gift privacy + entity resolve short-lived caches."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.core.telethon_gifts import (
    GIFT_PRIVACY_OK_CACHE_KEY,
    assert_recipient_accepts_gifts,
    resolve_gift_recipient,
)


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)
class GiftRecipientPrivacyCacheTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    @patch("apps.core.telethon_gifts._run")
    @patch("apps.core.telethon_gifts._gift_ops_account")
    def test_privacy_second_call_uses_cache(self, account, run):
        account.return_value = MagicMock()
        with patch(
            "apps.core.telethon_gifts._assert_recipient_accepts_gifts_async",
            return_value=MagicMock(),
        ) as async_fn:
            assert_recipient_accepts_gifts(
                telegram_id=99,
                gift_id="123",
                gift_kind="unlimited",
            )
            assert_recipient_accepts_gifts(
                telegram_id=99,
                gift_id="123",
                gift_kind="unlimited",
            )
            run.assert_called_once()
            async_fn.assert_called_once()

        key = GIFT_PRIVACY_OK_CACHE_KEY.format(tid=99, kind="unlimited", gid=123)
        self.assertEqual(cache.get(key), 1)

    @patch("apps.core.telethon_gifts.assert_recipient_accepts_gifts")
    @patch("apps.core.telethon_gifts._run")
    @patch("apps.core.telethon_gifts._gift_ops_account")
    def test_resolve_uses_entity_cache_with_gift_id(self, account, run, privacy):
        account.return_value = MagicMock()
        entity = {"telegram_id": 77, "username": "bob", "name": "Bob"}
        cache.set(
            "telethon:gift_recipient_resolve:v1:bob",
            dict(entity),
            timeout=90,
        )
        info = resolve_gift_recipient(
            "@bob",
            gift_id="456",
            gift_kind="unlimited",
            check_privacy=True,
        )
        self.assertEqual(info["telegram_id"], 77)
        run.assert_not_called()
        privacy.assert_called_once()