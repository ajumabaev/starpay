"""Premium recipient already-subscribed detection (no live Fragment)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from apps.core.exceptions import ClientError
from apps.core.fragment_client import (
    _is_premium_already_subscribed_message,
    validate_premium_recipient,
)


class PremiumAlreadySubscribedTests(SimpleTestCase):
    def test_message_detector(self):
        self.assertTrue(
            _is_premium_already_subscribed_message(
                "This account is already subscribed to Telegram Premium."
            )
        )
        self.assertFalse(_is_premium_already_subscribed_message("User not found"))

    @patch("apps.core.fragment_client._run_with_client")
    def test_validate_raises_already_subscribed(self, run):
        run.return_value = {"__already_subscribed__": True}
        with self.assertRaises(ClientError) as ctx:
            validate_premium_recipient("someone", months=3)
        self.assertEqual(ctx.exception.code, "PREMIUM_ALREADY_SUBSCRIBED")
        self.assertIn("already subscribed", ctx.exception.client_message.lower())
