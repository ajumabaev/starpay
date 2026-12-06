from django.test import SimpleTestCase

from apps.core.phone_uz import format_uz_phone_national, national_digits, to_e164_uz


class PhoneUzTests(SimpleTestCase):
    def test_national_and_format(self):
        self.assertEqual(national_digits("+998901234567"), "901234567")
        self.assertEqual(national_digits("998901234567"), "901234567")
        self.assertEqual(national_digits("90 123 45 67"), "901234567")
        self.assertEqual(format_uz_phone_national("+998901234567"), "90 123 45 67")
        self.assertEqual(format_uz_phone_national("90123"), "90 123")
        self.assertEqual(format_uz_phone_national(""), "")

    def test_to_e164(self):
        self.assertEqual(to_e164_uz("90 123 45 67"), "+998901234567")
        self.assertEqual(to_e164_uz("+998901234567"), "+998901234567")
        self.assertEqual(to_e164_uz(""), "")
        with self.assertRaises(ValueError):
            to_e164_uz("90 123")
