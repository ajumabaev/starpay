from decimal import Decimal

from django.test import SimpleTestCase

from apps.core.decimal_fmt import (
    format_decimal_plain,
    format_stars_amount,
    format_uzs_spaced,
    parse_uzs_amount,
)


class DecimalFmtTests(SimpleTestCase):
    def test_zero_scientific_becomes_plain_zero(self):
        dust = Decimal("0").quantize(Decimal("1e-18"))
        self.assertEqual(str(dust), "0E-18")
        self.assertEqual(format_decimal_plain(dust), "0")
        self.assertEqual(format_stars_amount(dust), "0")
        self.assertEqual(format_stars_amount(dust.normalize()), "0")

    def test_whole_stars(self):
        self.assertEqual(format_stars_amount(Decimal("12")), "12")
        self.assertEqual(format_stars_amount(Decimal("12.000")), "12")

    def test_fractional_trimmed(self):
        self.assertEqual(format_decimal_plain(Decimal("1.230000")), "1.23")
        self.assertEqual(format_stars_amount(Decimal("1.5")), "1.5")

    def test_uzs_spaced_no_trailing_zeros(self):
        self.assertEqual(format_uzs_spaced(Decimal("100000")), "100 000")
        self.assertEqual(format_uzs_spaced(Decimal("100000.00")), "100 000")
        self.assertEqual(format_uzs_spaced(Decimal("100000.10")), "100 000.1")
        self.assertEqual(format_uzs_spaced(Decimal("100000.01")), "100 000.01")
        self.assertEqual(parse_uzs_amount("100 000.01"), Decimal("100000.01"))

    def test_uzs_spaced_usdt_precision_and_leading_dot(self):
        self.assertEqual(format_uzs_spaced(Decimal("5.000000"), max_places=6), "5")
        self.assertEqual(format_uzs_spaced(Decimal("5.010000"), max_places=6), "5.01")
        self.assertEqual(format_uzs_spaced(Decimal("0.002"), max_places=6), "0.002")
        self.assertEqual(format_uzs_spaced(Decimal("1000.5"), max_places=6), "1 000.5")
        self.assertEqual(parse_uzs_amount(".01"), Decimal("0.01"))
        self.assertEqual(parse_uzs_amount(".002"), Decimal("0.002"))
        self.assertEqual(parse_uzs_amount("1 000.5"), Decimal("1000.5"))
