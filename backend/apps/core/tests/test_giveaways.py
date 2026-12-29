from __future__ import annotations

import json
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.test import Client, TestCase
from django.utils import timezone

from apps.core.exceptions import ClientError
from apps.core.giveaways import (
    cancel_giveaway,
    draw_due_giveaways,
    draw_giveaway,
    get_giveaway_detail,
    list_giveaways_for_user,
    pick_random_ticket_from_pool,
    spend_tickets_for_entry,
)
from apps.core.giveaway_tickets import get_or_create_ticket_balance
from apps.core.models import (
    Giveaway,
    GiveawayParticipation,
    GiveawayPrize,
    GiveawayTicketBalance,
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

    def test_existing_prize_keeps_gift_after_it_becomes_inactive(self):
        prize = GiveawayPrize.objects.get(giveaway=self.giveaway, telegram_gift=self.gift)
        self.gift.is_available = False
        self.gift.save(update_fields=["is_available", "updated_at"])
        prize.refresh_from_db()
        prize.full_clean()

    def test_new_prize_rejects_inactive_gift(self):
        self.gift.is_available = False
        self.gift.save(update_fields=["is_available", "updated_at"])
        row = GiveawayPrize(giveaway=self.giveaway, telegram_gift=self.gift, sort_order=9)
        with self.assertRaises(ValidationError):
            row.full_clean()

    def test_existing_prize_cannot_switch_to_another_inactive_gift(self):
        prize = GiveawayPrize.objects.get(giveaway=self.giveaway, telegram_gift=self.gift)
        self.gift2.is_available = False
        self.gift2.save(update_fields=["is_available", "updated_at"])
        prize.telegram_gift = self.gift2
        with self.assertRaises(ValidationError):
            prize.full_clean()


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


class GiveawaySortAndCancelTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="gw_cancel", telegram_id=99301)
        self.other = User.objects.create_user(username="gw_cancel_b", telegram_id=99302)
        self.client = Client()
        from apps.core.jwt_auth import create_access_token

        token = create_access_token(user_id=self.user.id, telegram_id=self.user.telegram_id)
        self.auth = {"HTTP_AUTHORIZATION": f"Bearer {token}"}
        self.gift = TelegramGift.objects.create(
            gift_id="gw-cancel-gift",
            star_count=40,
            title_en="Cancel Gift",
            title_ru="Cancel Gift",
            title_uz="Cancel Gift",
            is_available=True,
            telegram_present=True,
        )

    def _fund(self, user: User, tickets: int) -> None:
        bal = get_or_create_ticket_balance(user)
        bal.available = tickets
        bal.lifetime_earned = tickets
        bal.spend_remainder_uzs = Decimal("12.50")
        bal.save(update_fields=["available", "lifetime_earned", "spend_remainder_uzs", "updated_at"])

    def _giveaway(self, *, hours: int, status: str = Giveaway.STATUS_ACTIVE, pool: int = 0) -> Giveaway:
        gw = Giveaway.objects.create(
            ends_at=timezone.now() + timedelta(hours=hours),
            status=status,
            ticket_pool_total=pool,
        )
        GiveawayPrize.objects.create(giveaway=gw, telegram_gift=self.gift, sort_order=0)
        return gw

    def test_list_date_sort_active_asc_completed_desc(self):
        later = self._giveaway(hours=5)
        sooner = self._giveaway(hours=1)
        active_items = list_giveaways_for_user(
            self.user, status="active", scope="all", sort="date", locale="en"
        )
        self.assertEqual([row["id"] for row in active_items], [str(sooner.id), str(later.id)])

        older = self._giveaway(hours=2, status=Giveaway.STATUS_COMPLETED)
        newer = self._giveaway(hours=8, status=Giveaway.STATUS_COMPLETED)
        cancelled = self._giveaway(hours=4, status=Giveaway.STATUS_CANCELLED)
        completed_items = list_giveaways_for_user(
            self.user, status="completed", scope="all", sort="date", locale="en"
        )
        self.assertEqual(
            [row["id"] for row in completed_items],
            [str(newer.id), str(cancelled.id), str(older.id)],
        )

    def test_cancelled_appears_in_completed_list(self):
        gw = self._giveaway(hours=3)
        self._fund(self.user, 10)
        spend_tickets_for_entry(self.user, gw, 4)
        cancel_giveaway(str(gw.id))

        res = self.client.get("/api/giveaways?status=completed&scope=all&sort=date", **self.auth)
        self.assertEqual(res.status_code, 200)
        items = {row["id"]: row for row in res.json()["items"]}
        self.assertIn(str(gw.id), items)
        row = items[str(gw.id)]
        self.assertEqual(row["status"], "cancelled")
        self.assertEqual(row["your_tickets"], 0)
        self.assertEqual(row["ticket_pool_total"], 0)
        self.assertFalse(row["entry_open"])
        self.assertFalse(row["drawing_pending"])

        active_res = self.client.get("/api/giveaways?status=active&scope=all&sort=date", **self.auth)
        active_ids = {item["id"] for item in active_res.json()["items"]}
        self.assertNotIn(str(gw.id), active_ids)

    def test_detail_cancelled_without_winners(self):
        gw = self._giveaway(hours=3)
        self._fund(self.user, 10)
        self._fund(self.other, 10)
        spend_tickets_for_entry(self.user, gw, 3)
        spend_tickets_for_entry(self.other, gw, 7)
        cancel_giveaway(str(gw.id))

        detail = get_giveaway_detail(str(gw.id), self.user, locale="en")
        self.assertEqual(detail["status"], "cancelled")
        self.assertNotIn("winners", detail)
        self.assertEqual(detail["your_tickets"], 0)
        self.assertEqual(detail["ticket_pool_total"], 0)
        self.assertFalse(detail["entry_open"])
        self.assertFalse(detail["drawing_pending"])
        top_ids = {row["user_id"] for row in detail["top_participants"]}
        self.assertEqual(top_ids, {self.user.id, self.other.id})

        res = self.client.get(f"/api/giveaways/{gw.id}", **self.auth)
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["status"], "cancelled")
        self.assertNotIn("winners", body)

    def test_cancel_refunds_available_only(self):
        gw = self._giveaway(hours=3)
        self._fund(self.user, 10)
        spend_tickets_for_entry(self.user, gw, 4)
        bal = get_or_create_ticket_balance(self.user)
        self.assertEqual(bal.available, 6)

        result = cancel_giveaway(str(gw.id))
        self.assertTrue(result["ok"])
        bal.refresh_from_db()
        self.assertEqual(bal.available, 10)
        self.assertEqual(bal.lifetime_earned, 10)
        self.assertEqual(bal.spend_remainder_uzs, Decimal("12.50"))
        gw.refresh_from_db()
        self.assertEqual(gw.status, Giveaway.STATUS_CANCELLED)
        self.assertIsNone(gw.drawn_at)
        self.assertIsNotNone(gw.completed_at)
        self.assertEqual(gw.ticket_pool_total, 0)
        self.assertEqual(gw.participant_count, 1)
        self.assertEqual(
            GiveawayParticipation.objects.get(giveaway=gw, user=self.user).tickets_total,
            0,
        )
        from apps.core.models import GiveawayEntry

        self.assertEqual(GiveawayEntry.objects.filter(giveaway=gw).count(), 1)

    def test_cancel_refunds_when_balance_row_missing(self):
        gw = self._giveaway(hours=3)
        self._fund(self.user, 10)
        spend_tickets_for_entry(self.user, gw, 4)
        GiveawayTicketBalance.objects.filter(user=self.user).delete()

        result = cancel_giveaway(str(gw.id))
        self.assertTrue(result["ok"])
        bal = GiveawayTicketBalance.objects.get(user=self.user)
        self.assertEqual(bal.available, 4)
        self.assertEqual(bal.lifetime_earned, 0)

    def test_second_cancel_does_not_credit_again(self):
        gw = self._giveaway(hours=3)
        self._fund(self.user, 8)
        spend_tickets_for_entry(self.user, gw, 5)
        first = cancel_giveaway(str(gw.id))
        self.assertTrue(first["ok"])
        second = cancel_giveaway(str(gw.id))
        self.assertTrue(second["ok"])
        self.assertTrue(second.get("skipped"))
        self.assertEqual(second.get("reason"), "already_cancelled")
        bal = get_or_create_ticket_balance(self.user)
        self.assertEqual(bal.available, 8)

    def test_cancel_draft_fails(self):
        gw = self._giveaway(hours=3, status=Giveaway.STATUS_DRAFT)
        result = cancel_giveaway(str(gw.id))
        self.assertFalse(result["ok"])
        self.assertEqual(result.get("reason"), "not_active")
        gw.refresh_from_db()
        self.assertEqual(gw.status, Giveaway.STATUS_DRAFT)

    def test_cancel_completed_fails(self):
        gw = self._giveaway(hours=3)
        self._fund(self.user, 5)
        spend_tickets_for_entry(self.user, gw, 2)
        _set_giveaway_ended_without_draw_signal(gw)
        draw_giveaway(str(gw.id), force=True)
        result = cancel_giveaway(str(gw.id))
        self.assertFalse(result["ok"])
        self.assertEqual(result.get("reason"), "already_drawn")
        bal = get_or_create_ticket_balance(self.user)
        self.assertEqual(bal.available, 3)

    @patch("apps.core.access.is_maintenance_active", return_value=False)
    def test_enter_cancelled_returns_404(self, _maint):
        gw = self._giveaway(hours=3)
        cancel_giveaway(str(gw.id))
        self._fund(self.user, 5)
        res = self.client.post(
            f"/api/giveaways/{gw.id}/enter",
            data=json.dumps({"tickets": 1}),
            content_type="application/json",
            **self.auth,
        )
        self.assertEqual(res.status_code, 404)
        body = res.json()
        self.assertEqual(body.get("code"), "NOT_FOUND")

    def test_draw_cancelled_skips(self):
        gw = self._giveaway(hours=3)
        self._fund(self.user, 5)
        spend_tickets_for_entry(self.user, gw, 2)
        cancel_giveaway(str(gw.id))
        result = draw_giveaway(str(gw.id), force=True)
        self.assertTrue(result["ok"])
        self.assertTrue(result.get("skipped"))
        gw.refresh_from_db()
        self.assertEqual(gw.status, Giveaway.STATUS_CANCELLED)
        self.assertEqual(GiveawayWinner.objects.filter(giveaway=gw).count(), 0)

    @patch("apps.core.giveaways.publish_user_event")
    def test_cancel_emits_cancelled_not_completed(self, publish_mock):
        gw = self._giveaway(hours=3)
        self._fund(self.user, 10)
        spend_tickets_for_entry(self.user, gw, 4)
        with self.captureOnCommitCallbacks(execute=True):
            cancel_giveaway(str(gw.id))
        from apps.core.domain_events import (
            GIVEAWAY_CANCELLED,
            GIVEAWAY_COMPLETED,
            GIVEAWAY_TICKETS_CREDITED,
        )

        kinds = [call.args[1] for call in publish_mock.call_args_list]
        self.assertIn(GIVEAWAY_CANCELLED, kinds)
        self.assertNotIn(GIVEAWAY_COMPLETED, kinds)
        self.assertNotIn(GIVEAWAY_TICKETS_CREDITED, kinds)
        cancel_calls = [c for c in publish_mock.call_args_list if c.args[1] == GIVEAWAY_CANCELLED]
        self.assertEqual(len(cancel_calls), 1)
        payload = cancel_calls[0].kwargs.get("data") or cancel_calls[0].args[2]
        self.assertEqual(payload["giveaway_id"], str(gw.id))
        self.assertEqual(payload["tickets"], 4)
        self.assertEqual(payload["available"], 10)


class GiveawayPrizeSnapshotTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="gw_snap", telegram_id=99401)
        self.gift = TelegramGift.objects.create(
            gift_id="gw-snap-gift",
            star_count=75,
            title_en="Frozen Bear",
            title_ru="Frozen Bear",
            title_uz="Frozen Bear",
            is_animated=False,
            is_available=True,
            telegram_present=True,
        )
        self.giveaway = Giveaway.objects.create(
            ends_at=timezone.now() + timedelta(hours=2),
            status=Giveaway.STATUS_ACTIVE,
            min_tickets_per_entry=1,
        )
        GiveawayPrize.objects.create(giveaway=self.giveaway, telegram_gift=self.gift, sort_order=0)

    def _fund(self, tickets: int) -> None:
        bal = get_or_create_ticket_balance(self.user)
        bal.available = tickets
        bal.lifetime_earned = tickets
        bal.save(update_fields=["available", "lifetime_earned", "updated_at"])

    def _mutate_catalog(self) -> None:
        self.gift.title_en = "Live Bear"
        self.gift.title_ru = "Live Bear"
        self.gift.title_uz = "Live Bear"
        self.gift.is_animated = True
        self.gift.save(update_fields=["title_en", "title_ru", "title_uz", "is_animated", "updated_at"])

    def _assert_public_prize_frozen(self, prize: dict) -> None:
        self.assertEqual(prize["title"], "Frozen Bear")
        self.assertFalse(prize["is_animated"])
        self.assertEqual(
            set(prize),
            {"id", "title", "preview_url", "thumb_url", "is_animated", "pattern_color"},
        )

    def test_draw_keeps_frozen_titles_on_detail_and_list(self):
        self._fund(5)
        spend_tickets_for_entry(self.user, self.giveaway, 2)
        _set_giveaway_ended_without_draw_signal(self.giveaway)
        draw_giveaway(str(self.giveaway.id), force=True)
        prize = GiveawayPrize.objects.get(giveaway=self.giveaway)
        self.assertIsNotNone(prize.snapshot_taken_at)
        self.assertEqual(prize.snapshot_title_en, "Frozen Bear")
        self.assertEqual(prize.snapshot_telegram_gift_id, "gw-snap-gift")
        self.assertTrue(prize.snapshot_preview_url)
        self.assertTrue(prize.snapshot_thumb_url)

        self._mutate_catalog()
        detail = get_giveaway_detail(str(self.giveaway.id), self.user, locale="en")
        self._assert_public_prize_frozen(detail["prizes"][0])
        self._assert_public_prize_frozen(detail["prizes_preview"][0])

        items = list_giveaways_for_user(
            self.user, status="completed", scope="all", sort="date", locale="en"
        )
        row = next(item for item in items if item["id"] == str(self.giveaway.id))
        self._assert_public_prize_frozen(row["prizes_preview"][0])

    def test_cancel_keeps_frozen_titles_on_detail_and_list(self):
        self._fund(5)
        spend_tickets_for_entry(self.user, self.giveaway, 2)
        cancel_giveaway(str(self.giveaway.id))
        prize = GiveawayPrize.objects.get(giveaway=self.giveaway)
        self.assertIsNotNone(prize.snapshot_taken_at)
        self.assertEqual(prize.snapshot_telegram_gift_id, "gw-snap-gift")
        self.assertTrue(prize.snapshot_preview_url)
        self.assertTrue(prize.snapshot_thumb_url)

        self._mutate_catalog()
        detail = get_giveaway_detail(str(self.giveaway.id), self.user, locale="en")
        self._assert_public_prize_frozen(detail["prizes"][0])

        items = list_giveaways_for_user(
            self.user, status="completed", scope="all", sort="date", locale="en"
        )
        row = next(item for item in items if item["id"] == str(self.giveaway.id))
        self._assert_public_prize_frozen(row["prizes_preview"][0])

    def test_active_giveaway_shows_live_titles(self):
        self._mutate_catalog()
        detail = get_giveaway_detail(str(self.giveaway.id), self.user, locale="en")
        self.assertEqual(detail["prizes"][0]["title"], "Live Bear")
        self.assertTrue(detail["prizes"][0]["is_animated"])
        prize = GiveawayPrize.objects.get(giveaway=self.giveaway)
        self.assertIsNone(prize.snapshot_taken_at)

        items = list_giveaways_for_user(
            self.user, status="active", scope="all", sort="date", locale="en"
        )
        row = next(item for item in items if item["id"] == str(self.giveaway.id))
        self.assertEqual(row["prizes_preview"][0]["title"], "Live Bear")
        self.assertTrue(row["prizes_preview"][0]["is_animated"])

    def test_winners_use_frozen_titles(self):
        self._fund(5)
        spend_tickets_for_entry(self.user, self.giveaway, 2)
        _set_giveaway_ended_without_draw_signal(self.giveaway)
        draw_giveaway(str(self.giveaway.id), force=True)
        self._mutate_catalog()

        detail = get_giveaway_detail(str(self.giveaway.id), self.user, locale="en")
        self.assertEqual(len(detail["winners"]), 1)
        self.assertEqual(detail["winners"][0]["prize_title"], "Frozen Bear")
        self.assertEqual(
            set(detail["winners"][0])
            & {"prize_title", "prize_preview_url", "prize_thumb_url"},
            {"prize_title", "prize_preview_url", "prize_thumb_url"},
        )

    def test_list_and_detail_prize_queries_do_not_scale_per_prize(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        def _add_prizes(giveaway: Giveaway, start: int, count: int) -> None:
            for i in range(start, start + count):
                gift = TelegramGift.objects.create(
                    gift_id=f"gw-snap-extra-{giveaway.id}-{i}",
                    star_count=10 + i,
                    title_en=f"Extra {i}",
                    title_ru=f"Extra {i}",
                    title_uz=f"Extra {i}",
                    is_available=True,
                    telegram_present=True,
                )
                GiveawayPrize.objects.create(giveaway=giveaway, telegram_gift=gift, sort_order=i)

        _add_prizes(self.giveaway, 1, 1)
        with CaptureQueriesContext(connection) as small_detail:
            get_giveaway_detail(str(self.giveaway.id), self.user, locale="en")
        with CaptureQueriesContext(connection) as small_list:
            list_giveaways_for_user(
                self.user, status="active", scope="all", sort="date", locale="en"
            )

        _add_prizes(self.giveaway, 2, 4)
        with CaptureQueriesContext(connection) as large_detail:
            get_giveaway_detail(str(self.giveaway.id), self.user, locale="en")
        with CaptureQueriesContext(connection) as large_list:
            list_giveaways_for_user(
                self.user, status="active", scope="all", sort="date", locale="en"
            )

        self.assertLessEqual(len(large_detail), len(small_detail) + 2)
        self.assertLessEqual(len(large_list), len(small_list) + 2)
