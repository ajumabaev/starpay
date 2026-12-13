from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import Client, TestCase
from django.utils import timezone

from apps.core.exceptions import ClientError
from apps.core.giveaways import (
    draw_due_giveaways,
    draw_giveaway,
    get_giveaway_detail,
    pick_random_ticket_from_pool,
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


def _set_giveaway_ended_without_draw_signal(giveaway: Giveaway) -> None:
    """Past ends_at without post_save (avoids immediate sync draw in tests)."""
    Giveaway.objects.filter(pk=giveaway.pk).update(ends_at=timezone.now() - timedelta(seconds=1))
    giveaway.refresh_from_db()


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
        _set_giveaway_ended_without_draw_signal(self.giveaway)
        with patch("apps.core.giveaways.run_giveaway_draw_if_due", return_value=False):
            detail = get_giveaway_detail(str(self.giveaway.id), self.user_a, locale="en")
        self.assertFalse(detail["entry_open"])
        self.assertTrue(detail["drawing_pending"])

    def test_draw_stops_when_ticket_pool_empty_before_all_prizes(self):
        self._fund(self.user_a, 5)
        spend_tickets_for_entry(self.user_a, self.giveaway, 1)
        _set_giveaway_ended_without_draw_signal(self.giveaway)
        result = draw_giveaway(str(self.giveaway.id), force=True)
        self.assertTrue(result["ok"])
        self.assertEqual(result["winners"], 1)
        self.giveaway.refresh_from_db()
        self.assertEqual(self.giveaway.status, Giveaway.STATUS_COMPLETED)
        self.assertEqual(GiveawayWinner.objects.filter(giveaway=self.giveaway).count(), 1)
        self.assertEqual(
            GiveawayWinner.objects.filter(giveaway=self.giveaway).get().place,
            1,
        )

    def test_draw_without_participants(self):
        self.giveaway.ends_at = timezone.now() - timedelta(minutes=1)
        self.giveaway.save(update_fields=["ends_at", "updated_at"])
        result = draw_giveaway(str(self.giveaway.id), force=True)
        self.assertTrue(result["ok"])
        self.giveaway.refresh_from_db()
        self.assertEqual(self.giveaway.status, Giveaway.STATUS_COMPLETED)
        self.assertEqual(GiveawayWinner.objects.filter(giveaway=self.giveaway).count(), 0)

    def test_pick_random_ticket_respects_pool_ratio(self):
        import random

        rng = random.Random(42)
        counts = {1: 0, 2: 0}
        for _ in range(500):
            uid = pick_random_ticket_from_pool([(1, 1), (2, 99)], rng=rng)
            counts[uid] += 1
        self.assertGreater(counts[2], counts[1] * 5)

    def test_draw_burns_all_participation_tickets_after_complete(self):
        self._fund(self.user_a, 5)
        self._fund(self.user_b, 5)
        spend_tickets_for_entry(self.user_a, self.giveaway, 2)
        spend_tickets_for_entry(self.user_b, self.giveaway, 3)
        _set_giveaway_ended_without_draw_signal(self.giveaway)
        draw_giveaway(str(self.giveaway.id), force=True)
        self.assertEqual(
            GiveawayParticipation.objects.filter(giveaway=self.giveaway, tickets_total__gt=0).count(),
            0,
        )
        detail = get_giveaway_detail(str(self.giveaway.id), self.user_a, locale="en")
        self.assertEqual(detail["your_tickets"], 2)

    def test_pick_random_ticket_consumes_ticket(self):
        import random

        rng = random.Random(7)
        solo = [(99, 1)]
        self.assertEqual(pick_random_ticket_from_pool(solo, rng=rng), 99)
        self.assertEqual(solo, [])

        pool = [(10, 1), (20, 2)]
        pick_random_ticket_from_pool(pool, rng=random.Random(0))
        self.assertEqual(sum(count for _, count in pool), 2)

    def test_draw_two_prizes_two_participants(self):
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
        prize_ids = {w.giveaway_prize_id for w in winners}
        self.assertEqual(len(prize_ids), 2)
        for w in winners:
            self.assertIsNotNone(w.user_gift_id)
            ug = UserGift.objects.get(pk=w.user_gift_id)
            self.assertEqual(ug.source, UserGift.SOURCE_GIVEAWAY)

    def test_draw_same_user_can_win_multiple_prizes(self):
        self._fund(self.user_a, 50)
        spend_tickets_for_entry(self.user_a, self.giveaway, 10)
        self.giveaway.ends_at = timezone.now() - timedelta(minutes=1)
        self.giveaway.save(update_fields=["ends_at", "updated_at"])

        with patch(
            "apps.core.giveaways.pick_random_ticket_from_pool",
            side_effect=[self.user_a.id, self.user_a.id],
        ):
            result = draw_giveaway(str(self.giveaway.id), force=True)
        self.assertTrue(result["ok"])
        winners = list(
            GiveawayWinner.objects.filter(giveaway=self.giveaway).order_by("place")
        )
        self.assertEqual(len(winners), 2)
        self.assertEqual(winners[0].user_id, self.user_a.id)
        self.assertEqual(winners[1].user_id, self.user_a.id)
        self.assertEqual(UserGift.objects.filter(user=self.user_a).count(), 2)

    def test_detail_winners_stable_draw_order(self):
        self._fund(self.user_a, 50)
        self._fund(self.user_b, 50)
        spend_tickets_for_entry(self.user_a, self.giveaway, 10)
        spend_tickets_for_entry(self.user_b, self.giveaway, 10)
        self.giveaway.ends_at = timezone.now() - timedelta(minutes=1)
        self.giveaway.save(update_fields=["ends_at", "updated_at"])

        with patch(
            "apps.core.giveaways.pick_random_ticket_from_pool",
            side_effect=[self.user_a.id, self.user_b.id],
        ):
            draw_giveaway(str(self.giveaway.id), force=True)

        first = get_giveaway_detail(str(self.giveaway.id), self.user_a, locale="en")
        second = get_giveaway_detail(str(self.giveaway.id), self.user_b, locale="ru")
        places = [row["place"] for row in first["winners"]]
        self.assertEqual(places, [1, 2])
        self.assertEqual([row["place"] for row in second["winners"]], places)
        self.assertEqual(
            [row["id"] for row in first["winners"]],
            [row["id"] for row in second["winners"]],
        )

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

        token = create_access_token(user_id=self.user.id, telegram_id=self.user.telegram_id)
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
            ends_at=timezone.now() + timedelta(days=1),
            status=Giveaway.STATUS_ACTIVE,
            ticket_pool_total=100,
        )
        GiveawayPrize.objects.create(giveaway=self.active, telegram_gift=self.gift, sort_order=0)

    def test_list_sort_pool(self):
        low = Giveaway.objects.create(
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


class GiveawayDevSimulationTests(TestCase):
    """Multi-user tickets → auto due draw → prizes in inventory → detail API for FE."""

    def setUp(self):
        self.user_a = User.objects.create_user(username="dev_gw_a", telegram_id=88101)
        self.user_b = User.objects.create_user(username="dev_gw_b", telegram_id=88102)
        self.user_c = User.objects.create_user(username="dev_gw_c", telegram_id=88103)
        self.gift = TelegramGift.objects.create(
            gift_id="dev-gw-gift-1",
            star_count=50,
            title_en="Prize A",
            title_ru="Prize A",
            title_uz="Prize A",
            is_available=True,
            telegram_present=True,
        )
        self.gift2 = TelegramGift.objects.create(
            gift_id="dev-gw-gift-2",
            star_count=80,
            title_en="Prize B",
            title_ru="Prize B",
            title_uz="Prize B",
            is_available=True,
            telegram_present=True,
        )
        self.giveaway = Giveaway.objects.create(
            ends_at=timezone.now() + timedelta(hours=1),
            status=Giveaway.STATUS_ACTIVE,
            min_tickets_per_entry=1,
        )
        GiveawayPrize.objects.create(giveaway=self.giveaway, telegram_gift=self.gift, sort_order=0)
        GiveawayPrize.objects.create(giveaway=self.giveaway, telegram_gift=self.gift2, sort_order=1)
        for user in (self.user_a, self.user_b, self.user_c):
            bal = get_or_create_ticket_balance(user)
            bal.available = 100
            bal.lifetime_earned = 100
            bal.save(update_fields=["available", "lifetime_earned", "updated_at"])

    def _auth_client(self, user: User) -> Client:
        from apps.core.jwt_auth import create_access_token

        client = Client()
        token = create_access_token(user_id=user.id, telegram_id=user.telegram_id)
        client.defaults["HTTP_AUTHORIZATION"] = f"Bearer {token}"
        return client

    def test_multi_user_draw_due_pipeline(self):
        spend_tickets_for_entry(self.user_a, self.giveaway, 10)
        spend_tickets_for_entry(self.user_b, self.giveaway, 40)
        spend_tickets_for_entry(self.user_c, self.giveaway, 50)
        self.giveaway.refresh_from_db()
        self.assertEqual(self.giveaway.ticket_pool_total, 100)
        self.assertEqual(self.giveaway.participant_count, 3)

        _set_giveaway_ended_without_draw_signal(self.giveaway)

        with patch(
            "apps.core.giveaways.pick_random_ticket_from_pool",
            side_effect=[self.user_c.id, self.user_b.id],
        ):
            pipeline = draw_due_giveaways()

        self.assertGreaterEqual(pipeline["count"], 1)
        self.giveaway.refresh_from_db()
        self.assertEqual(self.giveaway.status, Giveaway.STATUS_COMPLETED)
        self.assertIsNotNone(self.giveaway.drawn_at)

        winners = list(GiveawayWinner.objects.filter(giveaway=self.giveaway).order_by("place"))
        self.assertEqual(len(winners), 2)
        self.assertEqual([w.place for w in winners], [1, 2])
        self.assertEqual(winners[0].user_id, self.user_c.id)
        self.assertEqual(winners[1].user_id, self.user_b.id)
        for w in winners:
            self.assertIsNotNone(w.user_gift_id)
            ug = UserGift.objects.get(pk=w.user_gift_id)
            self.assertEqual(ug.source, UserGift.SOURCE_GIVEAWAY)
            self.assertEqual(ug.status, UserGift.STATUS_IN_INVENTORY)

    def test_detail_and_http_api_after_draw(self):
        spend_tickets_for_entry(self.user_a, self.giveaway, 5)
        spend_tickets_for_entry(self.user_b, self.giveaway, 15)
        spend_tickets_for_entry(self.user_c, self.giveaway, 25)
        _set_giveaway_ended_without_draw_signal(self.giveaway)

        with patch(
            "apps.core.giveaways.pick_random_ticket_from_pool",
            side_effect=[self.user_a.id, self.user_c.id],
        ):
            draw_due_giveaways()

        gid = str(self.giveaway.id)
        for viewer in (self.user_a, self.user_b, self.user_c):
            detail = get_giveaway_detail(gid, viewer, locale="en")
            self.assertEqual(detail["status"], "completed")
            self.assertFalse(detail["entry_open"])
            self.assertFalse(detail["drawing_pending"])
            self.assertEqual(len(detail["winners"]), 2)
            self.assertEqual([w["place"] for w in detail["winners"]], [1, 2])
            self.assertEqual(detail["winners"][0]["user_id"], self.user_a.id)
            self.assertEqual(detail["winners"][1]["user_id"], self.user_c.id)
            top_ids = {row["user_id"] for row in detail["top_participants"]}
            self.assertEqual(top_ids, {self.user_a.id, self.user_b.id, self.user_c.id})

        client = self._auth_client(self.user_b)
        res = client.get(f"/api/giveaways/{gid}")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["status"], "completed")
        self.assertEqual(len(body["winners"]), 2)
        self.assertIn("user_id", body["winners"][0])
        self.assertIn("prize_title", body["winners"][0])

    def test_schedule_runs_sync_draw_when_already_ended(self):
        spend_tickets_for_entry(self.user_a, self.giveaway, 3)
        with patch("apps.core.giveaways.run_giveaway_draw_if_due") as draw_mock:
            draw_mock.return_value = True
            self.giveaway.ends_at = timezone.now() - timedelta(seconds=5)
            self.giveaway.save(update_fields=["ends_at", "updated_at"])
            draw_mock.assert_called_once_with(str(self.giveaway.id))

    def test_detail_triggers_sync_draw_when_due(self):
        spend_tickets_for_entry(self.user_a, self.giveaway, 4)
        spend_tickets_for_entry(self.user_b, self.giveaway, 6)
        _set_giveaway_ended_without_draw_signal(self.giveaway)

        detail = get_giveaway_detail(str(self.giveaway.id), self.user_a, locale="en")
        self.assertEqual(detail["status"], "completed")
        self.assertFalse(detail["drawing_pending"])
        self.assertGreaterEqual(len(detail["winners"]), 1)

    @patch("apps.core.giveaways.publish_user_event")
    def test_draw_emits_inventory_and_completed_events(self, publish_mock):
        spend_tickets_for_entry(self.user_a, self.giveaway, 7)
        spend_tickets_for_entry(self.user_b, self.giveaway, 3)
        _set_giveaway_ended_without_draw_signal(self.giveaway)

        with self.captureOnCommitCallbacks(execute=True):
            with patch(
                "apps.core.giveaways.pick_random_ticket_from_pool",
                side_effect=[self.user_a.id, self.user_b.id],
            ):
                draw_giveaway(str(self.giveaway.id), force=True)

        kinds = [call.args[1] for call in publish_mock.call_args_list]
        from apps.core.domain_events import GIVEAWAY_COMPLETED, INVENTORY_CHANGED

        self.assertIn(INVENTORY_CHANGED, kinds)
        self.assertIn(GIVEAWAY_COMPLETED, kinds)
        inv_calls = [c for c in publish_mock.call_args_list if c.args[1] == INVENTORY_CHANGED]
        self.assertEqual(len(inv_calls), 2)