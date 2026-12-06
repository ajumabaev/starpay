"""Withdraw hold/refund + referral Stars accrual + admin mark-complete."""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase, TestCase, override_settings

from apps.core.exceptions import ClientError
from apps.core.models import (
    Asset,
    BuyOrder,
    CryptoOperation,
    ReferralReward,
    RewardBalance,
    RewardLedgerEntry,
    User,
)
from apps.core.rewards import (
    REWARD_ASSET,
    accrue_referral_rewards,
    admin_cancel_crypto_operation,
    admin_mark_crypto_operation_complete,
    apply_reward_ledger_entry,
    create_reward_withdraw,
    execute_crypto_operation,
)
from apps.core.services import admin_mark_order_complete, get_or_create_app_config


@override_settings(DEBUG=True)
class WithdrawHoldTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="tg_hold", telegram_id=701, telegram_username="holduser")
        Asset.objects.update_or_create(
            symbol="STARS",
            defaults={
                "name": "Telegram Stars",
                "is_enabled": True,
                "min_buy_amount": Decimal("50"),
                "max_buy_amount": Decimal("10000"),
            },
        )
        cfg = get_or_create_app_config()
        cfg.reward_withdraw_enabled = True
        cfg.save(update_fields=["reward_withdraw_enabled"])
        apply_reward_ledger_entry(
            user=self.user,
            entry_type=RewardLedgerEntry.CREDIT,
            amount=Decimal("200"),
            reason=RewardLedgerEntry.REASON_ADMIN_ADJUST,
            idempotency_key="hold-credit-200",
        )

    @patch("apps.core.rewards.effective_reward_withdraw_min", return_value=Decimal("50"))
    @patch("apps.core.rewards.effective_reward_withdraw_max", return_value=Decimal("10000"))
    def test_create_hold_does_not_bump_lifetime(self, _max, _min):
        create_reward_withdraw(
            user=self.user,
            amount=Decimal("50"),
            destination_address="holduser",
            idempotency_key="hold-1",
        )
        bal = RewardBalance.objects.get(user=self.user, asset_symbol=REWARD_ASSET)
        self.assertEqual(bal.available, Decimal("150"))
        self.assertEqual(bal.lifetime_withdrawn, Decimal("0"))
        self.assertTrue(
            RewardLedgerEntry.objects.filter(
                user=self.user,
                reason=RewardLedgerEntry.REASON_WITHDRAW,
                entry_type=RewardLedgerEntry.DEBIT,
            ).exists()
        )

    @patch("apps.core.rewards.effective_reward_withdraw_min", return_value=Decimal("50"))
    @patch("apps.core.rewards.effective_reward_withdraw_max", return_value=Decimal("10000"))
    def test_admin_cancel_refunds_hold(self, _max, _min):
        op = create_reward_withdraw(
            user=self.user,
            amount=Decimal("50"),
            destination_address="holduser",
            idempotency_key="hold-cancel",
        )
        admin_cancel_crypto_operation(operation_id=str(op.id))
        bal = RewardBalance.objects.get(user=self.user, asset_symbol=REWARD_ASSET)
        self.assertEqual(bal.available, Decimal("200"))
        self.assertEqual(bal.lifetime_withdrawn, Decimal("0"))
        op.refresh_from_db()
        self.assertEqual(op.status, CryptoOperation.STATUS_CANCELLED)

    @patch("apps.core.rewards.effective_reward_withdraw_min", return_value=Decimal("50"))
    @patch("apps.core.rewards.effective_reward_withdraw_max", return_value=Decimal("10000"))
    def test_admin_mark_complete_rejects_balance_topup(self, _max, _min):
        op = CryptoOperation.objects.create(
            user=self.user,
            number=88099,
            op_type=CryptoOperation.OP_BALANCE_TOPUP,
            status=CryptoOperation.STATUS_PENDING,
            asset_symbol=REWARD_ASSET,
            amount=Decimal("50"),
            idempotency_key="topup-force-complete",
            metadata={"amount_fiat": "10000"},
        )
        with self.assertRaises(ClientError) as ctx:
            admin_mark_crypto_operation_complete(operation_id=str(op.id))
        self.assertEqual(ctx.exception.code, "CRYPTO_OP_NOT_COMPLETABLE")
        op.refresh_from_db()
        self.assertEqual(op.status, CryptoOperation.STATUS_PENDING)

    @patch("apps.core.fragment_client.purchase_stars")
    @patch("apps.core.fragment_client.is_configured", return_value=True)
    @patch("apps.core.services.execution_enabled", return_value=True)
    @patch("apps.core.rewards.effective_reward_withdraw_min", return_value=Decimal("50"))
    @patch("apps.core.rewards.effective_reward_withdraw_max", return_value=Decimal("10000"))
    def test_execute_success_bumps_lifetime(self, _max, _min, _exec, _cfg, mock_buy):
        mock_buy.return_value = {"transaction_id": "frag-tx-1"}
        op = create_reward_withdraw(
            user=self.user,
            amount=Decimal("50"),
            destination_address="holduser",
            idempotency_key="hold-ok",
        )
        result = execute_crypto_operation(str(op.id))
        self.assertTrue(result.get("ok"))
        bal = RewardBalance.objects.get(user=self.user, asset_symbol=REWARD_ASSET)
        self.assertEqual(bal.available, Decimal("150"))
        self.assertEqual(bal.lifetime_withdrawn, Decimal("50"))
        op.refresh_from_db()
        self.assertEqual(op.status, CryptoOperation.STATUS_COMPLETED)

    @patch("apps.core.rewards.effective_reward_withdraw_min", return_value=Decimal("50"))
    @patch("apps.core.rewards.effective_reward_withdraw_max", return_value=Decimal("10000"))
    def test_admin_mark_complete_no_refund(self, _max, _min):
        op = create_reward_withdraw(
            user=self.user,
            amount=Decimal("50"),
            destination_address="holduser",
            idempotency_key="hold-manual",
        )
        admin_mark_crypto_operation_complete(operation_id=str(op.id))
        bal = RewardBalance.objects.get(user=self.user, asset_symbol=REWARD_ASSET)
        self.assertEqual(bal.available, Decimal("150"))
        self.assertEqual(bal.lifetime_withdrawn, Decimal("50"))
        op.refresh_from_db()
        self.assertEqual(op.status, CryptoOperation.STATUS_COMPLETED)


