"""Referral weekly prize leaderboard — points from qualifying invitee orders."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from unittest.mock import patch
from django.test import TestCase

from apps.core.leaderboards import build_leaderboards, build_referral_leaderboards
from apps.core.models import (
    AppConfigSingleton,
    Asset,
    BuyOrder,
    PrizeAward,
    PrizeContestWeek,
    PrizeSlotConfig,
    User,
)
from apps.core.prize_leaderboard import build_prize_payload, payout_closed_weeks, tashkent_week_bounds


class ReferralPrizeLeaderboardTests(TestCase):
    def setUp(self):
        self.cfg = AppConfigSingleton.objects.create(singleton_key="default")
        self.asset, _ = Asset.objects.update_or_create(
            symbol="STARS",
            defaults={"name": "Telegram Stars", "is_enabled": True},
        )
        self.now = datetime(2026, 3, 4, 12, 0, 0, tzinfo=dt_timezone.utc)
        self.referrer = User.objects.create_user(username="ref_host", telegram_id=9101)
        self.invitee_a = User.objects.create_user(
            username="inv_a",
            telegram_id=9102,
            referred_by=self.referrer,
        )
        self.invitee_b = User.objects.create_user(
            username="inv_b",
            telegram_id=9103,
            referred_by=self.referrer,
        )

    def _order(self, user: User, amount: str, when: datetime) -> BuyOrder:
        return BuyOrder.objects.create(
            user=user,
            asset=self.asset,
            number=BuyOrder.objects.count() + 7000,
            status=BuyOrder.STATUS_COMPLETED,
            amount_crypto=Decimal("50"),
            recipient=user.telegram_username or "user",
            destination_address=user.telegram_username or "user",
            fiat_currency="UZS",
            amount_fiat=Decimal(amount),
            amount_usdt_cost=Decimal("1"),
            amount_usdt_charged=Decimal("1.03"),
            margin_percent=3,
            completed_at=when,
            idempotency_key=f"ref-lb-{user.id}-{amount}-{when.timestamp()}",
        )

    def test_disabled_payload_none(self):
        self.cfg.referral_prize_leaderboard_enabled = False
        self.cfg.save(update_fields=["referral_prize_leaderboard_enabled"])
        with patch("apps.core.prize_leaderboard.dj_timezone.now", return_value=self.now):
            payload = build_prize_payload(board=PrizeSlotConfig.BOARD_REFERRALS)
        self.assertIsNone(payload)

    def test_points_one_per_invitee(self):
        self.cfg.referral_prize_leaderboard_enabled = True
        self.cfg.save(update_fields=["referral_prize_leaderboard_enabled"])
        week_key, starts_at, _ends = tashkent_week_bounds(now=self.now)
        mid = starts_at + (self.now - starts_at) / 2
        self._order(self.invitee_a, "15000.00", mid)
        self._order(self.invitee_a, "20000.00", mid)
        self._order(self.invitee_b, "12000.00", mid)

        with patch("apps.core.prize_leaderboard.dj_timezone.now", return_value=self.now):
            payload = build_prize_payload(board=PrizeSlotConfig.BOARD_REFERRALS)

        self.assertIsNotNone(payload)
        self.assertEqual(payload["week_key"], week_key)
        self.assertEqual(len(payload["entries"]), 1)
        row = payload["entries"][0]
        self.assertEqual(int(row["user_id"]), int(self.referrer.id))
        self.assertEqual(int(row["points"]), 2)
        self.assertEqual(row["total_spent"], "2")

    def test_payout_creates_referral_awards(self):
        self.cfg.referral_prize_leaderboard_enabled = True
        self.cfg.save(update_fields=["referral_prize_leaderboard_enabled"])
        PrizeSlotConfig.objects.create(
            board=PrizeSlotConfig.BOARD_REFERRALS,
            place=1,
            kind=PrizeSlotConfig.KIND_STARS,
            stars_amount=50,
            is_active=True,
        )
        week_key, starts_at, ends_at = tashkent_week_bounds(now=self.now)
        mid = starts_at + (ends_at - starts_at) / 2
        self._order(self.invitee_a, "15000.00", mid)

        week = PrizeContestWeek.objects.create(
            board=PrizeContestWeek.BOARD_REFERRALS,
            week_key=week_key,
            starts_at=starts_at,
            ends_at=ends_at,
            status=PrizeContestWeek.STATUS_OPEN,
        )
        after_end = ends_at + timedelta(hours=1)

        with patch("apps.core.prize_leaderboard.dj_timezone.now", return_value=after_end):
            result = payout_closed_weeks(now=after_end)

        self.assertGreaterEqual(result["created"], 1)
        award = PrizeAward.objects.filter(contest_week=week, user=self.referrer).first()
        self.assertIsNotNone(award)
        self.assertTrue(award.idempotency_key.startswith("referral:prize:"))

    def test_build_referral_leaderboards_prize_mode(self):
        self.cfg.referral_prize_leaderboard_enabled = True
        self.cfg.save(update_fields=["referral_prize_leaderboard_enabled"])
        with patch("apps.core.prize_leaderboard.dj_timezone.now", return_value=self.now):
            data = build_referral_leaderboards(viewer=self.referrer)
        self.assertEqual(data["mode"], "prize")
        self.assertIsNotNone(data["prize"])
        self.assertEqual(data["daily"], [])

    def test_buyer_prize_unaffected_when_referral_off(self):
        """Buyer prize mode must not depend on referral_prize_leaderboard_enabled."""
        self.cfg.prize_leaderboard_enabled = True
        self.cfg.referral_prize_leaderboard_enabled = False
        self.cfg.save(
            update_fields=["prize_leaderboard_enabled", "referral_prize_leaderboard_enabled"]
        )
        PrizeSlotConfig.objects.create(
            board=PrizeSlotConfig.BOARD_BUYERS,
            place=1,
            kind=PrizeSlotConfig.KIND_STARS,
            stars_amount=100,
            is_active=True,
        )
        _, starts_at, _ = tashkent_week_bounds(now=self.now)
        mid = starts_at + (self.now - starts_at) / 2
        buyer = User.objects.create_user(username="solo_buyer", telegram_id=9109)
        self._order(buyer, "50000.00", mid)

        with patch("apps.core.leaderboards.dj_timezone.now", return_value=self.now):
            with patch("apps.core.prize_leaderboard.dj_timezone.now", return_value=self.now):
                buyers = build_leaderboards(viewer=buyer)
                referral_payload = build_prize_payload(board=PrizeSlotConfig.BOARD_REFERRALS)

        self.assertEqual(buyers["mode"], "prize")
        self.assertIsNotNone(buyers["prize"])
        self.assertIsNone(referral_payload)

    def test_threshold_and_currency(self):
        self.cfg.referral_prize_leaderboard_enabled = True
        self.cfg.save(update_fields=["referral_prize_leaderboard_enabled"])
        _, starts_at, _ = tashkent_week_bounds(now=self.now)
        mid = starts_at + (self.now - starts_at) / 2
        self._order(self.invitee_a, "9999.00", mid)
        with patch("apps.core.prize_leaderboard.dj_timezone.now", return_value=self.now):
            empty = build_prize_payload(board=PrizeSlotConfig.BOARD_REFERRALS)
        self.assertEqual(empty["entries"], [])

        BuyOrder.objects.create(
            user=self.invitee_a,
            asset=self.asset,
            number=BuyOrder.objects.count() + 8000,
            status=BuyOrder.STATUS_COMPLETED,
            amount_crypto=Decimal("50"),
            recipient="u",
            destination_address="u",
            fiat_currency="USD",
            amount_fiat=Decimal("500.00"),
            amount_usdt_cost=Decimal("1"),
            amount_usdt_charged=Decimal("1.03"),
            margin_percent=3,
            completed_at=mid,
            idempotency_key="ref-lb-usd-only",
        )
        self._order(self.invitee_b, "10000.00", mid)
        with patch("apps.core.prize_leaderboard.dj_timezone.now", return_value=self.now):
            payload = build_prize_payload(board=PrizeSlotConfig.BOARD_REFERRALS)
        self.assertEqual(len(payload["entries"]), 1)
        self.assertEqual(int(payload["entries"][0]["points"]), 1)

    def test_referrer_own_purchase_not_counted(self):
        self.cfg.referral_prize_leaderboard_enabled = True
        self.cfg.save(update_fields=["referral_prize_leaderboard_enabled"])
        _, starts_at, _ = tashkent_week_bounds(now=self.now)
        mid = starts_at + (self.now - starts_at) / 2
        self._order(self.referrer, "50000.00", mid)
        with patch("apps.core.prize_leaderboard.dj_timezone.now", return_value=self.now):
            payload = build_prize_payload(board=PrizeSlotConfig.BOARD_REFERRALS)
        self.assertEqual(payload["entries"], [])