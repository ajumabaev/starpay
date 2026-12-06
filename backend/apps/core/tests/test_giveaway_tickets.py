from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase

from apps.core.giveaway_tickets import credit_tickets_for_order, tickets_snapshot
from apps.core.models import (
    AppConfigSingleton,
    Asset,
    BuyOrder,
    GiveawayTicketBalance,
    GiveawayTicketLedgerEntry,
    User,
)
from apps.core.services import get_or_create_app_config


class GiveawayTicketsAccrualTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="gwt_u", telegram_id=88001)
        self.asset, _ = Asset.objects.update_or_create(
            symbol="STARS",
            defaults={"name": "Telegram Stars", "is_enabled": True},
        )
        cfg = get_or_create_app_config()
        cfg.giveaway_tickets_enabled = True
        cfg.giveaway_ticket_spend_uzs = Decimal("5000.00")
        cfg.save(
            update_fields=[
                "giveaway_tickets_enabled",
                "giveaway_ticket_spend_uzs",
                "updated_at",
            ]
        )
        self._n = 88000

    def _order(self, *, amount: str, dry_run: bool = False) -> BuyOrder:
        self._n += 1
        return BuyOrder.objects.create(
            user=self.user,
            asset=self.asset,
            number=self._n,
            status=BuyOrder.STATUS_COMPLETED,
            amount_crypto=Decimal("100"),
            recipient="gwt_u",
            destination_address="gwt_u",
            fiat_currency="UZS",
            amount_fiat=Decimal(amount),
            amount_usdt_cost=Decimal("1"),
            amount_usdt_charged=Decimal("1.03"),
            dry_run=dry_run,
            idempotency_key=f"gwt-order-{self._n}",
        )

    def test_credit_and_remainder_carry(self):
        order = self._order(amount="12000.00")
        result = credit_tickets_for_order(order)
        self.assertTrue(result["credited"])
        self.assertEqual(result["tickets"], 2)
        self.assertEqual(result["available"], 2)

        bal = GiveawayTicketBalance.objects.get(user=self.user)
        self.assertEqual(bal.available, 2)
        self.assertEqual(bal.lifetime_earned, 2)
        self.assertEqual(bal.spend_remainder_uzs, Decimal("2000.00"))

        order2 = self._order(amount="3500.00")
        result2 = credit_tickets_for_order(order2)
        self.assertEqual(result2["tickets"], 1)
        bal.refresh_from_db()
        self.assertEqual(bal.available, 3)
        self.assertEqual(bal.spend_remainder_uzs, Decimal("500.00"))

    def test_idempotent_double_credit(self):
        order = self._order(amount="5000.00")
        first = credit_tickets_for_order(order)
        second = credit_tickets_for_order(order)
        self.assertEqual(first["tickets"], 1)
        self.assertEqual(second["tickets"], 0)
        self.assertFalse(second["credited"])
        self.assertEqual(GiveawayTicketLedgerEntry.objects.filter(order=order).count(), 1)
        bal = GiveawayTicketBalance.objects.get(user=self.user)
        self.assertEqual(bal.available, 1)

    def test_disabled_no_op(self):
        cfg = AppConfigSingleton.objects.get()
        cfg.giveaway_tickets_enabled = False
        cfg.save(update_fields=["giveaway_tickets_enabled", "updated_at"])
        order = self._order(amount="10000.00")
        result = credit_tickets_for_order(order)
        self.assertEqual(result["tickets"], 0)
        self.assertFalse(GiveawayTicketBalance.objects.filter(user=self.user).exists())

    def test_dry_run_skip(self):
        order = self._order(amount="10000.00", dry_run=True)
        result = credit_tickets_for_order(order)
        self.assertEqual(result["tickets"], 0)
        self.assertEqual(GiveawayTicketLedgerEntry.objects.count(), 0)

    def test_threshold_change_uses_new_threshold(self):
        order = self._order(amount="3000.00")
        credit_tickets_for_order(order)
        bal = GiveawayTicketBalance.objects.get(user=self.user)
        self.assertEqual(bal.available, 0)
        self.assertEqual(bal.spend_remainder_uzs, Decimal("3000.00"))

        cfg = AppConfigSingleton.objects.get()
        cfg.giveaway_ticket_spend_uzs = Decimal("2000.00")
        cfg.save(update_fields=["giveaway_ticket_spend_uzs", "updated_at"])

        order2 = self._order(amount="1000.00")
        result = credit_tickets_for_order(order2)
        self.assertEqual(result["tickets"], 2)
        bal.refresh_from_db()
        self.assertEqual(bal.spend_remainder_uzs, Decimal("0.00"))

    def test_snapshot_shape(self):
        snap = tickets_snapshot(self.user)
        self.assertIn("available", snap)
        self.assertIn("threshold_uzs", snap)
        self.assertTrue(snap["enabled"])

    @patch("apps.core.giveaway_tickets.publish_user_event")
    def test_sse_only_when_tickets_gt_zero(self, publish):
        order = self._order(amount="1000.00")
        credit_tickets_for_order(order)
        publish.assert_not_called()

        order2 = self._order(amount="4000.00")
        with patch(
            "apps.core.giveaway_tickets.transaction.on_commit",
            side_effect=lambda fn: fn(),
        ):
            credit_tickets_for_order(order2)
        publish.assert_called_once()
        args, kwargs = publish.call_args
        self.assertEqual(args[1], "giveaway.tickets_credited")
        self.assertEqual(kwargs["data"]["tickets"], 1)
