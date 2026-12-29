from decimal import Decimal

from django.test import SimpleTestCase

from apps.core.payment_parser import parse_payment_message, parse_uzcard_payment_message


UZCARD_SAMPLE = """
🟢 Perevod na kartu
➕ 119 692.00 UZS
💳 ***7680
📍 HAMKORBANK ATB, UZ
🕓 16.08.26 02:04
💵 233 847.41 UZS
"""

HUMO_SAMPLE = """
➕ 12.026,00 UZS
💳 ***1234
"""


class UzcardParserTests(SimpleTestCase):
    def test_uzcard_sample_amount_and_last4(self):
        parsed = parse_uzcard_payment_message(UZCARD_SAMPLE)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed["amount"], Decimal("119692.00"))
        self.assertEqual(parsed["card_last4"], "7680")

    def test_humo_parser_keeps_european_amount(self):
        parsed = parse_payment_message(HUMO_SAMPLE)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed["amount"], Decimal("12026.00"))
        self.assertEqual(parsed["card_last4"], "1234")

    def test_humo_parser_does_not_read_uzcard_dot_decimal(self):
        parsed = parse_payment_message(UZCARD_SAMPLE)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertNotEqual(parsed["amount"], Decimal("119692.00"))
