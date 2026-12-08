"""Top-buyers leaderboard periods in the viewer timezone."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase, TestCase, override_settings

from apps.core.leaderboards import (
    LEADERBOARD_LIMIT,
    _attach_avatar_urls,
    build_leaderboards,
    period_bounds_utc,
)
from apps.core.models import Asset, BuyOrder, User


@override_settings(DEBUG=True)
class LeaderboardTests(TestCase):
    def setUp(self):
        self.tz_name = "Asia/Tashkent"
        self.viewer = User.objects.create_user(
            username="tg_lb_viewer",
            telegram_id=9001,
            telegram_username="viewer",
            telegram_first_name="Viewer",
            timezone=self.tz_name,
        )
        self.asset, _ = Asset.objects.update_or_create(
            symbol="STARS",
            defaults={"name": "Telegram Stars", "is_enabled": True},
        )
        self.tz = ZoneInfo(self.tz_name)
        self.now_utc = datetime(2026, 8, 5, 12, 0, tzinfo=dt_timezone.utc)  # Wed in Tashkent

    def _user(self, tid: int, name: str) -> User:
        return User.objects.create_user(
            username=f"tg_lb_{tid}",
            telegram_id=tid,
            telegram_username=name.lower(),
            telegram_first_name=name,
            timezone=self.tz_name,
        )

    def _order(self, user: User, amount: str, completed_at: datetime) -> BuyOrder:
        return BuyOrder.objects.create(
            user=user,
            asset=self.asset,
            number=BuyOrder.objects.count() + 1000,
            status=BuyOrder.STATUS_COMPLETED,
            amount_crypto=Decimal("50"),
            recipient=user.telegram_username or "user",
            destination_address=user.telegram_username or "user",
            fiat_currency="UZS",
            amount_fiat=Decimal(amount),
            amount_usdt_cost=Decimal("1"),
            amount_usdt_charged=Decimal("1.03"),
            margin_percent=3,
            completed_at=completed_at,
            idempotency_key=f"lb-{user.id}-{amount}-{completed_at.timestamp()}",
        )

    def test_period_bounds_local_calendar(self):
        bounds = period_bounds_utc(now=self.now_utc, tz=self.tz)
        daily_start, daily_end = bounds["daily"]
        self.assertEqual(daily_start.astimezone(self.tz).day, 5)
        self.assertEqual((daily_end - daily_start), timedelta(days=1))
        week_start, week_end = bounds["weekly"]
        self.assertEqual(week_start.astimezone(self.tz).weekday(), 0)
        self.assertEqual((week_end - week_start), timedelta(days=7))

    def test_top_five_sorted_and_capped(self):
        users = [self._user(9100 + i, f"U{i}") for i in range(7)]
        day_local = self.now_utc.astimezone(self.tz).replace(hour=10, minute=0, second=0, microsecond=0)
        for i, user in enumerate(users):
            self._order(user, str(1000 * (i + 1)), day_local.astimezone(dt_timezone.utc))

        with patch("apps.core.leaderboards.dj_timezone.now", return_value=self.now_utc):
            data = build_leaderboards(viewer=self.viewer)

        self.assertEqual(data["mode"], "periodic")
        self.assertIsNone(data["prize"])
        self.assertEqual(data["server_now"], self.now_utc.isoformat())
        self.assertIn("remaining_ms", data["periods"]["daily"])
        self.assertGreaterEqual(data["periods"]["daily"]["remaining_ms"], 0)
        self.assertEqual(data["periods"]["daily"]["timezone"], self.tz_name)
        daily = data["daily"]
        self.assertEqual(len(daily), 7)
        self.assertLessEqual(len(daily), LEADERBOARD_LIMIT)
        amounts = [Decimal(row["total_spent"]) for row in daily]
        self.assertEqual(amounts, sorted(amounts, reverse=True))
        self.assertEqual(daily[0]["name"], "U6")
        self.assertEqual(daily[0]["total_spent"], "7000.00")

    def test_display_name_is_first_and_last(self):
        user = User.objects.create_user(
            username="tg_lb_named",
            telegram_id=9200,
            telegram_username="nameduser",
            telegram_first_name="Alice",
            telegram_last_name="Johnson",
            timezone=self.tz_name,
        )
        day_local = self.now_utc.astimezone(self.tz).replace(hour=10, minute=0, second=0, microsecond=0)
        self._order(user, "5000", day_local.astimezone(dt_timezone.utc))

        with patch("apps.core.leaderboards.dj_timezone.now", return_value=self.now_utc):
            data = build_leaderboards(viewer=self.viewer)

        self.assertEqual(data["daily"][0]["name"], "Alice Johnson")

    def test_legacy_privacy_flags_do_not_hide_leaderboard(self):
        visible = self._user(9301, "Visible")
        hidden = self._user(9302, "Hidden")
        hidden.privacy_show_leaderboard = False
        hidden.save(update_fields=["privacy_show_leaderboard"])
        day_local = self.now_utc.astimezone(self.tz).replace(hour=10, minute=0, second=0, microsecond=0)
        self._order(visible, "1000", day_local.astimezone(dt_timezone.utc))
        self._order(hidden, "9000", day_local.astimezone(dt_timezone.utc))

        with patch("apps.core.leaderboards.dj_timezone.now", return_value=self.now_utc):
            data = build_leaderboards(viewer=self.viewer)

        names = [row["name"] for row in data["daily"]]
        self.assertIn("Visible", names)
        self.assertIn("Hidden", names)

    def test_legacy_product_privacy_flags_still_count_spend(self):
        user = self._user(9401, "Partial")
        user.privacy_show_purchases_stars = False
        user.save(update_fields=["privacy_show_purchases_stars"])
        day_local = self.now_utc.astimezone(self.tz).replace(hour=10, minute=0, second=0, microsecond=0)
        order = self._order(user, "5000", day_local.astimezone(dt_timezone.utc))
        order.metadata = {"product_type": "stars"}
        order.save(update_fields=["metadata"])

        with patch("apps.core.leaderboards.dj_timezone.now", return_value=self.now_utc):
            data = build_leaderboards(viewer=self.viewer)

        self.assertEqual(len(data["daily"]), 1)
        self.assertEqual(data["daily"][0]["name"], "Partial")

    def test_sql_sum_groups_multiple_orders_per_user(self):
        """GROUP BY user_id must Sum all orders — not one row per spent_at."""
        user = self._user(9501, "Multi")
        other = self._user(9502, "Single")
        day_local = self.now_utc.astimezone(self.tz).replace(hour=10, minute=0, second=0, microsecond=0)
        t0 = day_local.astimezone(dt_timezone.utc)
        self._order(user, "1000", t0)
        self._order(user, "2500", t0 + timedelta(minutes=5))
        self._order(other, "2000", t0 + timedelta(minutes=1))

        with patch("apps.core.leaderboards.dj_timezone.now", return_value=self.now_utc):
            data = build_leaderboards(viewer=self.viewer)

        daily = data["daily"]
        self.assertEqual(len(daily), 2)
        self.assertEqual(daily[0]["name"], "Multi")
        self.assertEqual(daily[0]["total_spent"], "3500.00")
        self.assertEqual(daily[1]["name"], "Single")
        self.assertEqual(daily[1]["total_spent"], "2000.00")


    def test_attach_avatar_urls_not_from_stale_cache_rows(self):
        buyer = self._user(9301, "Buyer")
        rows = [{"user_id": buyer.id, "name": "Buyer", "total_spent": "100.00"}]
        with patch(
            "apps.core.user_profile_photo.user_avatar_leaderboard_url",
            return_value="/api/users/99/avatar?v=new",
        ) as mock_path:
            out = _attach_avatar_urls(rows)
        mock_path.assert_called_once()
        self.assertEqual(out[0]["photo_url"], "/api/users/99/avatar?v=new")
        self.assertNotIn("photo_url", rows[0])


class LeaderboardEventBusTests(SimpleTestCase):
    @patch("apps.core.event_bus.get_redis")
    def test_publish_leaderboard_updated_fanout(self, mock_get_redis):
        import json
        from unittest.mock import MagicMock

        from apps.core.domain_events import LEADERBOARD_UPDATED
        from apps.core.event_bus import leaderboard_events_channel, publish_leaderboard_updated

        client = MagicMock()
        mock_get_redis.return_value = client

        publish_leaderboard_updated(order_id="00000000-0000-0000-0000-000000000001")

        client.publish.assert_called_once()
        channel, body = client.publish.call_args.args
        self.assertEqual(channel, leaderboard_events_channel())
        wire = json.loads(body)
        self.assertEqual(wire["event"], LEADERBOARD_UPDATED)
        self.assertEqual(wire["data"]["order_id"], "00000000-0000-0000-0000-000000000001")
