from django.test import SimpleTestCase, TestCase, override_settings

from apps.core.ops_internal import crypto_str, money_str


class OpsMoneyTests(SimpleTestCase):
    def test_money_is_two_decimals(self):
        self.assertEqual(money_str("10"), "10.00")
        self.assertEqual(money_str("10.239"), "10.24")

    def test_crypto_strips_zeros(self):
        self.assertEqual(crypto_str("50.000"), "50")


@override_settings(OPS_INTERNAL_TOKEN="ops-secret")
class OpsTokenTests(TestCase):
    def test_missing_token_is_forbidden(self):
        response = self.client.get("/api/internal/ops/stats")
        self.assertEqual(response.status_code, 403)

    def test_wrong_token_is_forbidden(self):
        response = self.client.get(
            "/api/internal/ops/stats",
            HTTP_X_INTERNAL_TOKEN="nope",
        )
        self.assertEqual(response.status_code, 403)
