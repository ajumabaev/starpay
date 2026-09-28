"""Ordinary users must not be frozen by rehab leftovers + a rotated IP."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.core.models import RiskEvent, User, UserRiskProfile
from apps.core.risk.constants import (
    DECISION_ALLOW,
    DECISION_HOLD,
    LEVEL_HIGH,
    LEVEL_MEDIUM,
    MODULE_HIGH,
    MODULE_MEDIUM,
)
from apps.core.risk.engine import assess_and_decide, get_or_create_risk_profile
from apps.core.risk.freeze import activate_account_risk_hold, clear_account_risk_hold, reset_risk_profile
from apps.core.risk.modules import ModuleAssessment, soften_level
from apps.core.risk.personal import note_clean_settle_limit_bump
from apps.core.services import get_or_create_app_config


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
class RiskFalsePositiveTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(username="tg_fp", telegram_id=960001)
        self.user.date_joined = timezone.now() - timedelta(days=60)
        self.user.save(update_fields=["date_joined"])
        cfg = get_or_create_app_config()
        cfg.risk_engine_enabled = True
        cfg.save()

    def _rehab_profile(self) -> UserRiskProfile:
        """State of tg_8275294943: hold cleared by admin, 7/10 settles, −50% penalty."""
        with patch("apps.core.ops_alerts.enqueue_risk_review_alert"):
            activate_account_risk_hold(self.user, code="RISK_HOLD", reason="old hold")
        profile = get_or_create_risk_profile(self.user)
        profile.successful_money_settles = 7
        profile.save(update_fields=["successful_money_settles"])
        clear_account_risk_hold(self.user, reason="Cleared by admin from user page")
        profile.refresh_from_db()
        self.assertTrue(profile.rehab_required)
        self.assertEqual(profile.limit_penalty_bp, 5000)
        return profile

    def test_rehab_plus_new_ip_small_order_is_not_held(self):
        self._rehab_profile()
        decision = assess_and_decide(
            user=self.user,
            kind="order",
            amount_uzs=Decimal("60000"),
            fingerprint={"new_ip": True, "client_ip": "51.159.222.34"},
        )
        self.assertNotEqual(decision.risk_level, LEVEL_HIGH)
        self.assertLess(decision.risk_score, 60)
        self.assertNotIn("LEVEL_NO_AUTOFULFILL", decision.reason_codes)
        self.assertEqual(decision.decision, DECISION_ALLOW)

    def test_rehab_counted_once(self):
        self._rehab_profile()
        decision = assess_and_decide(user=self.user, kind="order", amount_uzs=Decimal("10000"))
        account = next(f for f in decision.factors if f["module"] == "account")
        self.assertNotIn("Trust rehab after prior risk hold", account["reasons"])
        rehab = next(f for f in decision.factors if f["module"] == "trust_rehab")
        self.assertEqual(rehab["score"], 55)

    def test_soften_level_only_without_high_module(self):
        mild = [ModuleAssessment(module="account", score=45, level=MODULE_MEDIUM)]
        self.assertEqual(soften_level(LEVEL_HIGH, 68, mild), (LEVEL_MEDIUM, 59))
        strong = mild + [ModuleAssessment(module="velocity", score=70, level=MODULE_HIGH)]
        self.assertEqual(soften_level(LEVEL_HIGH, 68, strong), (LEVEL_HIGH, 68))
        self.assertEqual(soften_level(LEVEL_HIGH, 68, mild, manual_override=True), (LEVEL_HIGH, 68))

    def test_manual_high_override_still_holds(self):
        profile = get_or_create_risk_profile(self.user)
        profile.manual_override_level = LEVEL_HIGH
        profile.save(update_fields=["manual_override_level"])
        decision = assess_and_decide(user=self.user, kind="order", amount_uzs=Decimal("10000"))
        self.assertEqual(decision.decision, DECISION_HOLD)
        self.assertIn("LEVEL_NO_AUTOFULFILL", decision.reason_codes)

    def test_penalty_recovers_on_clean_settle(self):
        profile = self._rehab_profile()
        self.assertTrue(note_clean_settle_limit_bump(profile))
        profile.refresh_from_db()
        self.assertEqual(profile.limit_penalty_bp, 6000)

    def test_reset_risk_profile(self):
        self._rehab_profile()
        reset_risk_profile(self.user, reason="false positive")
        profile = UserRiskProfile.objects.get(user=self.user)
        self.assertFalse(profile.risk_hold_active)
        self.assertFalse(profile.rehab_required)
        self.assertEqual(profile.limit_penalty_bp, 10000)
        self.assertEqual((profile.risk_score, profile.risk_level), (0, "LOW"))
        event = RiskEvent.objects.get(user=self.user, event_type=RiskEvent.TYPE_RISK_RESET)
        self.assertTrue(event.metadata["rehab_required"])
        self.assertEqual(event.metadata["limit_penalty_bp"], 5000)