@override_settings(DEBUG=True)
class ReferralAccrualTests(TestCase):
    def setUp(self):
        self.referrer = User.objects.create_user(username="ref_a", telegram_id=801)
        self.invitee = User.objects.create_user(
            username="ref_b", telegram_id=802, referred_by=self.referrer
        )
        self.asset = Asset.objects.update_or_create(
            symbol="STARS",
            defaults={
                "name": "Telegram Stars",
                "is_enabled": True,
                "min_buy_amount": Decimal("50"),
                "max_buy_amount": Decimal("10000"),
            },
        )[0]
        cfg = get_or_create_app_config()
        cfg.referral_enabled = True
        cfg.referral_referrer_percent = Decimal("5")
        cfg.referral_invitee_percent_1 = Decimal("1")
        cfg.referral_invitee_percent_2 = Decimal("2")
        cfg.referral_invitee_percent_3 = Decimal("3")
        cfg.save()

    def _complete_order(self, *, qty: int, n: int) -> BuyOrder:
        return BuyOrder.objects.create(
            number=9000 + n,
            user=self.invitee,
            asset=self.asset,
            status=BuyOrder.STATUS_COMPLETED,
            amount_crypto=Decimal(qty),
            recipient="invitee",
            destination_address="invitee",
            fiat_currency="UZS",
            amount_fiat=Decimal("10000"),
            amount_usdt_cost=Decimal("1"),
            amount_usdt_charged=Decimal("1.03"),
            dry_run=False,
            idempotency_key=f"ref-order-{n}",
        )

    def test_first_buy_credits_referrer_and_invitee_stage(self):
        order = self._complete_order(qty=100, n=1)
        accrue_referral_rewards(str(order.id))
        # Referrer 5% of 100 = 5; invitee 1% of 100 = 1
        ref_bal = RewardBalance.objects.get(user=self.referrer, asset_symbol=REWARD_ASSET)
        inv_bal = RewardBalance.objects.get(user=self.invitee, asset_symbol=REWARD_ASSET)
        self.assertEqual(ref_bal.available, Decimal("5"))
        self.assertEqual(inv_bal.available, Decimal("1"))
        self.assertEqual(
            ReferralReward.objects.filter(order=order, kind=ReferralReward.KIND_REFERRER).count(),
            1,
        )
        self.assertEqual(
            ReferralReward.objects.filter(order=order, kind=ReferralReward.KIND_INVITEE_STAGE).count(),
            1,
        )

    def test_three_stages_then_only_referrer(self):
        for i in range(1, 5):
            order = self._complete_order(qty=100, n=i)
            accrue_referral_rewards(str(order.id))
        # Invitee: 1+2+3 = 6; no 4th stage
        inv_bal = RewardBalance.objects.get(user=self.invitee, asset_symbol=REWARD_ASSET)
        self.assertEqual(inv_bal.available, Decimal("6"))
        self.assertEqual(
            ReferralReward.objects.filter(
                beneficiary=self.invitee, kind=ReferralReward.KIND_INVITEE_STAGE
            ).count(),
            3,
        )
        # Referrer: 5% * 100 * 4 buys = 20
        ref_bal = RewardBalance.objects.get(user=self.referrer, asset_symbol=REWARD_ASSET)
        self.assertEqual(ref_bal.available, Decimal("20"))

    @patch("apps.core.fragment_client.get_stars_usd_price", return_value=Decimal("2.00"))
    def test_premium_uses_usdt_stars_equivalent_not_months(self, _price):
        """amount_crypto is months for Premium — must not be the referral base."""
        premium = Asset.objects.update_or_create(
            symbol="PREMIUM",
            defaults={
                "name": "Telegram Premium",
                "is_enabled": True,
                "min_buy_amount": Decimal("3"),
                "max_buy_amount": Decimal("12"),
                "metadata": {"product_type": "premium"},
            },
        )[0]
        # 12 months in amount_crypto; USDT charged $20 → unit $0.02/star (100→$2) = 1000 stars base.
        # Referrer 5% = 50; invitee stage1 1% = 10. Months*5% would ROUND_DOWN to 0.
        order = BuyOrder.objects.create(
            number=9101,
            user=self.invitee,
            asset=premium,
            status=BuyOrder.STATUS_COMPLETED,
            amount_crypto=Decimal("12"),
            recipient="invitee",
            destination_address="invitee",
            fiat_currency="UZS",
            amount_fiat=Decimal("250000"),
            amount_usdt_cost=Decimal("18"),
            amount_usdt_charged=Decimal("20"),
            dry_run=False,
            idempotency_key="ref-premium-1",
            metadata={"product_type": "premium", "quantity": 12},
        )
        accrue_referral_rewards(str(order.id))
        ref_bal = RewardBalance.objects.get(user=self.referrer, asset_symbol=REWARD_ASSET)
        inv_bal = RewardBalance.objects.get(user=self.invitee, asset_symbol=REWARD_ASSET)
        self.assertEqual(ref_bal.available, Decimal("50"))
        self.assertEqual(inv_bal.available, Decimal("10"))

    def test_organic_buyer_gets_no_invitee_or_referrer_reward(self):
        """Stage bonuses require referred_by — organic buyers must not be credited."""
        organic = User.objects.create_user(username="ref_organic", telegram_id=803)
        order = BuyOrder.objects.create(
            number=9201,
            user=organic,
            asset=self.asset,
            status=BuyOrder.STATUS_COMPLETED,
            amount_crypto=Decimal("100"),
            recipient="organic",
            destination_address="organic",
            fiat_currency="UZS",
            amount_fiat=Decimal("10000"),
            amount_usdt_cost=Decimal("1"),
            amount_usdt_charged=Decimal("1.03"),
            dry_run=False,
            idempotency_key="ref-organic-1",
        )
        result = accrue_referral_rewards(str(order.id))
        self.assertEqual(result.get("created"), [])
        self.assertFalse(
            ReferralReward.objects.filter(order=order).exists(),
        )
        self.assertFalse(
            RewardBalance.objects.filter(user=organic, asset_symbol=REWARD_ASSET).exists(),
        )


