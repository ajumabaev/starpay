"""Routing, snapshots and handoff when a partner is blocked, frozen or deleted."""

from decimal import Decimal
from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from apps.core.models import Asset, BuyOrder, Partner, User
from apps.core import partner_signer
from apps.core.partner_lifecycle import create_partner, delete_partner, handoff_if_inactive, safe_handoff
from apps.core.partner_routing import route_order

WALLET = "0:" + "b" * 64
BALANCE = "apps.core.ton_chain.tonapi_usdt_balance"


class PartnerIndependenceTests(SimpleTestCase):
    def test_main_wallet_hides_partner_signer(self):
        sentinel = object()
        token = partner_signer._SIGNER.set(sentinel)
        try:
            self.assertIs(partner_signer.current(), sentinel)
            with partner_signer.main_wallet():
                self.assertIsNone(partner_signer.current())
            self.assertIs(partner_signer.current(), sentinel)
        finally:
            partner_signer._SIGNER.reset(token)

    def test_handoff_failure_does_not_raise(self):
        with patch("apps.core.partner_lifecycle.handoff_if_inactive", side_effect=RuntimeError("down")):
            safe_handoff("order-1")

    def test_routing_failure_leaves_the_order_on_main(self):
        with patch("apps.core.partner_routing.Partner.objects.filter", side_effect=RuntimeError("down")):
            assignment = route_order(
                user=object(),
                product="stars",
                amount_fiat="50000",
                fiat_currency="UZS",
                cost_usdt="5",
            )
        self.assertIsNone(assignment)


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache", "LOCATION": "partner-lifecycle"}}
)
class PartnerLifecycleTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create(username="buyer", telegram_id=41)
        self.asset = Asset.objects.filter(symbol="STARS").first() or Asset.objects.create(symbol="STARS")
        self.partner = Partner.objects.create(
            external_id="9",
            name="Ada",
            username="+998901110009",
            max_order_amount_uzs="100000",
        )
        self.partner.wallets.create(address=WALLET)

    def route(self):
        return route_order(
            user=self.user,
            product="stars",
            amount_fiat="50000",
            fiat_currency="UZS",
            cost_usdt="5",
        )

    def make_order(self, number, **extra):
        return BuyOrder.objects.create(
            number=number,
            user=self.user,
            asset=self.asset,
            status=extra.pop("status", BuyOrder.STATUS_PAID),
            amount_crypto=50,
            amount_fiat=10000,
            amount_usdt_cost=1,
            amount_usdt_charged=1,
            idempotency_key=f"life-{number}",
            assigned_partner=self.partner,
            **extra,
        )

    @patch(BALANCE, return_value=Decimal("100"))
    def test_inactive_partners_are_not_routed(self, _balance):
        self.partner.is_blocked = True
        self.partner.save(update_fields=["is_blocked"])
        self.assertIsNone(self.route())

        self.partner.is_blocked = False
        self.partner.is_frozen = True
        self.partner.save(update_fields=["is_blocked", "is_frozen"])
        cache.clear()
        self.assertIsNone(self.route())

        self.partner.is_frozen = False
        self.partner.deleted_at = timezone.now()
        self.partner.save(update_fields=["is_frozen", "deleted_at"])
        cache.clear()
        self.assertIsNone(self.route())

    def test_inflight_handoff_keeps_snapshot_and_terminal_stays(self):
        paid = self.make_order(1)
        done = self.make_order(2, status=BuyOrder.STATUS_COMPLETED)
        done.refresh_from_db()
        self.assertEqual(done.provider_snapshot["name"], "Ada")
        self.assertTrue(done.provider_snapshot["final"])

        self.partner.name = "Changed"
        self.partner.is_blocked = True
        self.partner.save(update_fields=["name", "is_blocked"])
        done.save()
        done.refresh_from_db()
        self.assertEqual(done.provider_snapshot["name"], "Ada")

        self.assertEqual(handoff_if_inactive(paid.id, schedule=False), "moved")
        paid.refresh_from_db()
        self.assertIsNone(paid.assigned_partner_id)
        self.assertEqual(paid.provider_snapshot["partner_id"], self.partner.pk)
        self.assertEqual(paid.provider_snapshot["wallet"], WALLET)
        self.assertIn("handed_off_at", paid.provider_snapshot)

        self.assertIsNone(handoff_if_inactive(done.id, schedule=False))
        done.refresh_from_db()
        self.assertEqual(done.assigned_partner_id, self.partner.pk)
        self.assertNotIn("handed_off_at", done.provider_snapshot)

    @patch("apps.core.partner_lifecycle._console", return_value={})
    @patch("apps.core.tasks.schedule_fulfill_buy_order")
    def test_delete_tombstone_keeps_orders(self, _schedule, _console):
        paid = self.make_order(3)
        done = self.make_order(4, status=BuyOrder.STATUS_COMPLETED)
        delete_partner(self.partner)
        paid.refresh_from_db()
        done.refresh_from_db()
        self.partner.refresh_from_db()
        self.assertIsNotNone(self.partner.deleted_at)
        self.assertIsNone(paid.assigned_partner_id)
        self.assertEqual(paid.provider_snapshot["external_id"], "9")
        self.assertEqual(done.assigned_partner_id, self.partner.pk)
        self.assertTrue(done.provider_snapshot["final"])
        self.assertEqual(BuyOrder.objects.filter(pk__in=[paid.pk, done.pk]).count(), 2)

    @patch("apps.core.partner_lifecycle._console", return_value={"id": "11", "phone": "+998901110011"})
    def test_create_partner_stores_console_id(self, _console):
        partner = create_partner(login="+998901110011", password="password1", name="Bea")
        self.assertEqual(partner.external_id, "11")
        self.assertEqual(partner.username, "+998901110011")
        self.assertEqual(partner.name, "Bea")

    def test_only_stars_and_premium_orders_bind_partner_wallet(self):
        stars = self.make_order(8, metadata={"product_type": "stars"})
        gift = self.make_order(9, metadata={"product_type": "gifts"})
        inventory = self.make_order(10, metadata={"product_type": "nft", "inventory": True})
        with partner_signer.for_order(stars.id) as signer:
            self.assertIsNotNone(signer)
        with partner_signer.for_order(gift.id) as signer:
            self.assertIsNone(signer)
        with partner_signer.for_order(inventory.id) as signer:
            self.assertIsNone(signer)
