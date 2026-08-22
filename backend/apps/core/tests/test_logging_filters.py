"""Sensitive log redaction (bot tokens must never appear in plain logs)."""

from __future__ import annotations

import logging

from django.test import SimpleTestCase

from apps.core.logging_filters import RedactSensitiveFilter


class RedactSensitiveFilterTests(SimpleTestCase):
    def _apply(self, message: str) -> str:
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg=message,
            args=(),
            exc_info=None,
        )
        RedactSensitiveFilter().filter(record)
        return str(record.getMessage())

    def test_redacts_bot_api_url_token(self):
        leaked = (
            'HTTP Request: POST https://api.telegram.org/bot8798671478:'
            "AAF4eL-EjsIKsI6q6DBMRFslKz6sWwn90iE/getMe \"HTTP/1.1 200 OK\""
        )
        out = self._apply(leaked)
        self.assertNotIn("AAF4eL", out)
        self.assertNotIn("8798671478:AAF", out)
        self.assertIn("[REDACTED_BOT_TOKEN]", out)
        self.assertIn("api.telegram.org/bot", out)

    def test_redacts_bare_bot_token(self):
        out = self._apply("token=8798671478:AAF4eL-EjsIKsI6q6DBMRFslKz6sWwn90iE used")
        self.assertIn("[REDACTED", out)
        self.assertNotIn("AAF4eL", out)

    def test_redacts_fragment_long_urls(self):
        out = self._apply("failed page https://fragment.com/premium/gift?x=1&y=2 boom")
        self.assertIn("fragment.com/[redacted-path]", out)
        self.assertNotIn("premium/gift", out)
