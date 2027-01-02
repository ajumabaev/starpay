from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, override_settings

from apps.core import partner_debt, partner_signer
from apps.core.models import Asset, BuyOrder, Partner, PartnerCard, Payment, PaymentCard, User, Wallet
from apps.core.risk.freeze import mark_order_frozen
from apps.core.services import _assign_unique_amount_to_pay, confirm_card_payment_match, fulfill_order
from apps.core.ton_addresses import DerivedAddress

ADDRESS = "0:" + "a" * 64
PARTNER_SEED = " ".join(["ability"] * 24)
MAIN_SEED = " ".join(["abandon"] * 24)
CARD = "9860160602575583"


@override_settings(OPS_INTERNAL_TOKEN="ops-secret")
class PartnerPhase3Tests(TestCase):
    def setUp(self):
        self.user = User.objects.create(username="buyer", telegram_id=1)
        self.asset = Asset.objects.filter(symbol="STARS").first() or Asset.objects.create(symbol="STARS")
        self.partner = Partner.objects.create(external_id="1", commission_percent=Decimal("10"))

    def order(self, number, partner, status=BuyOrder.STATUS_COMPLETED, amount=10000, **extra):
        return BuyOrder.objects.create(
            number=number,
            user=self.user,
            asset=self.asset,
            status=status,
            amount_crypto=50,
            amount_fiat=amount,
            amount_usdt_cost=1,
            amount_usdt_charged=1,
            idempotency_key=f"key-{number}",
            assigned_partner=partner,
            metadata={"partner_commission_percent": "10"} if partner else {},
            **extra,
        )

    def card(self):
        card = PaymentCard()
        card.number = CARD
        card.save()
        return card

    def call(self, method, path, body=None, partner="1"):
        headers = {"HTTP_X_INTERNAL_TOKEN": "ops-secret", "HTTP_X_PARTNER_ID": partner}
        url = f"/api/internal/ops{path}"
        if method == "get":
            return self.client.get(url, **headers)
        return self.client.post(url, body or {}, content_type="application/json", **headers)

    def test_dashboard_counts_only_own_orders(self):
        other = Partner.objects.create(external_id="2")
        self.order(1, self.partner)
        self.order(2, other, amount=999999)
        self.order(3, None, amount=999999)
        body = self.call("get", "/stats").json()
        self.assertEqual((body["orders_today"], body["debt"]["due"]), (1, "1000.00"))
        self.assertNotIn("999999", str(body))
        self.assertNotIn("visitors_today", body)

    def test_debt_invoice_is_settled_by_exact_card_amount(self):
        self.card()
        self.order(1, self.partner)
        self.order(2, self.partner, status=BuyOrder.STATUS_PAID)
        manual = self.order(3, self.partner)
        manual.metadata = {**manual.metadata, "admin_manual_complete": True}
        manual.save(update_fields=["metadata"])

        invoice = self.call("post", "/debt/pay").json()
        self.assertEqual((invoice["amount_to_pay"], invoice["card_number"]), ("1000.00", CARD))
        self.assertEqual(self.call("post", "/debt/pay").json()["amount_to_pay"], "1000.00")
        self.assertEqual(Payment.objects.count(), 1)

        confirm_card_payment_match(amount=Decimal("1000"), card_last4=CARD[-4:], telegram_message_id=1)
        self.assertEqual(partner_debt.due(self.partner), Decimal("0"))
        self.assertEqual(self.call("post", "/debt/pay").json()["code"], "NO_DEBT")

    def test_amount_suffix_is_scoped_to_the_receiving_card(self):
        card = self.card()
        self.order(1, self.partner)
        invoice = partner_debt.create_invoice(self.partner)
        self.assertEqual(invoice.amount_to_pay, Decimal("1000.00"))
        # The next order on this card cannot reuse the partner invoice sum.
        self.assertEqual(_assign_unique_amount_to_pay(base_uzs=1000, card=card)[1], 1)
        order_pay = Payment.objects.create(
            order=self.order(4, self.partner, status=BuyOrder.STATUS_PENDING_PAYMENT),
            provider=Payment.PROVIDER_CARD_TG,
            status=Payment.STATUS_PENDING,
            fiat_currency="UZS",
            amount_fiat=Decimal("1000.00"),
            amount_to_pay=Decimal("1001.00"),
            payment_id=1,
            card=card,
            idempotency_key="pay-order-4",
        )
        self.assertEqual(_assign_unique_amount_to_pay(base_uzs=1000, card=card)[1], 2)
        # A different receiving card does not see this card's amounts.
        self.assertEqual(_assign_unique_amount_to_pay(base_uzs=1000, card=PaymentCard(pk=card.pk + 1))[1], 0)
        invoice.expires_at = invoice.created_at
        invoice.save(update_fields=["expires_at"])
        self.assertEqual(partner_debt.release_expired_invoices(), 1)
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, Payment.STATUS_EXPIRED)
        order_pay.status = Payment.STATUS_CANCELLED
        order_pay.save(update_fields=["status"])
        self.assertEqual(_assign_unique_amount_to_pay(base_uzs=1000, card=card)[1], 0)

    def test_partner_card_has_its_own_amount_pool(self):
        main = self.card()
        self.order(1, self.partner)
        partner_debt.create_invoice(self.partner)
        row = PartnerCard(partner=self.partner, first_name="Ali", last_name="Vali")
        row.number = "8600123412345678"
        row.save()
        Payment.objects.create(
            order=self.order(8, self.partner, status=BuyOrder.STATUS_PENDING_PAYMENT),
            provider=Payment.PROVIDER_CARD_TG,
            status=Payment.STATUS_PENDING,
            fiat_currency="UZS",
            amount_fiat=Decimal("1000.00"),
            amount_to_pay=Decimal("1000.00"),
            payment_id=0,
            partner_card=row,
            idempotency_key="pay-partner-card",
        )
        self.assertEqual(_assign_unique_amount_to_pay(base_uzs=1000, card=row)[1], 1)
        self.assertEqual(_assign_unique_amount_to_pay(base_uzs=1000, card=main)[1], 1)

    @patch("apps.core.partner_lifecycle._console", return_value={})
    def test_debt_freeze_lifts_only_when_the_debt_freeze_is_paid(self, _console):
        self.partner.debt_limit_uzs = Decimal("500.00")
        self.partner.save(update_fields=["debt_limit_uzs"])
        self.order(1, self.partner)
        partner_debt.sync_debt_freeze(self.partner)
        self.partner.refresh_from_db()
        self.assertEqual((self.partner.is_frozen, self.partner.freeze_reason), (True, Partner.FREEZE_DEBT))

        self.partner.freeze_reason = Partner.FREEZE_ADMIN
        self.partner.save(update_fields=["freeze_reason"])
        Payment.objects.create(
            partner=self.partner,
            provider=Payment.PROVIDER_CARD_TG,
            status=Payment.STATUS_SUCCEEDED,
            fiat_currency="UZS",
            amount_fiat=Decimal("1000.00"),
            amount_to_pay=Decimal("1000.00"),
            idempotency_key="settle-admin",
        )
        partner_debt.sync_debt_freeze(self.partner)
        self.partner.refresh_from_db()
        self.assertTrue(self.partner.is_frozen)
        self.assertEqual(self.partner.freeze_reason, Partner.FREEZE_ADMIN)

        self.partner.freeze_reason = Partner.FREEZE_DEBT
        self.partner.save(update_fields=["freeze_reason"])
        partner_debt.sync_debt_freeze(self.partner)
        self.partner.refresh_from_db()
        self.assertFalse(self.partner.is_frozen)
        self.assertEqual(self.partner.freeze_reason, "")

    def test_credentials_cannot_be_shared(self):
        Partner.objects.create(external_id="2")
        self.card()
        card = {"card_number": CARD, "holder_first_name": "Ali", "holder_last_name": "Vali"}
        self.assertEqual(self.call("post", "/settings/cards", card).json()["code"], "CARD_TAKEN")
        card["card_number"] = "5614680000000001"
        self.assertEqual(self.call("post", "/settings/cards", card).status_code, 200)
        self.assertEqual(self.call("post", "/settings/cards", card, partner="2").json()["code"], "CARD_TAKEN")

        wallet = {"mnemonic": PARTNER_SEED, "version": "W5", "address": ADDRESS}
        with patch("apps.core.ops_settings.derive_addresses", return_value=[DerivedAddress("V5R1", ADDRESS)]):
            self.assertEqual(self.call("post", "/settings/wallets", wallet).status_code, 200)
            response = self.call("post", "/settings/wallets", wallet, partner="2")
            self.assertEqual(response.json()["code"], "WALLET_TAKEN")
            response = self.call("post", "/settings/wallets", {**wallet, "address": "0:" + "b" * 64})
            self.assertEqual(response.json()["code"], "WALLET_MISMATCH")

        notify = {"notify_telegram": "shared_name"}
        self.assertEqual(self.call("post", "/settings/notify", notify).status_code, 200)
        self.assertEqual(self.call("post", "/settings/notify", notify, partner="2").json()["code"], "NOTIFY_TAKEN")

        accounts = {"accounts": [{"phone": "+998901234567", "roles": []}]}
        self.assertEqual(self.call("post", "/settings/accounts", accounts).status_code, 200)
        response = self.call("post", "/settings/accounts", accounts, partner="2")
        self.assertEqual(response.json()["code"], "ACCOUNT_TAKEN")

    def test_partner_order_never_uses_the_main_wallet(self):
        main = Wallet.objects.order_by("id").first() or Wallet()
        main.set_mnemonic(MAIN_SEED)
        main.save()
        row = self.partner.wallets.create(address=ADDRESS)
        order = self.order(1, self.partner, status=BuyOrder.STATUS_PAID)
        # No seed: explicit hold instead of a fallback to StarPay.
        with patch("apps.core.fragment_client.purchase_stars") as purchase:
            self.assertEqual(fulfill_order(str(order.id))["error"], "PARTNER_WALLET_UNAVAILABLE")
        purchase.assert_not_called()

        row.set_mnemonic(PARTNER_SEED)
        row.save()
        with patch("apps.core.partner_routing.wallet_balance", return_value=Decimal("0")):
            with partner_signer.for_order(order.id):
                from apps.core import fragment_client

                self.assertEqual(fragment_client._wallet_row().mnemonic, PARTNER_SEED)
        self.assertEqual(fragment_client._wallet_row().mnemonic, MAIN_SEED)

    def test_only_soft_freezes_can_be_lifted_by_the_partner(self):
        cases = (
            ("TREASURY_NOT_FUNDED", "system", True),
            ("PARTNER_FREEZE", "partner", True),
            ("RISK_HOLD", "risk_engine", False),
            ("ADMIN_FREEZE", "admin", False),
            ("USER_BLOCKED", "system", False),
            ("FRAGMENT_TX_UNCONFIRMED", "system", False),
        )
        for number, (code, source, soft) in enumerate(cases, start=1):
            order = self.order(number, self.partner, status=BuyOrder.STATUS_PAID)
            mark_order_frozen(order, code=code, reason="note", source=source, arm_account_hold=False)
            detail = self.call("get", f"/orders/{order.id}").json()
            self.assertEqual((detail["freeze_code"], detail["can_unfreeze"]), (code, soft))
            response = self.call("post", f"/orders/{order.id}/unfreeze")
            self.assertEqual(response.status_code, 200 if soft else 403, code)

    def test_soft_error_does_not_downgrade_a_critical_hold(self):
        order = self.order(1, self.partner, status=BuyOrder.STATUS_PAID)
        mark_order_frozen(order, code="RISK_HOLD", reason="x", source="risk_engine", arm_account_hold=False)
        mark_order_frozen(order, code="TREASURY_NOT_FUNDED", reason="y", source="system")
        self.assertEqual(order.freeze_code, "RISK_HOLD")
