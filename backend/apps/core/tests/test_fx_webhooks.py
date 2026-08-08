"""Unit tests for central-bank FX parsers and amount matching."""

from decimal import Decimal
from django.test import SimpleTestCase

from apps.core.fx import _parse_cbr_usd_rub, _parse_cbu_usd_rate
from apps.core.webhook_security import amounts_match, verify_standard_webhook
import base64
import hashlib
import hmac
import time


class FxParseTests(SimpleTestCase):
    def test_parse_cbu_usd(self):
        payload = [
            {
                "Ccy": "USD",
                "Nominal": "1",
                "Rate": "11915.64",
            }
        ]
        rate = _parse_cbu_usd_rate(payload)
        self.assertEqual(rate, Decimal("11915.6400"))

    def test_parse_cbr_usd_rub(self):
        xml = """<?xml version="1.0" encoding="windows-1251"?>
        <ValCurs Date="08.08.2026" name="Foreign Currency Market">
          <Valute ID="R01235">
            <NumCode>840</NumCode>
            <CharCode>USD</CharCode>
            <Nominal>1</Nominal>
            <Name>Доллар США</Name>
            <Value>79,5432</Value>
            <VunitRate>79,5432</VunitRate>
          </Valute>
        </ValCurs>
        """
        rate = _parse_cbr_usd_rub(xml)
        self.assertEqual(rate, Decimal("79.5432"))


class WebhookSecurityTests(SimpleTestCase):
    def test_amounts_match(self):
        self.assertTrue(amounts_match("100.00", "100.01", tolerance=Decimal("0.05")))
        self.assertFalse(amounts_match("100.00", "101.00", tolerance=Decimal("0.05")))
        self.assertFalse(amounts_match("100", None))

    def test_standard_webhook_signature(self):
        secret = "whsec_" + base64.b64encode(b"test-secret-key-123456").decode()
        body = '{"type":"payment.succeeded","data":{"id":"pay_1"}}'
        msg_id = "msg_test"
        ts = str(int(time.time()))
        key = base64.b64decode(secret[len("whsec_") :])
        digest = hmac.new(key, f"{msg_id}.{ts}.{body}".encode(), hashlib.sha256).digest()
        sig = "v1," + base64.b64encode(digest).decode()
        ok = verify_standard_webhook(
            raw_body=body,
            headers={
                "webhook-id": msg_id,
                "webhook-timestamp": ts,
                "webhook-signature": sig,
            },
            secret=secret,
        )
        self.assertTrue(ok)
        self.assertFalse(
            verify_standard_webhook(
                raw_body=body,
                headers={
                    "webhook-id": msg_id,
                    "webhook-timestamp": ts,
                    "webhook-signature": "v1,deadbeef",
                },
                secret=secret,
            )
        )
