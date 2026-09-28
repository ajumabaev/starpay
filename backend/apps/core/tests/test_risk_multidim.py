"""Multi-dimensional risk: modules, delay, trust rehab, FE masking."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.core.models import Asset, BuyOrder, User, UserRiskProfile
from apps.core.risk.constants import (
    DECISION_ALLOW,
    DECISION_DELAY,
    DECISION_HOLD,
    MODULE_HIGH,
    REHAB_SETTLES_REQUIRED,
)
from apps.core.risk.decision import decide
from apps.core.risk.engine import assess_and_decide, get_or_create_risk_profile
from apps.core.risk.features import record_successful_money_settle
from apps.core.risk.freeze import activate_account_risk_hold, clear_account_risk_hold
from apps.core.risk.modules import ModuleAssessment, run_all_modules
from apps.core.services import get_or_create_app_config, serialize_order


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
    DEBUG=True,
)
class MultiDimensionalRiskTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            username="tg_md_risk",
            telegram_id=940001,
            telegram_username="mduser",
        )
        # Established-ish age but zero settles → probation.
        self.user.date_joined = timezone.now() - timedelta(days=40)
        self.user.save(update_fields=["date_joined"])
        self.asset = Asset.objects.create(
            symbol="STARS",
            name="Stars",
            chain="telegram",
            is_enabled=True,
            metadata={"product_type": "stars", "provider": "fragment"},
        )
        cfg = get_or_create_app_config()
        cfg.risk_engine_enabled = True
        cfg.risk_hold_amount_uzs = Decimal("500000")
        cfg.risk_new_account_hours = 24
        cfg.save()

    def test_serialize_order_hides_score_and_frozen(self):
        order = BuyOrder.objects.create(
            user=self.user,
            asset=self.asset,
            number=94001,
            status=BuyOrder.STATUS_FROZEN,
            freeze_code="RISK_HOLD",
            freeze_reason="secret",
            freeze_source="risk_engine",
            amount_crypto=Decimal("50"),
            recipient="mduser",
            destination_address="mduser",
            fiat_currency="UZS",
            amount_fiat=Decimal("600000"),
            amount_usdt_cost=Decimal("1"),
            amount_usdt_charged=Decimal("1.2"),
            margin_percent=3,
            idempotency_key="md-ser-1",
        )
        with patch("apps.core.ops_alerts.enqueue_risk_review_alert"):
            activate_account_risk_hold(self.user, code="RISK_HOLD", reason="test")
        data = serialize_order(order)
        self.assertEqual(data["status"], BuyOrder.STATUS_FULFILLING)
        self.assertTrue(data.get("risk_review"))
        blob = str(data)
        self.assertNotIn("RISK_HOLD", blob)
        self.assertNotIn("risk_score", blob)
        self.assertNotIn("freeze_code", blob)

    def test_idle_time_does_not_grant_trust(self):
        profile = get_or_create_risk_profile(self.user)
        self.assertEqual(profile.successful_money_settles, 0)
        assessments = run_all_modules(user=self.user, kind="order", amount_uzs=Decimal("10000"))
        account = next(a for a in assessments if a.module == "account")
        self.assertGreaterEqual(account.score, 15)
        self.assertIn("No successful money settles", " ".join(account.reasons))

    def test_record_settle_builds_trust(self):
        for _ in range(10):
            record_successful_money_settle(user=self.user, kind="order", amount_uzs=Decimal("10000"))
        profile = UserRiskProfile.objects.get(user=self.user)
        self.assertEqual(profile.successful_money_settles, 10)
        assessments = run_all_modules(user=self.user, kind="order", amount_uzs=Decimal("10000"))
        account = next(a for a in assessments if a.module == "account")
        self.assertTrue(any("10+" in r for r in account.reasons))

    def test_clear_hold_keeps_rehab(self):
        with patch("apps.core.ops_alerts.enqueue_risk_review_alert"):
            activate_account_risk_hold(self.user, code="RISK_HOLD", reason="fraud")
        clear_account_risk_hold(self.user, reason="admin")
        profile = UserRiskProfile.objects.get(user=self.user)
        self.assertFalse(profile.risk_hold_active)
        self.assertTrue(profile.rehab_required)
        self.assertEqual(profile.rehab_until_settles, REHAB_SETTLES_REQUIRED)

    @patch("apps.core.ops_alerts.enqueue_risk_review_alert")
    def test_activate_hold_alerts_standalone_once(self, alert):
        self.assertTrue(
            activate_account_risk_hold(self.user, code="RISK_HOLD", reason="fraud")
        )
        alert.assert_called_once()
        self.assertFalse(
            activate_account_risk_hold(self.user, code="RISK_HOLD", reason="fraud again")
        )
        alert.assert_called_once()

    @patch("apps.core.ops_alerts.enqueue_risk_review_alert")
    def test_activate_hold_skips_alert_when_order_linked(self, alert):
        order = BuyOrder.objects.create(
            user=self.user,
            asset=self.asset,
            number=94001,
            status=BuyOrder.STATUS_FROZEN,
            amount_crypto=Decimal("50"),
            recipient="mduser",
            destination_address="mduser",
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_usdt_cost=Decimal("1"),
            amount_usdt_charged=Decimal("1.2"),
            margin_percent=3,
            idempotency_key="md-alert-order-1",
        )
        self.assertTrue(
            activate_account_risk_hold(
                self.user, code="RISK_HOLD", reason="fraud", order=order
            )
        )
        alert.assert_not_called()

    def test_inherited_flag_ignored_after_clear_hold(self):
        from apps.core.risk.gates import after_buy_order_paid

        with patch("apps.core.ops_alerts.enqueue_risk_review_alert"):
            activate_account_risk_hold(self.user, code="RISK_HOLD", reason="fraud")
        order = BuyOrder.objects.create(
            user=self.user,
            asset=self.asset,
            number=94002,
            status=BuyOrder.STATUS_PAID,
            amount_crypto=Decimal("50"),
            recipient="mduser",
            destination_address="mduser",
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_usdt_cost=Decimal("1"),
            amount_usdt_charged=Decimal("1.2"),
            margin_percent=3,
            idempotency_key="md-inh-1",
            metadata={"risk_hold_inherited": True},
        )
        clear_account_risk_hold(self.user, reason="admin")
        order.refresh_from_db()
        self.assertFalse((order.metadata or {}).get("risk_hold_inherited"))

        # Even if stale flag somehow remains, settle must not re-freeze on inherited alone.
        order.metadata = {**(order.metadata or {}), "risk_hold_inherited": True}
        order.save(update_fields=["metadata", "updated_at"])
        with patch("apps.core.tasks.fulfill_buy_order.delay") as fulfill:
            with patch("apps.core.ops_alerts.enqueue_order_frozen_alert"):
                result = after_buy_order_paid(order)
        self.assertFalse(result.get("frozen"))
        self.assertTrue(result.get("queued") or result.get("delayed"))
        fulfill.assert_called()
        order.refresh_from_db()
        self.assertNotEqual(order.status, BuyOrder.STATUS_FROZEN)

    def test_rehab_large_amount_delays_not_hold(self):
        with patch("apps.core.ops_alerts.enqueue_risk_review_alert"):
            activate_account_risk_hold(self.user, code="RISK_HOLD", reason="fraud")
        clear_account_risk_hold(self.user, reason="admin")
        profile = get_or_create_risk_profile(self.user)
        assessments = [
            ModuleAssessment("account", 10, "LOW", reasons=["ok"]),
            ModuleAssessment("payment", 20, "LOW", reasons=["ok"]),
            ModuleAssessment("velocity", 10, "LOW", reasons=["ok"]),
            ModuleAssessment("device", 5, "CLEAR", reasons=["ok"]),
            ModuleAssessment("behavior", 5, "CLEAR", reasons=["ok"]),
            ModuleAssessment("destination", 0, "CLEAR", reasons=["ok"]),
            ModuleAssessment("trust_rehab", 55, "MEDIUM", reasons=["rehab"]),
        ]
        cfg = get_or_create_app_config()
        out = decide(
            assessments=assessments,
            user=self.user,
            kind="order",
            amount_uzs=Decimal("600000"),
            amount_stars=None,
            level="LOW",
            score=30,
            cfg=cfg,
            profile=profile,
            features={"successful_settles": 5, "daily_volume_uzs": "0"},
        )
        self.assertEqual(out.decision, DECISION_DELAY)
        self.assertIn("TRUST_REHAB_DELAY", out.reason_codes)

    def test_effective_limits_trusted_still_capped(self):
        from apps.core.risk.constants import TIER_TRUSTED
        from apps.core.risk.limits import effective_limits, trust_tier_for

        profile = get_or_create_risk_profile(self.user)
        profile.successful_money_settles = 50
        profile.rehab_required = False
        profile.risk_hold_active = False
        profile.risk_score = 10
        profile.save()
        self.assertEqual(trust_tier_for(profile), TIER_TRUSTED)
        caps = effective_limits(level="LOW", profile=profile, score=10)
        self.assertEqual(caps["max_order_uzs"], Decimal("5000000"))
        self.assertEqual(caps["daily_volume_uzs"], Decimal("8000000"))

    def test_probation_caps_new_user(self):
        from apps.core.risk.constants import TIER_PROBATION
        from apps.core.risk.limits import effective_limits, trust_tier_for

        profile = get_or_create_risk_profile(self.user)
        self.assertEqual(trust_tier_for(profile), TIER_PROBATION)
        caps = effective_limits(level="LOW", profile=profile, score=10)
        self.assertEqual(caps["max_order_uzs"], Decimal("400000"))
        self.assertEqual(caps["daily_volume_uzs"], Decimal("800000"))

    def test_score_factor_shrinks_caps(self):
        from apps.core.risk.limits import effective_limits, score_limit_factor

        profile = get_or_create_risk_profile(self.user)
        profile.successful_money_settles = 50
        profile.rehab_required = False
        profile.save()
        self.assertEqual(score_limit_factor(70), Decimal("0.35"))
        caps = effective_limits(level="LOW", profile=profile, score=70)
        self.assertEqual(caps["max_order_uzs"], Decimal("1750000"))  # 5M * 0.35

    def test_rehab_clears_after_settles(self):
        with patch("apps.core.ops_alerts.enqueue_risk_review_alert"):
            activate_account_risk_hold(self.user, code="RISK_HOLD", reason="fraud")
        clear_account_risk_hold(self.user, reason="admin")
        profile = UserRiskProfile.objects.get(user=self.user)
        target = profile.rehab_until_settles
        self.assertEqual(target, REHAB_SETTLES_REQUIRED)
        self.assertGreaterEqual(profile.risk_score, 40)
        for _ in range(REHAB_SETTLES_REQUIRED):
            record_successful_money_settle(user=self.user, kind="order")
        profile.refresh_from_db()
        self.assertFalse(profile.rehab_required)
        self.assertEqual(profile.rehab_until_settles, 0)

    def test_velocity_payments_5m_holds_large_only(self):
        assessments = [
            ModuleAssessment(
                "account",
                10,
                "LOW",
                reasons=["ok"],
                signals={},
            ),
            ModuleAssessment("payment", 20, "LOW", reasons=["ok"]),
            ModuleAssessment(
                "velocity",
                80,
                MODULE_HIGH,
                reasons=["fast"],
                signals={
                    "payments_5m": 8,
                    "large_payments_5m": 3,
                    "large_payments_1h": 3,
                    "large_amount_uzs_1h": "1350000",
                },
            ),
            ModuleAssessment("device", 5, "CLEAR", reasons=["ok"]),
            ModuleAssessment("behavior", 5, "CLEAR", reasons=["ok"]),
            ModuleAssessment("destination", 0, "CLEAR", reasons=["ok"]),
            ModuleAssessment("trust_rehab", 0, "CLEAR", reasons=["ok"]),
        ]
        # Many small payments + small current — must NOT HOLD.
        small = decide(
            assessments=assessments,
            user=self.user,
            kind="order",
            amount_uzs=Decimal("100000"),
            amount_stars=None,
            level="LOW",
            score=40,
            profile=get_or_create_risk_profile(self.user),
            features={
                "successful_settles": 20,
                "daily_volume_uzs": "0",
                "velocity": {
                    "payments_5m": 8,
                    "payments_1h": 8,
                    "large_payments_5m": 0,
                    "large_payments_1h": 0,
                    "large_amount_uzs_1h": "0",
                    "amount_uzs_1h": "240000",
                },
            },
        )
        self.assertNotEqual(small.decision, DECISION_HOLD)
        self.assertNotIn("VELOCITY_PAYMENTS_5M", small.reason_codes)

        # Large ticket + 3 large payments in 5m → HOLD this op only.
        large = decide(
            assessments=assessments,
            user=self.user,
            kind="order",
            amount_uzs=Decimal("450000"),
            amount_stars=None,
            level="LOW",
            score=40,
            profile=get_or_create_risk_profile(self.user),
            features={
                "successful_settles": 20,
                "daily_volume_uzs": "0",
                "velocity": {
                    "payments_5m": 8,
                    "payments_1h": 8,
                    "large_payments_5m": 3,
                    "large_payments_1h": 3,
                    "large_amount_uzs_1h": "1350000",
                },
            },
        )
        self.assertEqual(large.decision, DECISION_HOLD)
        self.assertIn("VELOCITY_PAYMENTS_5M", large.reason_codes)
        self.assertFalse(large.arm_account_hold)

        # Aggregate large volume in 1h → HOLD.
        volume = decide(
            assessments=[
                ModuleAssessment("account", 10, "LOW", reasons=["ok"]),
                ModuleAssessment("payment", 10, "LOW", reasons=["ok"]),
                ModuleAssessment("velocity", 40, "MEDIUM", reasons=["vol"], signals={}),
                ModuleAssessment("device", 0, "CLEAR", reasons=["ok"]),
                ModuleAssessment("behavior", 0, "CLEAR", reasons=["ok"]),
                ModuleAssessment("destination", 0, "CLEAR", reasons=["ok"]),
                ModuleAssessment("trust_rehab", 0, "CLEAR", reasons=["ok"]),
            ],
            user=self.user,
            kind="order",
            amount_uzs=Decimal("500000"),
            amount_stars=None,
            level="LOW",
            score=30,
            profile=get_or_create_risk_profile(self.user),
            features={
                "successful_settles": 20,
                "velocity": {
                    "large_payments_5m": 1,
                    "large_payments_1h": 2,
                    "large_amount_uzs_1h": "2100000",
                },
            },
        )
        self.assertEqual(volume.decision, DECISION_HOLD)
        self.assertIn("VELOCITY_AMOUNT_1H", volume.reason_codes)

    def test_probation_daily_over_hard_holds_this_op(self):
        profile = get_or_create_risk_profile(self.user)
        assessments = [
            ModuleAssessment("account", 10, "LOW", reasons=["ok"]),
            ModuleAssessment("payment", 10, "LOW", reasons=["ok"]),
            ModuleAssessment("velocity", 0, "CLEAR", reasons=["ok"]),
            ModuleAssessment("device", 0, "CLEAR", reasons=["ok"]),
            ModuleAssessment("behavior", 0, "CLEAR", reasons=["ok"]),
            ModuleAssessment("destination", 0, "CLEAR", reasons=["ok"]),
            ModuleAssessment("trust_rehab", 0, "CLEAR", reasons=["ok"]),
        ]
        # 750k used + 100k → 850k / 800k probation daily → HARD (tx only, no account arm)
        out = decide(
            assessments=assessments,
            user=self.user,
            kind="order",
            amount_uzs=Decimal("100000"),
            amount_stars=None,
            level="LOW",
            score=10,
            profile=profile,
            features={
                "successful_settles": 0,
                "daily_volume_uzs": "750000",
                "daily_volume_uzs_live": "750000",
            },
        )
        self.assertEqual(out.decision, DECISION_HOLD)
        self.assertIn("LIMIT_HARD", out.reason_codes)
        self.assertFalse(out.arm_account_hold)

    def test_soft_daily_band_delays_not_hold(self):
        profile = get_or_create_risk_profile(self.user)
        profile.successful_money_settles = 50
        profile.save(update_fields=["successful_money_settles", "updated_at"])
        assessments = [
            ModuleAssessment("account", 10, "LOW", reasons=["ok"]),
            ModuleAssessment("payment", 10, "LOW", reasons=["ok"]),
            ModuleAssessment("velocity", 0, "CLEAR", reasons=["ok"]),
            ModuleAssessment("device", 0, "CLEAR", reasons=["ok"]),
            ModuleAssessment("behavior", 0, "CLEAR", reasons=["ok"]),
            ModuleAssessment("destination", 0, "CLEAR", reasons=["ok"]),
            ModuleAssessment("trust_rehab", 0, "CLEAR", reasons=["ok"]),
        ]
        # Trusted daily 8M; soft starts at 50% = 4M. Used 4.1M + 100k → soft DELAY.
        out = decide(
            assessments=assessments,
            user=self.user,
            kind="order",
            amount_uzs=Decimal("100000"),
            amount_stars=None,
            level="LOW",
            score=10,
            profile=profile,
            features={
                "successful_settles": 50,
                "daily_volume_uzs_live": "4100000",
                "volume_reserved": False,
            },
        )
        self.assertEqual(out.decision, DECISION_DELAY)
        self.assertIn("LIMIT_SOFT", out.reason_codes)
        self.assertFalse(out.arm_account_hold)

    def test_emergency_daily_arms_account(self):
        profile = get_or_create_risk_profile(self.user)
        assessments = [
            ModuleAssessment("account", 10, "LOW", reasons=["ok"]),
            ModuleAssessment("payment", 10, "LOW", reasons=["ok"]),
            ModuleAssessment("velocity", 0, "CLEAR", reasons=["ok"]),
            ModuleAssessment("device", 0, "CLEAR", reasons=["ok"]),
            ModuleAssessment("behavior", 0, "CLEAR", reasons=["ok"]),
            ModuleAssessment("destination", 0, "CLEAR", reasons=["ok"]),
            ModuleAssessment("trust_rehab", 0, "CLEAR", reasons=["ok"]),
        ]
        # Probation daily 800k; emergency > 125% → used 900k + 200k = 1.1M / 800k = 1.375
        out = decide(
            assessments=assessments,
            user=self.user,
            kind="order",
            amount_uzs=Decimal("200000"),
            amount_stars=None,
            level="LOW",
            score=10,
            profile=profile,
            features={
                "successful_settles": 0,
                "daily_volume_uzs_live": "900000",
            },
        )
        self.assertEqual(out.decision, DECISION_HOLD)
        self.assertIn("LIMIT_EMERGENCY", out.reason_codes)
        self.assertTrue(out.arm_account_hold)

    def test_hard_tx_freeze_allows_other_creates(self):
        from apps.core.risk.freeze import mark_order_frozen, user_has_risk_hold
        from apps.core.risk.gates import enforce_create_buy_order

        order = BuyOrder.objects.create(
            user=self.user,
            asset=self.asset,
            number=94050,
            status=BuyOrder.STATUS_PAID,
            amount_crypto=Decimal("50"),
            recipient="mduser",
            destination_address="mduser",
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_usdt_cost=Decimal("1"),
            amount_usdt_charged=Decimal("1.2"),
            margin_percent=3,
            idempotency_key="md-tx-only-1",
        )
        with patch("apps.core.ops_alerts.enqueue_order_frozen_alert"):
            mark_order_frozen(
                order,
                code="AMOUNT_HOLD",
                reason="hard limit",
                source="system",
                alert=False,
                arm_account_hold=False,
            )
        self.assertFalse(user_has_risk_hold(self.user))
        # Other creates still allowed (not RISK_REVIEW at start).
        d = enforce_create_buy_order(user=self.user, amount_fiat=Decimal("10000"))
        self.assertIsNotNone(d)

    def test_volume_reserved_does_not_double_count(self):
        profile = get_or_create_risk_profile(self.user)
        assessments = [
            ModuleAssessment("account", 10, "LOW", reasons=["ok"]),
            ModuleAssessment("payment", 10, "LOW", reasons=["ok"]),
            ModuleAssessment("velocity", 0, "CLEAR", reasons=["ok"]),
            ModuleAssessment("device", 0, "CLEAR", reasons=["ok"]),
            ModuleAssessment("behavior", 0, "CLEAR", reasons=["ok"]),
            ModuleAssessment("destination", 0, "CLEAR", reasons=["ok"]),
            ModuleAssessment("trust_rehab", 0, "CLEAR", reasons=["ok"]),
        ]
        # Probation daily 800k. Soft starts at 50%. Live already includes this 100k
        # (reserved) so projected stays 350k → CLEAR/ALLOW. Double-adding amount
        # would push 450k → LIMIT_SOFT DELAY.
        common = dict(
            assessments=assessments,
            user=self.user,
            kind="order",
            amount_uzs=Decimal("100000"),
            amount_stars=None,
            level="LOW",
            score=10,
            profile=profile,
        )
        out = decide(
            **common,
            features={
                "successful_settles": 0,
                "daily_volume_uzs_live": "350000",
                "volume_reserved": True,
            },
        )
        self.assertEqual(out.decision, DECISION_ALLOW)

        doubled = decide(
            **common,
            features={
                "successful_settles": 0,
                "daily_volume_uzs_live": "350000",
                "volume_reserved": False,
            },
        )
        self.assertEqual(doubled.decision, DECISION_DELAY)
        self.assertIn("LIMIT_SOFT", doubled.reason_codes)

    def test_unfreeze_does_not_clear_account_hold(self):
        from apps.core.risk.freeze import admin_unfreeze_order_and_process, mark_order_frozen

        order = BuyOrder.objects.create(
            user=self.user,
            asset=self.asset,
            number=94003,
            status=BuyOrder.STATUS_PAID,
            amount_crypto=Decimal("50"),
            recipient="mduser",
            destination_address="mduser",
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_usdt_cost=Decimal("1"),
            amount_usdt_charged=Decimal("1.2"),
            margin_percent=3,
            idempotency_key="md-unf-1",
        )
        with patch("apps.core.ops_alerts.enqueue_order_frozen_alert"):
            mark_order_frozen(
                order,
                code="RISK_HOLD",
                reason="test",
                source="risk_engine",
                alert=False,
            )
        profile = UserRiskProfile.objects.get(user=self.user)
        self.assertTrue(profile.risk_hold_active)
        with patch("apps.core.tasks.fulfill_buy_order.delay"):
            admin_unfreeze_order_and_process(order_id=str(order.id))
        profile.refresh_from_db()
        self.assertTrue(profile.risk_hold_active)

    def test_multi_high_holds(self):
        assessments = [
            ModuleAssessment("account", 80, MODULE_HIGH, reasons=["new"]),
            ModuleAssessment("payment", 80, MODULE_HIGH, reasons=["big"]),
            ModuleAssessment("velocity", 10, "LOW", reasons=["ok"]),
            ModuleAssessment("device", 5, "CLEAR", reasons=["ok"]),
            ModuleAssessment("behavior", 5, "CLEAR", reasons=["ok"]),
            ModuleAssessment("destination", 0, "CLEAR", reasons=["ok"]),
            ModuleAssessment("trust_rehab", 0, "CLEAR", reasons=["ok"]),
        ]
        out = decide(
            assessments=assessments,
            user=self.user,
            kind="order",
            amount_uzs=Decimal("100000"),
            amount_stars=None,
            level="HIGH",
            score=70,
            profile=get_or_create_risk_profile(self.user),
            features={"successful_settles": 0, "daily_volume_uzs": "0"},
        )
        self.assertEqual(out.decision, DECISION_HOLD)

    @patch("apps.core.risk.features.collect_velocity")
    def test_first_large_amount_holds(self, vel):
        from apps.core.risk.velocity import VelocitySnapshot

        vel.return_value = VelocitySnapshot()
        cfg = get_or_create_app_config()
        cfg.risk_hold_amount_uzs = Decimal("400000")
        cfg.save()
        decision = assess_and_decide(
            user=self.user,
            kind="order",
            amount_uzs=Decimal("450000"),
            persist=True,
        )
        self.assertEqual(decision.decision, DECISION_HOLD)
        self.assertTrue(decision.assessment_id)

    def test_blocked_user_rejects(self):
        self.user.is_blocked = True
        self.user.save(update_fields=["is_blocked"])
        decision = assess_and_decide(
            user=self.user,
            kind="order",
            amount_uzs=Decimal("1000"),
            persist=False,
        )
        self.assertIn(decision.decision, {DECISION_HOLD, "reject"})
        # Hard rule uses REJECT in new engine.
        from apps.core.risk.constants import DECISION_REJECT

        self.assertEqual(decision.decision, DECISION_REJECT)

    def test_create_over_limit_soft_holds_not_blocked(self):
        """Hidden limits must not raise at create — settle freezes as fulfilling."""
        from apps.core.exceptions import ClientError
        from apps.core.risk.constants import DECISION_HOLD
        from apps.core.risk.gates import after_buy_order_paid, enforce_create_buy_order

        # Probation max_order 400k — 600k must soft-HOLD create, not 403.
        decision = enforce_create_buy_order(
            user=self.user,
            amount_fiat=Decimal("600000"),
            fiat_currency="UZS",
        )
        self.assertEqual(decision.decision, DECISION_HOLD)

        order = BuyOrder.objects.create(
            user=self.user,
            asset=self.asset,
            number=94099,
            status=BuyOrder.STATUS_PAID,
            amount_crypto=Decimal("50"),
            recipient="mduser",
            destination_address="mduser",
            fiat_currency="UZS",
            amount_fiat=Decimal("600000"),
            amount_usdt_cost=Decimal("1"),
            amount_usdt_charged=Decimal("1.2"),
            margin_percent=3,
            idempotency_key="md-soft-hold-1",
            metadata={"risk_hold_inherited": True},
        )
        with patch("apps.core.tasks.fulfill_buy_order.delay") as fulfill:
            with patch("apps.core.ops_alerts.enqueue_order_frozen_alert"):
                result = after_buy_order_paid(order)
        self.assertTrue(result.get("frozen"))
        fulfill.assert_not_called()
        order.refresh_from_db()
        self.assertEqual(order.status, BuyOrder.STATUS_FROZEN)
        data = serialize_order(order)
        self.assertEqual(data["status"], BuyOrder.STATUS_FULFILLING)
        self.assertTrue(data.get("risk_review"))

    def test_already_restricted_blocks_create_at_start(self):
        from apps.core.exceptions import ClientError
        from apps.core.risk.freeze import activate_account_risk_hold
        from apps.core.risk.gates import enforce_create_buy_order, enforce_create_topup

        with patch("apps.core.ops_alerts.enqueue_risk_review_alert"):
            activate_account_risk_hold(self.user, code="RISK_HOLD", reason="prior")
        with self.assertRaises(ClientError) as ctx:
            enforce_create_buy_order(user=self.user, amount_fiat=Decimal("10000"))
        self.assertEqual(ctx.exception.code, "RISK_REVIEW")
        with self.assertRaises(ClientError) as ctx2:
            enforce_create_topup(user=self.user, amount_fiat=Decimal("10000"))
        self.assertEqual(ctx2.exception.code, "RISK_REVIEW")

    def test_hard_block_still_user_blocked(self):
        from apps.core.exceptions import ClientError
        from apps.core.risk.gates import enforce_create_buy_order

        self.user.is_blocked = True
        self.user.save(update_fields=["is_blocked"])
        with self.assertRaises(ClientError) as ctx:
            enforce_create_buy_order(user=self.user, amount_fiat=Decimal("10000"))
        self.assertEqual(ctx.exception.code, "USER_BLOCKED")
