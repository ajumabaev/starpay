from decimal import Decimal
from unittest.mock import patch

from django.core.cache import cache
from django.test import RequestFactory, TestCase, override_settings

from apps.core.admin_site import admin_site
from apps.core.models import Asset, BuyOrder, Partner, PaymentCard, User
from apps.core import ton_chain
from apps.core.partner_routing import confirm_assignment, rebuild_ready_partners, refresh_partner_balances, route_order
from apps.core.services import create_buy_order

WALLET = "0:" + "a" * 64
BALANCE = "apps.core.ton_chain.tonapi_usdt_balance"


@override_settings(OPS_INTERNAL_TOKEN="ops-secret")
class PartnerRoutingTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create(username="buyer", telegram_id=1)
        self.asset = Asset.objects.filter(symbol="STARS").first() or Asset.objects.create(symbol="STARS")
        self.partner = self.make_partner("1", limit="100000")

    def make_partner(self, external_id, *, limit):
        partner = Partner.objects.create(external_id=external_id, max_order_amount_uzs=limit)
        partner.wallets.create(address=WALLET)
        return partner

    def make_order(self, number, partner=None, **extra):
        values = {
            "number": number,
            "user": self.user,
            "asset": self.asset,
            "status": BuyOrder.STATUS_PAID,
            "amount_crypto": 50,
            "amount_fiat": 10000,
            "amount_usdt_cost": 1,
            "amount_usdt_charged": 1,
            "idempotency_key": f"key-{number}",
            "assigned_partner": partner,
            **extra,
        }
        return BuyOrder.objects.create(**values)

    def prime(self, amount, address=WALLET):
        raw = ton_chain.normalize_address(address)
        cache.set(f"partner-usdt:{raw}", str(amount), 180)

    def route(self, **extra):
        values = {
            "user": self.user,
            "product": "stars",
            "amount_fiat": "50000",
            "fiat_currency": "UZS",
            "cost_usdt": "5",
            **extra,
        }
        rebuild_ready_partners()
        return route_order(**values)

    def call(self, method, path, body=None, partner="1"):
        headers = {"HTTP_X_INTERNAL_TOKEN": "ops-secret", "HTTP_X_PARTNER_ID": partner}
        url = f"/api/internal/ops{path}"
        if method == "get":
            return self.client.get(url, **headers)
        return self.client.post(url, body or {}, content_type="application/json", **headers)

    def test_eligible_partner_is_picked(self):
        self.prime("100")
        self.assertEqual(self.route().partner, self.partner)

    def test_over_limit_skips_to_next_then_main(self):
        self.prime("100")
        self.assertIsNone(self.route(amount_fiat="100001"))
        bigger = self.make_partner("2", limit="500000")
        self.assertEqual(self.route(amount_fiat="100001").partner, bigger)

    def test_unset_limit_and_unsupported_product_go_to_main(self):
        self.prime("100")
        self.assertIsNone(self.route(product="nft"))
        Partner.objects.update(max_order_amount_uzs=None)
        self.assertIsNone(self.route())

    def test_low_balance_falls_back(self):
        self.prime("4")
        self.assertIsNone(self.route())

    def test_later_partner_is_used_when_the_first_has_no_cached_balance(self):
        later = Partner.objects.create(external_id="2", max_order_amount_uzs="100000")
        later_address = "0:" + "c" * 64
        later.wallets.create(address=later_address)
        self.prime("100", later_address)
        self.assertEqual(self.route().partner, later)

    def test_open_orders_reserve_balance(self):
        self.prime("10")
        self.make_order(1, self.partner, amount_usdt_cost=6)
        self.assertIsNone(self.route())

    def test_missing_cache_falls_back_to_main(self):
        self.assertIsNone(self.route())

    def test_refresh_keeps_last_balance_when_chain_fails(self):
        self.prime("100")
        with (
            patch(BALANCE, side_effect=RuntimeError("boom")),
            patch("apps.core.ton_chain.toncenter_usdt_balance", side_effect=RuntimeError("boom")),
        ):
            result = refresh_partner_balances()
        self.assertEqual(result["updated"], 0)
        self.assertEqual(self.route().partner, self.partner)

    def test_open_order_blocks_a_second_one_until_it_finishes(self):
        self.prime("100")
        self.make_order(1, self.partner, status=BuyOrder.STATUS_PAID)
        self.assertIsNone(self.route())
        BuyOrder.objects.filter(number=1).update(status=BuyOrder.STATUS_COMPLETED)
        self.assertEqual(self.route().partner, self.partner)

    def test_parallel_limit_comes_from_the_partner(self):
        self.partner.max_open_orders = 2
        self.partner.save(update_fields=["max_open_orders"])
        self.prime("100")
        self.make_order(1, self.partner)
        self.assertEqual(self.route().partner, self.partner)

    def test_ready_list_picks_at_random_and_empty_list_is_main(self):
        self.prime("100")
        other = self.make_partner("2", limit="100000")
        rebuild_ready_partners()
        with patch("apps.core.partner_routing.random.choice", return_value=other):
            self.assertEqual(route_order(
                user=self.user, product="stars", amount_fiat="50000", fiat_currency="UZS", cost_usdt="5"
            ).partner, other)
        cache.delete("partner-ready")
        self.assertIsNone(route_order(
            user=self.user, product="stars", amount_fiat="50000", fiat_currency="UZS", cost_usdt="5"
        ))

    def test_confirm_drops_a_partner_who_took_an_order(self):
        self.prime("100")
        assignment = self.route()
        self.make_order(1, assignment.partner)
        self.assertIsNone(confirm_assignment(assignment, self.user))

    def test_commission_default_and_overrides(self):
        self.prime("100")
        self.partner.commission_percent = Decimal("5")
        self.partner.commission_premium_percent = Decimal("7")
        self.partner.commission_gifts_percent = Decimal("0")
        self.partner.save()
        rates = [self.route(product=p).commission_percent for p in ("stars", "premium")]
        self.assertEqual(rates, [Decimal("5"), Decimal("7")])
        self.assertIsNone(self.route(product="gifts"))

    def test_checkout_assigns_partner_and_falls_back_to_main(self):
        Asset.objects.filter(pk=self.asset.pk).update(is_enabled=True)
        card = PaymentCard()
        card.number = "9860160602575583"
        card.save()
        quote = {
            "asset": "STARS",
            "product_type": "stars",
            "quantity": 50,
            "amount_fiat": "10000",
            "fiat_currency": "UZS",
            "amount_usdt_cost": "1",
            "amount_usdt_charged": "1",
            "margin_percent": 3,
        }
        for number, (balance, expected) in enumerate(((Decimal("100"), self.partner), (Decimal("0"), None))):
            cache.clear()
            self.prime(balance)
            rebuild_ready_partners()
            with patch("apps.core.services.build_quote", return_value=quote):
                order = create_buy_order(
                    user=self.user,
                    asset_symbol="STARS",
                    fiat_currency="UZS",
                    recipient="someone",
                    quantity=50,
                    idempotency_key=f"checkout-{number}",
                    validate_recipient_live=False,
                )
            self.assertEqual(order.assigned_partner, expected)
            self.assertEqual(order.status, BuyOrder.STATUS_PENDING_PAYMENT)

    def test_partner_sees_only_own_orders(self):
        other = self.make_partner("2", limit="100000")
        mine = self.make_order(1, self.partner)
        theirs = self.make_order(2, other)
        main = self.make_order(3)
        body = self.call("get", "/orders").json()
        self.assertEqual((body["total"], [row["id"] for row in body["items"]]), (1, [str(mine.id)]))
        self.assertEqual(self.call("get", f"/orders/{mine.id}").status_code, 200)
        for order in (theirs, main):
            self.assertEqual(self.call("get", f"/orders/{order.id}").status_code, 404)
            response = self.call("post", f"/orders/{order.id}/freeze", {"reason": "x"})
            self.assertEqual(response.status_code, 404)

    def test_partner_can_freeze_but_not_complete_or_cancel(self):
        order = self.make_order(1, self.partner)
        for action in ("complete", "cancel"):
            self.assertEqual(self.call("post", f"/orders/{order.id}/{action}").status_code, 404)
        self.assertEqual(self.call("post", f"/orders/{order.id}/freeze", {"reason": "x"}).status_code, 200)
        self.assertEqual(self.call("post", f"/orders/{order.id}/unfreeze").status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, BuyOrder.STATUS_PAID)

    def test_partner_cannot_release_risk_hold(self):
        order = self.make_order(1, self.partner, status=BuyOrder.STATUS_FROZEN, freeze_source="risk_engine")
        self.assertEqual(self.call("post", f"/orders/{order.id}/unfreeze").status_code, 403)

    def test_admin_reassigns_provider_and_changes_nothing_else(self):
        admin = User.objects.create_superuser(username="staff", password="x", email="s@example.com")
        order = self.make_order(1)
        model_admin = admin_site._registry[BuyOrder]
        request = RequestFactory().post("/")
        request.user = admin
        self.assertTrue(model_admin.has_change_permission(request, order))
        form_class = model_admin.get_form(request, order, change=True)
        self.assertEqual(list(form_class.base_fields), ["assigned_partner"])

        for target in (self.partner, None):
            form = form_class(data={"assigned_partner": target.pk if target else ""}, instance=order)
            self.assertTrue(form.is_valid(), form.errors)
            model_admin.save_model(request, form.save(commit=False), form, True)
            order.refresh_from_db()
            self.assertEqual(order.assigned_partner, target)
            self.assertEqual("partner_commission_percent" in order.metadata, target is not None)
            self.assertEqual(order.status, BuyOrder.STATUS_PAID)
