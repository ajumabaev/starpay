from unittest.mock import patch

from django.test import TestCase, override_settings

from apps.core.models import Account, Partner, PartnerTelegramAccount, PaymentCard, Wallet
from apps.core.ton_addresses import DerivedAddress

MNEMONIC = " ".join(["abandon"] * 24)
CARD = {"card_number": "9860160602575583", "holder_first_name": "Ali", "holder_last_name": "Vali"}


@override_settings(OPS_INTERNAL_TOKEN="ops-secret")
class OpsPartnerIsolationTests(TestCase):
    def call(self, method, path, body=None, partner="1"):
        headers = {"HTTP_X_INTERNAL_TOKEN": "ops-secret"}
        if partner:
            headers["HTTP_X_PARTNER_ID"] = partner
        url = f"/api/internal/ops{path}"
        if method == "get":
            return self.client.get(url, **headers)
        return self.client.post(url, body or {}, content_type="application/json", **headers)

    def test_partner_header_is_required(self):
        for method, path, body in (
            ("get", "/settings", None),
            ("post", "/settings/cards", CARD),
            ("post", "/telegram/code", {"phone": "+998901234567"}),
            ("post", "/telegram/monitor", {"id": "1", "enabled": True}),
        ):
            response = self.call(method, path, body, partner="")
            self.assertEqual(response.status_code, 400, path)
        self.assertEqual(Partner.objects.count(), 0)

    def test_unknown_partner_is_not_created(self):
        response = self.call("get", "/settings", partner="9")
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["code"], "PARTNER_NOT_FOUND")
        self.assertFalse(Partner.objects.filter(external_id="9").exists())

    def test_cards_and_wallets_are_isolated_and_core_is_untouched(self):
        Partner.objects.create(external_id="1")
        Partner.objects.create(external_id="2")
        card = self.call("post", "/settings/cards", CARD).json()["cards"][0]
        self.call("post", "/settings/cards", {**CARD, "card_number": "5614680000000001", "brand": "uzcard"})
        for address, word in (("UQa", "abandon"), ("UQb", "ability")):
            seed = " ".join([word] * 24)
            with patch("apps.core.ops_settings.derive_addresses", return_value=[DerivedAddress("V5R1", address)]):
                response = self.call(
                    "post", "/settings/wallets", {"mnemonic": seed, "version": "W5", "address": address}
                )
        self.assertEqual(len(response.json()["wallets"]), 2)
        self.assertNotIn("abandon", response.content.decode())

        other = self.call("get", "/settings", partner="2").json()
        self.assertEqual((other["cards"], other["wallets"], other["accounts"]), ([], [], []))
        self.assertEqual(self.call("post", "/settings/cards/remove", {"id": card["id"]}, partner="2").status_code, 404)
        self.assertEqual(len(self.call("get", "/settings").json()["cards"]), 1)
        self.assertFalse(PaymentCard.objects.exists() or Wallet.objects.exists() or Account.objects.exists())

    @patch("apps.core.telethon_auth.send_login_code", return_value=False)
    @patch.object(Account, "resolved_api_hash", return_value="hash")
    @patch.object(Account, "resolved_api_id", return_value="1")
    def test_telegram_auth_uses_partner_session(self, _api_id, _api_hash, send):
        Partner.objects.create(external_id="1")
        Partner.objects.create(external_id="2")
        for phone in ("+998901234561", "+998901234562", "+998901234563"):
            response = self.call("post", "/telegram/code", {"phone": phone, "roles": ["payment"]})
            self.assertEqual(response.status_code, 200)
        row = PartnerTelegramAccount.objects.last()
        self.assertEqual(send.call_args.kwargs["account_id"], -row.pk)
        self.assertTrue(send.call_args.kwargs["session_path"].endswith(f"partner_{row.pk}"))
        accounts = self.call("get", "/settings").json()["accounts"]
        self.assertEqual(len(accounts), 3)
        self.assertIn("•", accounts[0]["phone"])
        self.assertEqual(self.call("post", "/telegram/check", {"id": str(row.pk)}, partner="2").status_code, 404)
        self.assertFalse(Account.objects.exists())

    def test_fragment_and_monitoring_are_unavailable(self):
        Partner.objects.create(external_id="1")
        for path in ("/telegram/fragment/login", "/telegram/monitor"):
            response = self.call("post", path, {"id": "1"})
            self.assertEqual(response.json()["code"], "FEATURE_UNAVAILABLE")

    def test_orders_are_blocked(self):
        Partner.objects.create(external_id="1")
        order = "00000000-0000-0000-0000-000000000000"
        self.assertEqual(self.call("get", f"/orders/{order}").status_code, 404)
        for action in ("process", "complete", "unfreeze"):
            self.assertEqual(self.call("post", f"/orders/{order}/{action}").status_code, 404)
