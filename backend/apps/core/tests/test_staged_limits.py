"""Staged limit ladder unit tests (no DB)."""

from __future__ import annotations

from decimal import Decimal

from django.test import SimpleTestCase

from apps.core.risk.stages import amount_stage, should_arm_account_hold, usage_stage, worse_stage
from apps.core.risk.constants import (
    STAGE_CLEAR,
    STAGE_EMERGENCY,
    STAGE_HARD,
    STAGE_SOFT,
    STAGE_THROTTLE,
)


class StagedLimitsTests(SimpleTestCase):
    def test_usage_ladder(self):
        cap = Decimal("1000000")
        self.assertEqual(usage_stage(used=0, amount=100000, cap=cap), STAGE_CLEAR)
        self.assertEqual(usage_stage(used=400000, amount=200000, cap=cap), STAGE_SOFT)
        self.assertEqual(usage_stage(used=700000, amount=100000, cap=cap), STAGE_THROTTLE)
        self.assertEqual(usage_stage(used=950000, amount=100000, cap=cap), STAGE_HARD)
        self.assertEqual(usage_stage(used=1200000, amount=100000, cap=cap), STAGE_EMERGENCY)

    def test_reserved_does_not_double_add(self):
        cap = Decimal("800000")
        self.assertEqual(
            usage_stage(used=700000, amount=100000, cap=cap, reserved=True),
            STAGE_THROTTLE,
        )

    def test_amount_stage(self):
        self.assertEqual(amount_stage(amount=100000, cap=400000), STAGE_CLEAR)
        self.assertEqual(amount_stage(amount=250000, cap=400000), STAGE_SOFT)
        self.assertEqual(amount_stage(amount=500000, cap=400000), STAGE_HARD)

    def test_account_arm_codes(self):
        self.assertFalse(should_arm_account_hold(("LIMIT_HARD", "VELOCITY_PAYMENTS_5M")))
        self.assertTrue(should_arm_account_hold(("LIMIT_EMERGENCY",)))
        self.assertTrue(should_arm_account_hold(("MULTI_HIGH",)))

    def test_worse_stage(self):
        self.assertEqual(worse_stage(STAGE_SOFT, STAGE_HARD), STAGE_HARD)
        self.assertEqual(worse_stage(STAGE_EMERGENCY, STAGE_HARD), STAGE_EMERGENCY)
