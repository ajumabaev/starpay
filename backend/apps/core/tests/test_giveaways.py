from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from django.test import Client, TestCase
from django.utils import timezone

from apps.core.exceptions import ClientError
from apps.core.giveaways import (
    draw_giveaway,
    get_giveaway_detail,
    pick_weighted_winner,
    spend_tickets_for_entry,
)
from apps.core.giveaway_tickets import get_or_create_ticket_balance
from apps.core.models import (
    Giveaway,
    GiveawayParticipation,
    GiveawayPrize,
    GiveawayWinner,
    TelegramGift,
    User,
    UserGift,
)


class GiveawayServiceTests(TestCase):
    def setUp(self):
        self.user_a = User.objects.create_user(username="gw_a", telegram_id=99101)
        self.user_b = User.objects.create_user(username="gw_b", telegram_id=99102)
        self.user_c = User.objects.create_user(username="gw_c", telegram_id=99103)
        self.gift = TelegramGift.objects.create(
            gift_id="gw-test-gift",
            star_count=100,
            title_en="Pool Float",
            title_ru="Pool Float",
            title_uz="Pool Float",
            is_available=True,
            telegram_present=True,
        )
        self.gift2 = TelegramGift.objects.create(
            gift_id="gw-test-gift-2",
            star_count=200,
            title_en="Lunar Snake",
            title_ru="Lunar Snake",
            title_uz="Lunar Snake",
            is_available=True,
            telegram_present=True,
        )
        ends = timezone.now() + timedelta(hours=2)
        self.giveaway = Giveaway.objects.create(
            title="Test draw",
            ends_at=ends,
            status=Giveaway.STATUS_ACTIVE,
            min_tickets_per_entry=1,
        )
        GiveawayPrize.objects.create(giveaway=self.giveaway, telegram_gift=self.gift, sort_order=0)
        GiveawayPrize.objects.create(giveaway=self.giveaway, telegram_gift=self.gift2, sort_order=1)

    def _fund(self, user: User, tickets: int) -> None:
        bal = get_or_create_ticket_balance(user)
        bal.available = tickets
        bal.lifetime_earned = tickets
        bal.save(update_fields=["available", "lifetime_earned", "updated_at"])

    def test_enter_spends_tickets_and_aggregates(self):
        self._fund(self.user_a, 5)
        result = spend_tickets_for_entry(self.user_a, self.giveaway, 3)
        self.assertTrue(result["ok"])
        self.assertEqual(result["available"], 2)
        self.assertEqual(result["your_tickets"], 3)
        part = GiveawayParticipation.objects.get(giveaway=self.giveaway, user=self.user_a)
        self.assertEqual(part.tickets_total, 3)
        self.giveaway.refresh_from_db()
        self.assertEqual(self.giveaway.ticket_pool_total, 3)
        self.assertEqual(self.giveaway.participant_count, 1)

    def test_enter_insufficient_raises(self):
        self._fund(self.user_a, 1)
        with self.assertRaises(ClientError) as ctx:
            spend_tickets_for_entry(self.user_a, self.giveaway, 2)
        self.assertEqual(ctx.exception.code, "INSUFFICIENT_TICKETS")

    def test_enter_after_ends_at(self):
        self._fund(self.user_a, 5)
        self.giveaway.ends_at = timezone.now() - timedelta(minutes=1)
        self.giveaway.save(update_fields=["ends_at", "updated_at"])
        with self.assertRaises(ClientError) as ctx:
            spend_tickets_for_entry(self.user_a, self.giveaway, 1)
        self.assertEqual(ctx.exception.code, "GIVEAWAY_ENDED")

    def test_idempotency_replay(self):
        self._fund(self.user_a, 10)
        spend_tickets_for_entry(self.user_a, self.giveaway, 2, idempotency_key="idem-1")
        again = spend_tickets_for_entry(self.user_a, self.giveaway, 2, idempotency_key="idem-1")
        self.assertTrue(again["idempotent"])
        self.assertEqual(
            GiveawayParticipation.objects.get(giveaway=self.giveaway, user=self.user_a).tickets_total,
            2,
        )

    def test_idempotency_conflict_other_user(self):
        self._fund(self.user_a, 5)
        self._fund(self.user_b, 5)
        spend_tickets_for_entry(self.user_a, self.giveaway, 1, idempotency_key="shared-key")
        with self.assertRaises(ClientError) as ctx:
            spend_tickets_for_entry(self.user_b, self.giveaway, 1, idempotency_key="shared-key")
        self.assertEqual(ctx.exception.code, "IDEMPOTENCY_CONFLICT")

    def test_drawing_pending_flags(self):
        self.giveaway.ends_at = timezone.now() - timedelta(minutes=5)
        self.giveaway.save(update_fields=["ends_at", "updated_at"])
        detail = get_giveaway_detail(str(self.giveaway.id), self.user_a, locale="en")
        self.assertFalse(detail["entry_open"])
        self.assertTrue(detail["drawing_pending"])

    def test_draw_without_participants(self):
        self.giveaway.ends_at = timezone.now() - timedelta(minutes=1)
        self.giveaway.save(update_fields=["ends_at", "updated_at"])
        result = draw_giveaway(str(self.giveaway.id), force=True)
        self.assertTrue(result["ok"])
        self.giveaway.refresh_from_db()
        self.assertEqual(self.giveaway.status, Giveaway.STATUS_COMPLETED)
        self.assertEqual(GiveawayWinner.objects.filter(giveaway=self.giveaway).count(), 0)

    def test_pick_weighted_winner_respects_weights(self):
        import random

        rng = random.Random(42)
        counts = {1: 0, 2: 0}
        for _ in range(500):
            uid = pick_weighted_winner([(1, 1), (2, 99)], rng=rng)
            counts[uid] += 1
        self.assertGreater(counts[2], counts[1] * 5)

    def test_draw_one_prize_per_user(self):
        self._fund(self.user_a, 50)
        self._fund(self.user_b, 50)
        spend_tickets_for_entry(self.user_a, self.giveaway, 10)
        spend_tickets_for_entry(self.user_b, self.giveaway, 10)
        self.giveaway.ends_at = timezone.now() - timedelta(minutes=1)
        self.giveaway.save(update_fields=["ends_at", "updated_at"])

        result = draw_giveaway(str(self.giveaway.id), force=True)
        self.assertTrue(result["ok"])
        winners = list(GiveawayWinner.objects.filter(giveaway=self.giveaway))
        self.assertEqual(len(winners), 2)
        user_ids = {w.user_id for w in winners}
        self.assertEqual(len(user_ids), 2)
        for w in winners:
            self.assertIsNotNone(w.user_gift_id)
            ug = UserGift.objects.get(pk=w.user_gift_id)
            self.assertEqual(ug.source, UserGift.SOURCE_GIVEAWAY)

    def test_draw_idempotent(self):
        self._fund(self.user_a, 5)
        spend_tickets_for_entry(self.user_a, self.giveaway, 2)
        self.giveaway.ends_at = timezone.now() - timedelta(minutes=1)
        self.giveaway.save(update_fields=["ends_at", "updated_at"])
        first = draw_giveaway(str(self.giveaway.id), force=True)
        second = draw_giveaway(str(self.giveaway.id), force=True)
        self.assertTrue(first["ok"])
        self.assertTrue(second.get("skipped"))


class GiveawayApiTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="gw_api", telegram_id=99200)
        self.client = Client()
        from apps.core.jwt_auth import create_access_token

        token = create_access_token(self.user)
        self.auth = {"HTTP_AUTHORIZATION": f"Bearer {token}"}
        self.gift = TelegramGift.objects.create(
            gift_id="gw-api-gift",
            star_count=50,
            title_en="Gift",
            title_ru="Gift",
            title_uz="Gift",
            is_available=True,
            telegram_present=True,
        )
        self.active = Giveaway.objects.create(
            title="Active GW",
            ends_at=timezone.now() + timedelta(days=1),
            status=Giveaway.STATUS_ACTIVE,
            ticket_pool_total=100,
        )
        GiveawayPrize.objects.create(giveaway=self.active, telegram_gift=self.gift, sort_order=0)

    def test_list_sort_pool(self):
        low = Giveaway.objects.create(
            title="Low pool",
            ends_at=timezone.now() + timedelta(days=2),
            status=Giveaway.STATUS_ACTIVE,
            ticket_pool_total=10,
        )
        GiveawayPrize.objects.create(giveaway=low, telegram_gift=self.gift, sort_order=0)
        res = self.client.get("/api/giveaways?status=active&scope=all&sort=pool", **self.auth)
        self.assertEqual(res.status_code, 200)
        body = res.json()
        totals = [row["ticket_pool_total"] for row in body["items"]]
        self.assertEqual(totals, sorted(totals, reverse=True))