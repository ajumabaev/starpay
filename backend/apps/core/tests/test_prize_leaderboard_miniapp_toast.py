"""Mini App deferred toast for weekly prize wins."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone as dj_timezone

from apps.core.models import (
    AppConfigSingleton,
    Asset,
    NftAsset,
    PrizeAward,
    PrizeContestWeek,
    PrizeSlotConfig,
    TelegramGift,
    User,
)
from apps.core.prize_leaderboard_miniapp_toast import (
    _payload_for_award,
    ack_prize_win_toast,
    get_pending_prize_win_toast,
    stash_prize_win_toast_before_session_touch,
)


class PrizeLeaderboardMiniappToastTests(TestCase):
    def setUp(self):
        self.cfg = AppConfigSingleton.objects.create(
            singleton_key="default",
            prize_leaderboard_enabled=True,
        )
        self.user = User.objects.create_user(username="toast_user", telegram_id=88001, locale="ru")
        self.asset, _ = Asset.objects.update_or_create(
            symbol="STARS",
            defaults={"name": "Telegram Stars", "is_enabled": True},
        )
        PrizeSlotConfig.objects.create(
            place=1,
            kind=PrizeSlotConfig.KIND_STARS,
            stars_amount=500,
            is_active=True,
        )
        self.now = datetime(2026, 3, 10, 14, 0, 0, tzinfo=dt_timezone.utc)
        self.week = PrizeContestWeek.objects.create(
            week_key="2026-W10",
            starts_at=self.now - timedelta(days=8),
            ends_at=self.now - timedelta(days=1),
            status=PrizeContestWeek.STATUS_CLOSED,
        )
        self.award = PrizeAward.objects.create(
            contest_week=self.week,
            user=self.user,
            place=1,
            total_spent=Decimal("1000"),
            kind=PrizeSlotConfig.KIND_STARS,
            stars_amount=500,
            status=PrizeAward.STATUS_CREDITED,
            idempotency_key="toast-award-1",
        )

    def test_payload_structured_without_display_copy(self):
        payload = _payload_for_award(self.award)
        self.assertEqual(payload["week_key"], "2026-W10")
        self.assertEqual(payload["prize_kind"], PrizeSlotConfig.KIND_STARS)
        self.assertEqual(payload["stars_amount"], 500)
        self.assertNotIn("prize", payload)

    def test_pending_when_absent_since_week_end(self):
        fixed = dj_timezone.make_aware(self.now, dt_timezone.utc)
        self.user.last_miniapp_at = self.week.ends_at - timedelta(hours=2)
        self.user.save(update_fields=["last_miniapp_at"])
        with patch("apps.core.prize_leaderboard_miniapp_toast.dj_timezone.now", return_value=fixed):
            payload = get_pending_prize_win_toast(self.user)
        self.assertIsNotNone(payload)
        self.assertEqual(payload["stars_amount"], 500)

    def test_skip_when_already_in_app_after_week_end(self):
        fixed = dj_timezone.make_aware(self.now, dt_timezone.utc)
        self.user.last_miniapp_at = self.week.ends_at + timedelta(minutes=30)
        self.user.save(update_fields=["last_miniapp_at"])
        with patch("apps.core.prize_leaderboard_miniapp_toast.dj_timezone.now", return_value=fixed):
            payload = get_pending_prize_win_toast(self.user)
        self.assertIsNone(payload)

    def test_stash_before_login_touch_preserves_eligibility(self):
        from django.core.cache import cache

        fixed = dj_timezone.make_aware(self.now, dt_timezone.utc)
        self.user.last_miniapp_at = self.week.ends_at - timedelta(days=2)
        self.user.save(update_fields=["last_miniapp_at"])
        with patch("apps.core.prize_leaderboard_miniapp_toast.dj_timezone.now", return_value=fixed):
            stash_prize_win_toast_before_session_touch(self.user)
            cached = cache.get(f"starpay:prize_win_toast:{self.user.id}")
        self.assertEqual(cached["prize_kind"], PrizeSlotConfig.KIND_STARS)
        self.user.last_miniapp_at = fixed
        self.user.save(update_fields=["last_miniapp_at"])
        with patch("apps.core.prize_leaderboard_miniapp_toast.dj_timezone.now", return_value=fixed):
            payload = get_pending_prize_win_toast(self.user)
        self.assertEqual(payload["stars_amount"], 500)

    def test_ack_clears_pending(self):
        fixed = dj_timezone.make_aware(self.now, dt_timezone.utc)
        self.user.last_miniapp_at = None
        self.user.save(update_fields=["last_miniapp_at"])
        with patch("apps.core.prize_leaderboard_miniapp_toast.dj_timezone.now", return_value=fixed):
            self.assertIsNotNone(get_pending_prize_win_toast(self.user))
            ack_prize_win_toast(user=self.user, week_key="2026-W10")
            self.assertIsNone(get_pending_prize_win_toast(self.user))
        self.award.refresh_from_db()
        self.assertIsNotNone(self.award.miniapp_win_toast_ack_at)

    def test_premium_and_gift_payload_kind_only(self):
        gift = TelegramGift.objects.create(
            gift_id="toast-gift-1",
            title_en="Delicious Cake",
            is_available=True,
        )
        week = PrizeContestWeek.objects.create(
            week_key="2026-W09",
            starts_at=self.now - timedelta(days=15),
            ends_at=self.now - timedelta(days=8),
            status=PrizeContestWeek.STATUS_CLOSED,
        )
        gift_award = PrizeAward.objects.create(
            contest_week=week,
            user=self.user,
            place=2,
            total_spent=Decimal("500"),
            kind=PrizeSlotConfig.KIND_GIFT,
            telegram_gift=gift,
            status=PrizeAward.STATUS_INVENTORY,
            idempotency_key="toast-gift-award",
        )
        premium_award = PrizeAward.objects.create(
            contest_week=week,
            user=self.user,
            place=3,
            total_spent=Decimal("400"),
            kind=PrizeSlotConfig.KIND_PREMIUM,
            premium_months=3,
            status=PrizeAward.STATUS_SKIPPED,
            idempotency_key="toast-premium-award",
        )
        gift_payload = _payload_for_award(gift_award)
        self.assertEqual(gift_payload["prize_kind"], PrizeSlotConfig.KIND_GIFT)
        self.assertNotIn("stars_amount", gift_payload)

        premium_payload = _payload_for_award(premium_award)
        self.assertEqual(premium_payload["prize_kind"], PrizeSlotConfig.KIND_PREMIUM)

        nft = NftAsset.objects.create(slug="cool-duck", title="Cool Duck")
        nft_award = PrizeAward(
            kind=PrizeSlotConfig.KIND_NFT,
            nft_asset=nft,
            contest_week=week,
            place=4,
        )
        self.assertEqual(
            _payload_for_award(nft_award)["prize_kind"],
            PrizeSlotConfig.KIND_NFT,
        )