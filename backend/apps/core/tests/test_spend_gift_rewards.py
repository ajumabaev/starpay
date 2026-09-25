"""Daily spend→gift rewards (async claim ops)."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from apps.core.exceptions import ClientError
from apps.core.models import Asset, BuyOrder, SpendGiftClaim, SpendGiftTier, TelegramGift, User
from apps.core.services import get_or_create_app_config
from apps.core.spend_gift_rewards import (
    admin_cancel_spend_gift_claim,
    admin_mark_spend_gift_claim_complete,
    create_spend_gift_claim,
    execute_spend_gift_claim,
    list_spend_gift_progress,
    serialize_claim,
    user_daily_spend_usd,
)


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)
class SpendGiftRewardsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="tg_spend",
            telegram_id=950001,
            telegram_username="spenduser",
        )
        self.asset = Asset.objects.create(
            symbol="STARS",
            name="Stars",
            chain="telegram",
            is_enabled=True,
            metadata={"product_type": "stars", "provider": "fragment"},
        )
        self.gift = TelegramGift.objects.create(
            gift_id="gift-spend-1",
            star_count=50,
            title_en="Rose",
            title_ru="Роза",
            title_uz="Atirgul",
            is_available=True,
            telegram_present=True,
        )
        self.tier = SpendGiftTier.objects.create(
            telegram_gift=self.gift,
            threshold_usd=Decimal("10.00"),
            sort_order=0,
            is_enabled=True,
        )
        cfg = get_or_create_app_config()
        cfg.spend_gifts_enabled = True
        cfg.save(update_fields=["spend_gifts_enabled", "updated_at"])

    def _complete_order(self, *, usdt: str, completed_at=None):
        order = BuyOrder.objects.create(
            user=self.user,
            asset=self.asset,
            number=BuyOrder.objects.count() + 88001,
            status=BuyOrder.STATUS_COMPLETED,
            amount_crypto=Decimal("50"),
            recipient="spenduser",
            destination_address="spenduser",
            fiat_currency="UZS",
            amount_fiat=Decimal("100000"),
            amount_usdt_cost=Decimal(usdt),
            amount_usdt_charged=Decimal(usdt),
            margin_percent=3,
            idempotency_key=f"spend-{BuyOrder.objects.count()}-{usdt}",
            dry_run=False,
            completed_at=completed_at or timezone.now(),
            paid_at=timezone.now(),
        )
        return order

    def test_daily_spend_sums_today_only(self):
        self._complete_order(usdt="5.00")
        yesterday = timezone.now() - timedelta(days=1)
        self._complete_order(usdt="99.00", completed_at=yesterday)
        spent = user_daily_spend_usd(self.user)
        self.assertEqual(spent, Decimal("5.00"))

    def test_progress_unlocks_when_threshold_met(self):
        self._complete_order(usdt="12.50")
        data = list_spend_gift_progress(self.user)
        self.assertTrue(data["enabled"])
        self.assertEqual(len(data["items"]), 1)
        item = data["items"][0]
        self.assertTrue(item["unlocked"])
        self.assertFalse(item["claimed_today"])
        self.assertEqual(item["threshold_usd"], "10")

    def test_tiers_ordered_lowest_threshold_first(self):
        high = self.tier
        high.threshold_usd = Decimal("20")
        high.sort_order = 0
        high.save(update_fields=["threshold_usd", "sort_order", "updated_at"])
        gift2 = TelegramGift.objects.create(
            gift_id="gift-spend-low",
            star_count=25,
            title_en="Low",
            title_ru="Низ",
            title_uz="Past",
            is_available=True,
            telegram_present=True,
        )
        SpendGiftTier.objects.create(
            telegram_gift=gift2,
            threshold_usd=Decimal("5"),
            sort_order=99,
            is_enabled=True,
        )
        data = list_spend_gift_progress(self.user)
        thresholds = [item["threshold_usd"] for item in data["items"]]
        self.assertEqual(thresholds, ["5", "20"])

    def test_disabled_flag_hides_items(self):
        cfg = get_or_create_app_config()
        cfg.spend_gifts_enabled = False
        cfg.save(update_fields=["spend_gifts_enabled", "updated_at"])
        data = list_spend_gift_progress(self.user)
        self.assertFalse(data["enabled"])
        self.assertEqual(data["items"], [])

    @patch("apps.core.spend_gift_rewards._deliver_claim")
    @patch(
        "apps.core.spend_gift_rewards._resolve_recipient_telegram_id",
        return_value=("friend", 4242),
    )
    def test_create_returns_pending_without_deliver(self, _resolve, deliver):
        self._complete_order(usdt="10.00")
        before_orders = BuyOrder.objects.count()
        claim = create_spend_gift_claim(
            user=self.user,
            tier_id=str(self.tier.id),
            recipient="friend",
        )
        self.assertEqual(claim.status, SpendGiftClaim.STATUS_PENDING)
        deliver.assert_not_called()
        self.assertEqual(BuyOrder.objects.count(), before_orders)
        self.assertGreaterEqual(claim.number, 1)
        payload = serialize_claim(claim)
        self.assertEqual(payload["number"], claim.number)
        self.assertEqual(payload["status"], "pending")
        data = list_spend_gift_progress(self.user)
        self.assertTrue(data["items"][0]["claimed_today"])

    @patch("apps.core.spend_gift_rewards._deliver_claim")
    @patch(
        "apps.core.spend_gift_rewards._resolve_recipient_telegram_id",
        return_value=("friend", 4242),
    )
    def test_execute_completes_and_sets_provider_ref(self, _resolve, deliver):
        self._complete_order(usdt="10.00")
        claim = create_spend_gift_claim(
            user=self.user,
            tier_id=str(self.tier.id),
            recipient="friend",
        )
        result = execute_spend_gift_claim(str(claim.id))
        self.assertTrue(result.get("ok"))
        claim.refresh_from_db()
        self.assertEqual(claim.status, SpendGiftClaim.STATUS_COMPLETED)
        self.assertTrue(claim.provider_ref.startswith("spend_gift:"))
        deliver.assert_called_once()

    @patch("apps.core.spend_gift_rewards._deliver_claim")
    @patch(
        "apps.core.spend_gift_rewards._resolve_recipient_telegram_id",
        return_value=("friend", 4242),
    )
    def test_execute_skips_deliver_when_provider_ref_set(self, _resolve, deliver):
        self._complete_order(usdt="10.00")
        claim = create_spend_gift_claim(
            user=self.user,
            tier_id=str(self.tier.id),
            recipient="friend",
        )
        claim.provider_ref = "spend_gift:already"
        claim.save(update_fields=["provider_ref"])
        result = execute_spend_gift_claim(str(claim.id))
        self.assertTrue(result.get("ok"))
        deliver.assert_not_called()
        claim.refresh_from_db()
        self.assertEqual(claim.status, SpendGiftClaim.STATUS_COMPLETED)

    @patch(
        "apps.core.spend_gift_rewards._deliver_claim",
        side_effect=ClientError("GIFT_RECIPIENT_DISALLOWED", "Recipient blocked gifts", 400),
    )
    @patch(
        "apps.core.spend_gift_rewards._resolve_recipient_telegram_id",
        return_value=("friend", 4242),
    )
    def test_execute_fail_frees_slot_for_reclaim(self, _resolve, _deliver):
        self._complete_order(usdt="10.00")
        claim = create_spend_gift_claim(
            user=self.user,
            tier_id=str(self.tier.id),
            recipient="friend",
        )
        result = execute_spend_gift_claim(str(claim.id))
        self.assertFalse(result.get("ok"))
        claim.refresh_from_db()
        self.assertEqual(claim.status, SpendGiftClaim.STATUS_FAILED)
        data = list_spend_gift_progress(self.user)
        self.assertFalse(data["items"][0]["claimed_today"])

        claim2 = create_spend_gift_claim(
            user=self.user,
            tier_id=str(self.tier.id),
            recipient="friend",
        )
        self.assertEqual(claim2.status, SpendGiftClaim.STATUS_PENDING)
        self.assertNotEqual(claim2.id, claim.id)

    @patch("apps.core.spend_gift_rewards._deliver_claim")
    @patch(
        "apps.core.spend_gift_rewards._resolve_recipient_telegram_id",
        return_value=("friend", 4242),
    )
    def test_double_claim_while_pending_rejected(self, _resolve, _deliver):
        self._complete_order(usdt="10.00")
        create_spend_gift_claim(
            user=self.user,
            tier_id=str(self.tier.id),
            recipient="friend",
        )
        with self.assertRaises(ClientError) as ctx:
            create_spend_gift_claim(
                user=self.user,
                tier_id=str(self.tier.id),
                recipient="friend",
            )
        self.assertEqual(ctx.exception.code, "SPEND_GIFT_CLAIMED")

    @patch(
        "apps.core.spend_gift_rewards._resolve_recipient_telegram_id",
        return_value=("friend", 4242),
    )
    def test_admin_mark_complete_without_telethon(self, _resolve):
        self._complete_order(usdt="10.00")
        claim = create_spend_gift_claim(
            user=self.user,
            tier_id=str(self.tier.id),
            recipient="friend",
        )
        with patch("apps.core.spend_gift_rewards._deliver_claim") as deliver:
            result = admin_mark_spend_gift_claim_complete(claim_id=str(claim.id))
            deliver.assert_not_called()
        self.assertTrue(result.get("ok"))
        claim.refresh_from_db()
        self.assertEqual(claim.status, SpendGiftClaim.STATUS_COMPLETED)
        self.assertTrue(claim.provider_ref.startswith("admin:mark_complete:"))

    @patch(
        "apps.core.spend_gift_rewards._resolve_recipient_telegram_id",
        return_value=("friend", 4242),
    )
    def test_admin_cancel_frees_slot(self, _resolve):
        self._complete_order(usdt="10.00")
        claim = create_spend_gift_claim(
            user=self.user,
            tier_id=str(self.tier.id),
            recipient="friend",
        )
        result = admin_cancel_spend_gift_claim(claim_id=str(claim.id))
        self.assertTrue(result.get("ok"))
        claim.refresh_from_db()
        self.assertEqual(claim.status, SpendGiftClaim.STATUS_CANCELLED)
        data = list_spend_gift_progress(self.user)
        self.assertFalse(data["items"][0]["claimed_today"])

        claim2 = create_spend_gift_claim(
            user=self.user,
            tier_id=str(self.tier.id),
            recipient="friend",
        )
        self.assertEqual(claim2.status, SpendGiftClaim.STATUS_PENDING)

    def test_claim_locked_without_spend(self):
        with self.assertRaises(ClientError) as ctx:
            create_spend_gift_claim(
                user=self.user,
                tier_id=str(self.tier.id),
                recipient="friend",
            )
        self.assertEqual(ctx.exception.code, "SPEND_GIFT_LOCKED")

    def test_yesterday_spend_does_not_unlock_today(self):
        yesterday = timezone.now() - timedelta(days=1)
        self._complete_order(usdt="50.00", completed_at=yesterday)
        data = list_spend_gift_progress(self.user)
        self.assertFalse(data["items"][0]["unlocked"])

    def test_disabled_tier_hidden_from_api(self):
        self.tier.is_enabled = False
        self.tier.save(update_fields=["is_enabled", "updated_at"])
        data = list_spend_gift_progress(self.user)
        self.assertEqual(data["items"], [])

    def test_unavailable_gift_hides_tier_even_when_active(self):
        self.gift.is_available = False
        self.gift.save(update_fields=["is_available", "updated_at"])
        self.assertTrue(self.tier.is_enabled)
        data = list_spend_gift_progress(self.user)
        self.assertEqual(data["items"], [])
        with self.assertRaises(ClientError) as ctx:
            create_spend_gift_claim(
                user=self.user,
                tier_id=str(self.tier.id),
                recipient="friend",
            )
        self.assertEqual(ctx.exception.code, "SPEND_GIFT_NOT_FOUND")

    def test_daily_window_follows_user_timezone(self):
        """Spend after UTC midnight still counts on the user's local calendar day."""
        from datetime import datetime, timezone as dt_timezone
        from zoneinfo import ZoneInfo

        from apps.core.spend_gift_rewards import user_local_today

        self.user.timezone = "Asia/Tashkent"
        self.user.save(update_fields=["timezone"])
        # 2026-08-04 22:30 UTC == 2026-08-05 03:30 Asia/Tashkent
        now = datetime(2026, 8, 4, 22, 30, tzinfo=dt_timezone.utc)
        # Completed earlier same Tashkent day (00:30 local = Aug 4 19:30 UTC)
        same_local_day = datetime(2026, 8, 4, 19, 30, tzinfo=dt_timezone.utc)
        prev_local_day = datetime(2026, 8, 4, 18, 0, tzinfo=dt_timezone.utc)  # Aug 4 23:00 Tashkent
        self._complete_order(usdt="3.00", completed_at=same_local_day)
        self._complete_order(usdt="9.00", completed_at=prev_local_day)

        with patch("apps.core.spend_gift_rewards.timezone.now", return_value=now):
            today = user_local_today(self.user)
            self.assertEqual(today.isoformat(), "2026-08-05")
            spent = user_daily_spend_usd(self.user)
            self.assertEqual(spent, Decimal("3.00"))
            data = list_spend_gift_progress(self.user)
            resets = datetime.fromisoformat(data["resets_at"])
            # End of Aug 5 Tashkent = Aug 5 19:00 UTC
            expected_end = datetime(2026, 8, 5, 0, 0, tzinfo=ZoneInfo("Asia/Tashkent")) + timedelta(
                days=1
            )
            self.assertEqual(resets.astimezone(dt_timezone.utc), expected_end.astimezone(dt_timezone.utc))