class ReferralAttachGuardsTests(TestCase):
    def setUp(self):
        from apps.core.services import ensure_referral_code

        self.older = User.objects.create_user(username="ref_old", telegram_id=901)
        ensure_referral_code(self.older)
        self.older_code = self.older.referral_link.code

    def test_first_create_with_code_attaches(self):
        from apps.core.services import attach_referral_if_needed, ensure_referral_code

        invitee = User.objects.create_user(username="ref_new", telegram_id=902)
        ok = attach_referral_if_needed(invitee, self.older_code, is_new_user=True)
        self.assertTrue(ok)
        invitee.refresh_from_db()
        self.assertEqual(invitee.referred_by_id, self.older.id)
        # Second call (late login) must not change / re-bind.
        ensure_referral_code(invitee)
        other = User.objects.create_user(username="ref_other", telegram_id=903)
        ensure_referral_code(other)
        ok2 = attach_referral_if_needed(self.older, other.referral_link.code, is_new_user=False)
        self.assertFalse(ok2)
        self.older.refresh_from_db()
        self.assertIsNone(self.older.referred_by_id)

    def test_late_bind_rejected_even_without_referrer(self):
        from apps.core.services import attach_referral_if_needed, ensure_referral_code

        # Existing organic user (already "started") must not late-bind a newer friend's code.
        organic = User.objects.create_user(username="ref_organic2", telegram_id=904)
        newer = User.objects.create_user(username="ref_newer", telegram_id=905)
        ensure_referral_code(newer)
        ok = attach_referral_if_needed(organic, newer.referral_link.code, is_new_user=False)
        self.assertFalse(ok)
        organic.refresh_from_db()
        self.assertIsNone(organic.referred_by_id)

    def test_rejects_newer_referrer(self):
        from apps.core.services import attach_referral_if_needed, ensure_referral_code

        newer = User.objects.create_user(username="ref_cycle_new", telegram_id=906)
        ensure_referral_code(newer)
        # Even if marked is_new_user, cannot attach to a newer account.
        ok = attach_referral_if_needed(self.older, newer.referral_link.code, is_new_user=True)
        self.assertFalse(ok)
        self.older.refresh_from_db()
        self.assertIsNone(self.older.referred_by_id)


