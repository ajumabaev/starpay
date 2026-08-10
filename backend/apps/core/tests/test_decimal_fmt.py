from decimal import Decimal

from django.test import SimpleTestCase

from apps.core.decimal_fmt import format_decimal_plain, format_stars_amount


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
