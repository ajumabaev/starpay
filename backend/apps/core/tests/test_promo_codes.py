"""Promo code redemption and admin end."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from apps.core.exceptions import ClientError
from apps.core.models import PromoCode, PromoCodeRedemption, RewardBalance, RewardLedgerEntry, User
from apps.core.promo_codes import (
    PROMO_CODE_LENGTH,
    admin_end_promo_code,
    generate_unique_promo_code,
    redeem_promo_code,
)
from apps.core.rewards import REWARD_ASSET


@override_settings(DEBUG=True)
class PromoCodeRedeemTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="promo_user", telegram_id=901)
        self.other = User.objects.create_user(username="promo_other", telegram_id=902)
        self.admin = User.objects.create_superuser(username="promo_admin", password="x")
        self.promo = PromoCode.objects.create(code="STAR5", stars_amount=100)

    def test_redeem_credits_reward_balance(self):
        result = redeem_promo_code(user=self.user, code="star5")
        self.assertEqual(result["outcome"], "credited")
        self.assertEqual(result["stars_credited"], "100")
        bal = RewardBalance.objects.get(user=self.user, asset_symbol=REWARD_ASSET)
        self.assertEqual(bal.available, Decimal("100"))
        self.promo.refresh_from_db()
        self.assertEqual(self.promo.redemption_count, 1)
        self.assertTrue(
            RewardLedgerEntry.objects.filter(
                user=self.user,
                reason=RewardLedgerEntry.REASON_PROMO_CODE,
            ).exists()
        )

    def test_double_redeem_same_user_rejected(self):
        first = redeem_promo_code(user=self.user, code="STAR5")
        self.assertEqual(first["outcome"], "credited")
        with self.assertRaises(ClientError) as ctx:
            redeem_promo_code(user=self.user, code="STAR5")
        self.assertEqual(ctx.exception.code, "PROMO_CODE_ALREADY_USED")
        bal = RewardBalance.objects.get(user=self.user, asset_symbol=REWARD_ASSET)
        self.assertEqual(bal.available, Decimal("100"))
        self.assertEqual(PromoCodeRedemption.objects.filter(user=self.user).count(), 1)

    @patch("apps.core.promo_codes.allow_request", return_value=False)
    def test_rate_limit_returns_throttled_not_error(self, _allow):
        result = redeem_promo_code(user=self.user, code="STAR5")
        self.assertEqual(result["outcome"], "throttled")
        self.assertEqual(PromoCodeRedemption.objects.filter(user=self.user).count(), 0)

    def test_exhausted_global_limit(self):
        limited = PromoCode.objects.create(code="ONCE1", stars_amount=10, max_redemptions=1)
        redeem_promo_code(user=self.user, code="ONCE1")
        with self.assertRaises(ClientError) as ctx:
            redeem_promo_code(user=self.other, code="ONCE1")
        self.assertEqual(ctx.exception.code, "PROMO_CODE_EXHAUSTED")
        limited.refresh_from_db()
        self.assertEqual(limited.redemption_count, 1)

    def test_expired_code(self):
        expired = PromoCode.objects.create(
            code="OLD01",
            stars_amount=5,
            expires_at=timezone.now() - timedelta(minutes=1),
        )
        with self.assertRaises(ClientError) as ctx:
            redeem_promo_code(user=self.user, code="OLD01")
        self.assertEqual(ctx.exception.code, "PROMO_CODE_EXPIRED")
        expired.refresh_from_db()
        self.assertEqual(expired.redemption_count, 0)

    def test_ended_by_admin(self):
        admin_end_promo_code(promo_id=str(self.promo.id), admin_user=self.admin)
        with self.assertRaises(ClientError) as ctx:
            redeem_promo_code(user=self.user, code="STAR5")
        self.assertEqual(ctx.exception.code, "PROMO_CODE_ENDED")

    def test_not_found(self):
        with self.assertRaises(ClientError) as ctx:
            redeem_promo_code(user=self.user, code="NOPE0")
        self.assertEqual(ctx.exception.code, "PROMO_CODE_NOT_FOUND")

    def test_invalid_format(self):
        with self.assertRaises(ClientError) as ctx:
            redeem_promo_code(user=self.user, code="AB")
        self.assertEqual(ctx.exception.code, "PROMO_CODE_INVALID")


class PromoCodeGenerateTests(TestCase):
    def test_generate_unique_promo_code(self):
        PromoCode.objects.create(code="TAKEN", stars_amount=1)
        code = generate_unique_promo_code()
        self.assertEqual(len(code), PROMO_CODE_LENGTH)
        self.assertNotEqual(code, "TAKEN")
        self.assertFalse(PromoCode.objects.filter(code=code).exists())