class ReferralRepairTests(TestCase):
    def test_repair_clears_late_bind_and_claws_rewards(self):
        from apps.core.models import Asset, BuyOrder, ReferralReward
        from apps.core.referral_repair import repair_invalid_referrals
        from apps.core.rewards import REWARD_ASSET, apply_reward_ledger_entry
        from apps.core.services import ensure_referral_code

        older = User.objects.create_user(username="rep_old", telegram_id=911)
        ensure_referral_code(older)
        newer = User.objects.create_user(username="rep_new", telegram_id=912)
        ensure_referral_code(newer)
        # Late-bind: older wrongly points at newer.
        older.referred_by = newer
        older.save(update_fields=["referred_by"])

        asset = Asset.objects.create(
            symbol="STARS",
            name="Stars",
            chain="telegram",
            is_enabled=True,
            metadata={"product_type": "stars"},
        )
        order = BuyOrder.objects.create(
            number=9301,
            user=older,
            asset=asset,
            status=BuyOrder.STATUS_COMPLETED,
            amount_crypto=Decimal("100"),
            recipient="rep_old",
            destination_address="rep_old",
            fiat_currency="UZS",
            amount_fiat=Decimal("10000"),
            amount_usdt_cost=Decimal("1"),
            amount_usdt_charged=Decimal("1"),
            dry_run=False,
            idempotency_key="rep-order-1",
        )
        # Fake rewards as if accrue ran under the bad link.
        ref_row = ReferralReward.objects.create(
            beneficiary=newer,
            source_user=older,
            order=order,
            kind=ReferralReward.KIND_REFERRER,
            stage=None,
            percent=Decimal("5"),
            base_amount_stars=Decimal("100"),
            amount_stars=Decimal("5"),
            idempotency_key=f"ref:{order.id}:referrer",
        )
        inv_row = ReferralReward.objects.create(
            beneficiary=older,
            source_user=older,
            order=order,
            kind=ReferralReward.KIND_INVITEE_STAGE,
            stage=1,
            percent=Decimal("1"),
            base_amount_stars=Decimal("100"),
            amount_stars=Decimal("1"),
            idempotency_key=f"ref:{order.id}:invitee_stage",
        )
        apply_reward_ledger_entry(
            user=newer,
            entry_type=RewardLedgerEntry.CREDIT,
            amount=Decimal("5"),
            reason=RewardLedgerEntry.REASON_REFERRER,
            idempotency_key=f"ledger:ref:{order.id}:referrer",
            referral_reward=ref_row,
        )
        apply_reward_ledger_entry(
            user=older,
            entry_type=RewardLedgerEntry.CREDIT,
            amount=Decimal("1"),
            reason=RewardLedgerEntry.REASON_INVITEE_STAGE,
            idempotency_key=f"ledger:ref:{order.id}:invitee_stage",
            referral_reward=inv_row,
        )

        dry = repair_invalid_referrals(dry_run=True)
        self.assertEqual(dry["invalid_edges"], 1)
        older.refresh_from_db()
        self.assertEqual(older.referred_by_id, newer.id)  # dry-run keeps link

        applied = repair_invalid_referrals(dry_run=False)
        self.assertEqual(applied["invalid_edges"], 1)
        older.refresh_from_db()
        self.assertIsNone(older.referred_by_id)
        self.assertFalse(ReferralReward.objects.filter(id=ref_row.id).exists())
        self.assertFalse(ReferralReward.objects.filter(id=inv_row.id).exists())
        from apps.core.models import RewardBalance

        self.assertEqual(
            RewardBalance.objects.get(user=newer, asset_symbol=REWARD_ASSET).available,
            Decimal("0"),
        )
        self.assertEqual(
            RewardBalance.objects.get(user=older, asset_symbol=REWARD_ASSET).available,
            Decimal("0"),
        )


