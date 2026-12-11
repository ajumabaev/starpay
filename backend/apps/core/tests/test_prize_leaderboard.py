"""Prize leaderboard (Asia/Tashkent) — mode switch, annotate, stars payout idempotency."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.test import TestCase

from apps.core.leaderboards import build_leaderboards
from apps.core.models import (
    AppConfigSingleton,
    Asset,
    BuyOrder,
    PrizeAward,
    PrizeContestWeek,
    PrizeSlotConfig,
    RewardBalance,
    RewardLedgerEntry,
    TelegramGift,
    User,
    UserGift,
)
from apps.core.prize_leaderboard import (
    build_prize_payload,
    ensure_current_open_week,
    fulfill_award,
    payout_closed_weeks,
    tashkent_week_bounds,
)


class PrizeLeaderboardTests(TestCase):
    def setUp(self):
        self.cfg = AppConfigSingleton.objects.create(singleton_key="default")
        self.viewer = User.objects.create_user(username="prize_viewer", telegram_id=9001)
        self.viewer.timezone = "Asia/Tashkent"
        self.viewer.save(update_fields=["timezone"])
        self.asset, _ = Asset.objects.update_or_create(
            symbol="STARS",
            defaults={"name": "Telegram Stars", "is_enabled": True},
        )
        self.buyer = User.objects.create_user(username="prize_buyer", telegram_id=9002)
        self.now = datetime(2026, 3, 4, 12, 0, 0, tzinfo=dt_timezone.utc)

    def _complete_order(self, *, user: User, amount: str, when: datetime):
        return BuyOrder.objects.create(
            user=user,
            asset=self.asset,
            number=BuyOrder.objects.count() + 5000,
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
            idempotency_key=f"prize-lb-{user.id}-{amount}-{when.timestamp()}",
        )

    def test_buyer_prize_independent_of_referral_flag(self):
        self.cfg.prize_leaderboard_enabled = True
        self.cfg.referral_prize_leaderboard_enabled = True
        self.cfg.save(
            update_fields=["prize_leaderboard_enabled", "referral_prize_leaderboard_enabled"]
        )
        PrizeSlotConfig.objects.create(
            board=PrizeSlotConfig.BOARD_BUYERS,
            place=1,
            kind=PrizeSlotConfig.KIND_STARS,
            stars_amount=10,
            is_active=True,
        )
        PrizeSlotConfig.objects.create(
            board=PrizeSlotConfig.BOARD_REFERRALS,
            place=1,
            kind=PrizeSlotConfig.KIND_STARS,
            stars_amount=20,
            is_active=True,
        )
        self._complete_order(user=self.buyer, amount="100000", when=self.now)
        with patch("apps.core.prize_leaderboard.dj_timezone.now", return_value=self.now):
            buyer_payload = build_prize_payload()
            ref_payload = build_prize_payload(board=PrizeSlotConfig.BOARD_REFERRALS)
        self.assertIsNotNone(buyer_payload)
        self.assertIsNotNone(ref_payload)
        self.assertEqual(len(buyer_payload["entries"]), 1)
        self.assertEqual(buyer_payload["entries"][0]["prize_label"], "+10")
        self.assertEqual(ref_payload["entries"], [])

    def test_disabled_stays_periodic(self):
        self.cfg.prize_leaderboard_enabled = False
        self.cfg.save(update_fields=["prize_leaderboard_enabled"])
        with patch("apps.core.leaderboards.dj_timezone.now", return_value=self.now):
            with patch("apps.core.prize_leaderboard.dj_timezone.now", return_value=self.now):
                data = build_leaderboards(viewer=self.viewer)
        self.assertEqual(data["mode"], "periodic")
        self.assertIsNone(data["prize"])

    def test_enabled_uses_tashkent_week(self):
        self.cfg.prize_leaderboard_enabled = True
        self.cfg.save(update_fields=["prize_leaderboard_enabled"])
        PrizeSlotConfig.objects.create(
            place=1,
            kind=PrizeSlotConfig.KIND_STARS,
            stars_amount=500,
            label_override="+500",
        )
        _week_key, start, end = tashkent_week_bounds(now=self.now)
        self._complete_order(user=self.buyer, amount="10000.00", when=start + (end - start) / 2)
        with patch("apps.core.prize_leaderboard.dj_timezone.now", return_value=self.now):
            payload = build_prize_payload(now=self.now)
        self.assertIsNotNone(payload)
        assert payload is not None
        self.assertEqual(payload["starts_at"], start.isoformat())
        self.assertEqual(payload["ends_at"], end.isoformat())
        self.assertEqual(payload["timezone"], "Asia/Tashkent")
        self.assertEqual(payload["week_key"], _week_key)
        self.assertGreaterEqual(payload["remaining_ms"], 0)
        # remaining_ms must match Tashkent week end, not viewer-local calendar.
        expected_ms = max(0, int((end - self.now).total_seconds() * 1000))
        self.assertEqual(payload["remaining_ms"], expected_ms)
        self.assertEqual(len(payload["entries"]), 1)
        self.assertEqual(payload["entries"][0]["prize_label"], "+500")
        self.assertIsNone(payload["entries"][0]["prize_image_url"])
        week_row = PrizeContestWeek.objects.get(
            board=PrizeContestWeek.BOARD_BUYERS,
            week_key=_week_key,
        )
        self.assertEqual(week_row.status, PrizeContestWeek.STATUS_OPEN)
        self.assertEqual(week_row.starts_at, start)
        self.assertEqual(week_row.ends_at, end)

        with patch("apps.core.leaderboards.dj_timezone.now", return_value=self.now):
            with patch("apps.core.prize_leaderboard.dj_timezone.now", return_value=self.now):
                data = build_leaderboards(viewer=self.viewer)
        self.assertEqual(data["mode"], "prize")
        self.assertIsNotNone(data["prize"])
        self.assertEqual(data["server_now"], self.now.isoformat())
        self.assertIn("daily", data)
        self.assertIn("periods", data)

    def test_ensure_current_open_week_and_payout_does_not_resurrect_prev(self):
        self.cfg.prize_leaderboard_enabled = True
        self.cfg.save(update_fields=["prize_leaderboard_enabled"])
        self.assertEqual(PrizeContestWeek.objects.count(), 0)
        with patch("apps.core.prize_leaderboard.dj_timezone.now", return_value=self.now):
            week = ensure_current_open_week(now=self.now)
        self.assertIsNotNone(week)
        assert week is not None
        week_key, start, end = tashkent_week_bounds(now=self.now)
        self.assertEqual(week.week_key, week_key)
        self.assertEqual(week.status, PrizeContestWeek.STATUS_OPEN)
        self.assertEqual(week.starts_at, start)
        self.assertEqual(week.ends_at, end)

        with patch("apps.core.prize_leaderboard.dj_timezone.now", return_value=self.now):
            payout_closed_weeks(now=self.now)
        # Current week stays OPEN; a missing previous week is not recreated.
        current = PrizeContestWeek.objects.get(board=PrizeContestWeek.BOARD_BUYERS, week_key=week_key)
        self.assertEqual(current.status, PrizeContestWeek.STATUS_OPEN)
        prev_start = start - timedelta(days=7)
        prev_iso = prev_start.astimezone(ZoneInfo("Asia/Tashkent")).isocalendar()
        prev_key = f"{prev_iso.year}-W{prev_iso.week:02d}"
        self.assertFalse(PrizeContestWeek.objects.filter(week_key=prev_key).exists())
        self.assertEqual(PrizeContestWeek.objects.count(), 1)

    def test_stars_payout_idempotent(self):
        ends = self.now - timedelta(hours=1)
        starts = ends - timedelta(days=7)
        week = PrizeContestWeek.objects.create(
            week_key="2026-WTEST",
            starts_at=starts,
            ends_at=ends,
            status=PrizeContestWeek.STATUS_CLOSED,
        )
        award = PrizeAward.objects.create(
            contest_week=week,
            user=self.buyer,
            place=1,
            total_spent=Decimal("1000.00"),
            kind=PrizeAward.KIND_STARS,
            stars_amount=250,
            status=PrizeAward.STATUS_PENDING,
            idempotency_key=f"prize:{week.week_key}:{self.buyer.id}:1",
        )
        first = fulfill_award(award.id)
        second = fulfill_award(award.id)
        self.assertEqual(first.status, PrizeAward.STATUS_CREDITED)
        self.assertEqual(second.status, PrizeAward.STATUS_CREDITED)
        self.assertEqual(
            RewardLedgerEntry.objects.filter(
                idempotency_key=award.idempotency_key,
                reason=RewardLedgerEntry.REASON_PRIZE_LEADERBOARD,
            ).count(),
            1,
        )
        bal = RewardBalance.objects.get(user=self.buyer, asset_symbol="STARS")
        self.assertEqual(bal.available, Decimal("250"))

    def test_premium_chip_creates_inventory_grant(self):
        self.cfg.prize_leaderboard_enabled = True
        self.cfg.save(update_fields=["prize_leaderboard_enabled"])
        PrizeSlotConfig.objects.create(
            place=1,
            kind=PrizeSlotConfig.KIND_PREMIUM,
            premium_months=3,
        )
        _week_key, start, end = tashkent_week_bounds(now=self.now)
        self._complete_order(user=self.buyer, amount="10000.00", when=start + (end - start) / 2)
        with patch("apps.core.prize_leaderboard.dj_timezone.now", return_value=self.now):
            payload = build_prize_payload(now=self.now)
        self.assertIsNotNone(payload)
        assert payload is not None
        self.assertEqual(payload["entries"][0]["prize_kind"], "premium")
        self.assertEqual(payload["entries"][0]["prize_label"], "3m")
        self.assertIsNone(payload["entries"][0]["prize_image_url"])

        ends = self.now - timedelta(hours=1)
        starts = ends - timedelta(days=7)
        week = PrizeContestWeek.objects.create(
            week_key="2026-WPREM",
            starts_at=starts,
            ends_at=ends,
            status=PrizeContestWeek.STATUS_CLOSED,
        )
        award = PrizeAward.objects.create(
            contest_week=week,
            user=self.buyer,
            place=1,
            total_spent=Decimal("1000.00"),
            kind=PrizeAward.KIND_PREMIUM,
            premium_months=3,
            status=PrizeAward.STATUS_PENDING,
            idempotency_key=f"prize:{week.week_key}:{self.buyer.id}:1",
        )
        from apps.core.models import UserPremiumGrant, UserPremiumEvent

        result = fulfill_award(award.id)
        self.assertEqual(result.status, PrizeAward.STATUS_INVENTORY)
        self.assertEqual(UserGift.objects.filter(user=self.buyer).count(), 0)
        self.assertEqual(UserPremiumGrant.objects.filter(user=self.buyer, premium_months=3).count(), 1)
        self.assertTrue(
            UserPremiumEvent.objects.filter(
                user=self.buyer,
                kind=UserPremiumEvent.KIND_CREDITED,
            ).exists()
        )
        self.assertEqual(
            RewardLedgerEntry.objects.filter(
                idempotency_key=award.idempotency_key,
            ).count(),
            0,
        )


class PrizeGiftInventoryTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="gift_owner", telegram_id=9100)
        self.gift = TelegramGift.objects.create(
            gift_id="gift-test-1",
            star_count=50,
            title_en="Test Gift",
            title_ru="Тест",
            title_uz="Test",
            is_available=True,
        )

    def test_user_gift_separate_from_nft_path(self):
        row = UserGift.objects.create(
            user=self.user,
            telegram_gift=self.gift,
            source=UserGift.SOURCE_PRIZE,
        )
        self.assertEqual(row.status, UserGift.STATUS_IN_INVENTORY)
        self.assertEqual(self.user.owned_gifts.count(), 1)
