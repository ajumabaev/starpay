"""Inventory premium redeem (start + async Fragment fulfillment)."""

from __future__ import annotations

from unittest.mock import patch

from django.test import TestCase, override_settings

from apps.core.exceptions import ClientError
from apps.core.inventory_tracking import record_premium_grant
from apps.core.models import User, UserPremiumEvent, UserPremiumGrant
from apps.core.premium_redeem import execute_premium_redeem, start_premium_redeem


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)
class PremiumRedeemTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="tg_prem",
            telegram_id=960_001,
            telegram_username="premuser",
        )
        self.grant = record_premium_grant(user=self.user, months=3, source=UserPremiumGrant.SOURCE_ADMIN)

    def test_start_marks_redeeming_and_records_event(self):
        started = start_premium_redeem(
            user=self.user,
            premium_months=3,
            recipient="recipient",
            quantity=1,
        )
        self.assertEqual(len(started), 1)
        row = UserPremiumGrant.objects.get(id=self.grant.id)
        self.assertEqual(row.status, UserPremiumGrant.STATUS_REDEEMING)
        self.assertEqual((row.metadata or {}).get("redeem", {}).get("recipient"), "recipient")
        self.assertTrue(
            UserPremiumEvent.objects.filter(
                grant_row_id=row.id,
                kind=UserPremiumEvent.KIND_REDEEM_STARTED,
            ).exists()
        )

    def test_execute_success_marks_redeemed(self):
        start_premium_redeem(
            user=self.user,
            premium_months=3,
            recipient="luckyone",
            quantity=1,
        )
        with patch(
            "apps.core.fragment_client.purchase_premium",
            return_value={"transaction_id": "tx-prem-1", "payment_method": "usdt"},
        ):
            result = execute_premium_redeem(str(self.grant.id))
        self.assertTrue(result["ok"])
        row = UserPremiumGrant.objects.get(id=self.grant.id)
        self.assertEqual(row.status, UserPremiumGrant.STATUS_REDEEMED)
        self.assertEqual((row.metadata or {}).get("redeem", {}).get("provider_ref"), "tx-prem-1")

    def test_execute_soft_fail_returns_to_inventory(self):
        start_premium_redeem(
            user=self.user,
            premium_months=3,
            recipient="luckyone",
            quantity=1,
        )
        with patch(
            "apps.core.fragment_client.purchase_premium",
            side_effect=ClientError("PREMIUM_ALREADY_ACTIVE", "Already subscribed", 400),
        ):
            result = execute_premium_redeem(str(self.grant.id))
        self.assertFalse(result["ok"])
        row = UserPremiumGrant.objects.get(id=self.grant.id)
        self.assertEqual(row.status, UserPremiumGrant.STATUS_IN_INVENTORY)
        self.assertTrue(
            UserPremiumEvent.objects.filter(
                grant_row_id=row.id,
                kind=UserPremiumEvent.KIND_REDEEM_FAILED,
            ).exists()
        )