class AdminMarkCompleteUnitTests(SimpleTestCase):
    def test_service_exported(self):
        from apps.core import services

        self.assertTrue(callable(services.admin_mark_order_complete))
        self.assertTrue(callable(services.admin_process_order))


class AcquisitionSourceTests(TestCase):
    def test_instagram_sets_source_not_referral(self):
        from apps.core.services import apply_telegram_start_payload

        user = User.objects.create_user(username="acq_ig", telegram_id=701)
        result = apply_telegram_start_payload(user, "instagram", is_new_user=True)
        user.refresh_from_db()
        self.assertEqual(result["acquisition_source"], "instagram")
        self.assertFalse(result["referral_attached"])
        self.assertEqual(user.acquisition_source, "instagram")
        self.assertIsNotNone(user.acquisition_source_at)
        self.assertIsNone(user.referred_by_id)

    def test_referral_code_does_not_become_source(self):
        from apps.core.services import apply_telegram_start_payload, ensure_referral_code

        referrer = User.objects.create_user(username="acq_ref", telegram_id=702)
        ensure_referral_code(referrer)
        code = referrer.referral_link.code

        invitee = User.objects.create_user(username="acq_inv", telegram_id=703)
        result = apply_telegram_start_payload(invitee, code, is_new_user=True)
        invitee.refresh_from_db()
        self.assertTrue(result["referral_attached"])
        self.assertEqual(result["acquisition_source"], "")
        self.assertEqual(invitee.referred_by_id, referrer.id)
        self.assertEqual(invitee.acquisition_source, "")

    def test_source_first_touch_only_no_overwrite(self):
        from apps.core.services import apply_telegram_start_payload

        user = User.objects.create_user(username="acq_ft", telegram_id=704)
        apply_telegram_start_payload(user, "instagram", is_new_user=True)
        user.refresh_from_db()
        first_at = user.acquisition_source_at

        # Even if somehow called again as "new", already-set source stays.
        apply_telegram_start_payload(user, "ads", is_new_user=True)
        user.refresh_from_db()
        self.assertEqual(user.acquisition_source, "instagram")
        self.assertEqual(user.acquisition_source_at, first_at)

        apply_telegram_start_payload(user, "tiktok", is_new_user=False)
        user.refresh_from_db()
        self.assertEqual(user.acquisition_source, "instagram")

    def test_empty_source_stays_empty_forever(self):
        """Organic create (no payload) must never late-fill from later /start."""
        from apps.core.services import (
            apply_telegram_start_payload,
            set_acquisition_source_if_needed,
        )

        user = User.objects.create_user(username="acq_org", telegram_id=708)
        apply_telegram_start_payload(user, "", is_new_user=True)
        user.refresh_from_db()
        self.assertEqual(user.acquisition_source, "")
        self.assertIsNone(user.acquisition_source_at)

        # Returning user opens with marketing deep-link — must stay empty.
        apply_telegram_start_payload(user, "instagram", is_new_user=False)
        user.refresh_from_db()
        self.assertEqual(user.acquisition_source, "")
        self.assertIsNone(user.acquisition_source_at)

        # Direct setter also refuses without is_new_user / when empty late.
        self.assertFalse(
            set_acquisition_source_if_needed(user, "ads", is_new_user=False)
        )
        user.refresh_from_db()
        self.assertEqual(user.acquisition_source, "")

    def test_invalid_payload_ignored(self):
        from apps.core.services import apply_telegram_start_payload, normalize_acquisition_source

        self.assertEqual(normalize_acquisition_source("Bad Source!"), "")
        self.assertEqual(normalize_acquisition_source("Instagram"), "instagram")

        user = User.objects.create_user(username="acq_bad", telegram_id=705)
        result = apply_telegram_start_payload(user, "!!!", is_new_user=True)
        user.refresh_from_db()
        self.assertEqual(result["acquisition_source"], "")
        self.assertEqual(user.acquisition_source, "")

    def test_existing_referral_code_failed_attach_not_source(self):
        """Valid ReferralLink that cannot attach must not be stored as acquisition_source."""
        from apps.core.services import apply_telegram_start_payload, ensure_referral_code

        older = User.objects.create_user(username="acq_old", telegram_id=706)
        ensure_referral_code(older)
        newer = User.objects.create_user(username="acq_new", telegram_id=707)
        ensure_referral_code(newer)

        # Older user with newer's code: attach fails (referrer must be older).
        result = apply_telegram_start_payload(
            older, newer.referral_link.code, is_new_user=True
        )
        older.refresh_from_db()
        self.assertFalse(result["referral_attached"])
        self.assertEqual(result["acquisition_source"], "")
        self.assertEqual(older.acquisition_source, "")
        self.assertIsNone(older.referred_by_id)
