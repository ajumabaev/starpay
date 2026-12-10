from datetime import date, datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.test import TestCase
from django.utils import timezone

from apps.core.models import (
    AppConfigSingleton,
    BuyOrder,
    PrizeContestWeek,
    PrizeLeaderboardDailyPlace,
    PrizeLeaderboardNotifyLog,
    User,
)
from apps.core.prize_leaderboard_notifications import (
    _daily_message_for_variant,
    channel_public_message_link,
    compute_daily_variant,
    process_prize_leaderboard_notifications,
    publish_prize_week_results,
    should_send_daily_rank_dm,
)


class PrizeLeaderboardNotificationsTests(TestCase):
    def setUp(self):
        self.cfg = AppConfigSingleton.objects.create(
            prize_leaderboard_enabled=True,
            bot_enabled=True,
            bot_token="123:ABC",
            community_url="https://t.me/testchannel",
        )
        self.user = User.objects.create(
            telegram_id=9001,
            locale="ru",
            timezone="Asia/Tashkent",
        )
        week_key, starts_at, ends_at = "2025-W49", timezone.now() - timedelta(days=3), timezone.now() + timedelta(days=4)
        self.week = PrizeContestWeek.objects.create(
            week_key=week_key,
            starts_at=starts_at,
            ends_at=ends_at,
            status=PrizeContestWeek.STATUS_OPEN,
        )
        BuyOrder.objects.create(
            user=self.user,
            number=1,
            status=BuyOrder.STATUS_COMPLETED,
            amount_fiat=Decimal("10.00"),
            completed_at=timezone.now(),
        )

    def test_daily_message_place_and_drop(self):
        self.assertIn("1 месте", _daily_message_for_variant(locale="ru", variant="hold:1"))
        self.assertIn("вышли", _daily_message_for_variant(locale="ru", variant="drop"))
        self.assertIn("поднялось", _daily_message_for_variant(locale="ru", variant="rise"))

    def test_stuck_hold_skips_repeat(self):
        self.assertEqual(compute_daily_variant(place=1, prev_place=1), "hold:1")
        PrizeLeaderboardNotifyLog.objects.create(
            user=self.user,
            week_key=self.week.week_key,
            notify_key="daily_last:hold:1",
        )
        self.assertFalse(
            should_send_daily_rank_dm(
                user_id=self.user.id,
                week_key=self.week.week_key,
                variant="hold:1",
                prev_place=1,
                place=1,
            )
        )
        self.assertTrue(
            should_send_daily_rank_dm(
                user_id=self.user.id,
                week_key=self.week.week_key,
                variant="rise",
                prev_place=2,
                place=1,
            )
        )

    def test_new_week_resets_daily_streak_memory(self):
        PrizeLeaderboardNotifyLog.objects.create(
            user=self.user,
            week_key="2025-W48",
            notify_key="daily_last:hold:1",
        )
        self.assertTrue(
            should_send_daily_rank_dm(
                user_id=self.user.id,
                week_key="2025-W49",
                variant="hold:1",
                prev_place=1,
                place=1,
            )
        )

    def test_channel_link_username(self):
        link = channel_public_message_link(
            community_url="https://t.me/MyChannel",
            message_id=42,
        )
        self.assertEqual(link, "https://t.me/MyChannel/42")

    @patch("apps.core.prize_leaderboard_notifications._bot_dm", return_value=True)
    @patch("apps.core.prize_leaderboard_notifications.prize_rank_by_user", return_value={})
    def test_daily_notify_once(self, _rank, _dm):
        fixed = datetime(2025, 12, 10, 7, 5, tzinfo=dt_timezone.utc)
        with patch("apps.core.prize_leaderboard_notifications.tashkent_week_bounds") as bounds:
            bounds.return_value = (
                self.week.week_key,
                self.week.starts_at,
                self.week.ends_at,
            )
            with patch("apps.core.prize_leaderboard.ensure_current_open_week", return_value=self.week):
                with patch("apps.core.prize_leaderboard_notifications.participant_user_ids", return_value={self.user.id}):
                    with patch("apps.core.prize_leaderboard_notifications.dj_timezone.now", return_value=fixed):
                        r1 = process_prize_leaderboard_notifications(now=fixed)
                        r2 = process_prize_leaderboard_notifications(now=fixed)
        self.assertEqual(r1.get("daily_sent"), 1)
        self.assertEqual(r2.get("daily_sent"), 0)
        self.assertEqual(
            PrizeLeaderboardNotifyLog.objects.filter(user=self.user, week_key=self.week.week_key).count(),
            1,
        )
        snap = PrizeLeaderboardDailyPlace.objects.get(user=self.user, week_key=self.week.week_key)
        self.assertEqual(snap.local_date, fixed.astimezone(ZoneInfo("Asia/Tashkent")).date())

    @patch(
        "apps.core.prize_leaderboard_notifications.notify_prize_results_dms",
        return_value={"congrats_sent": 0, "dm_sent": 0},
    )
    @patch("apps.core.prize_leaderboard_notifications.tg_api")
    def test_publish_results_idempotent(self, tg_api, _dm):
        tg_api.return_value = {"message_id": 99, "chat": {"id": -100123}}
        r1 = publish_prize_week_results(week_id=self.week.pk)
        self.assertTrue(r1.get("ok"))
        r2 = publish_prize_week_results(week_id=self.week.pk)
        self.assertEqual(r2.get("skipped"), "already_posted")
        tg_api.assert_called_once()