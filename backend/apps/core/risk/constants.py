"""Risk levels, decisions, trust tiers, and default thresholds (UZB-oriented)."""

from __future__ import annotations

from decimal import Decimal

LEVEL_LOW = "LOW"
LEVEL_MEDIUM = "MEDIUM"
LEVEL_HIGH = "HIGH"
LEVEL_BLOCKED = "BLOCKED"

LEVEL_CHOICES = (
    (LEVEL_LOW, "Low"),
    (LEVEL_MEDIUM, "Medium"),
    (LEVEL_HIGH, "High"),
    (LEVEL_BLOCKED, "Blocked"),
)

# Per-module levels (Decision Engine). Distinct from profile LEVEL_*.
MODULE_CLEAR = "CLEAR"
MODULE_LOW = "LOW"
MODULE_MEDIUM = "MEDIUM"
MODULE_HIGH = "HIGH"
MODULE_CRITICAL = "CRITICAL"

DECISION_ALLOW = "allow"
DECISION_DELAY = "delay"
DECISION_HOLD = "hold"
DECISION_REJECT = "reject"

# Score → level bands (inclusive upper bound style).
SCORE_LOW_MAX = 29
SCORE_MEDIUM_MAX = 59
SCORE_HIGH_MAX = 89
# 90+ → BLOCKED

# Emergency / default hidden limits (UZS / Stars). Overridable via AppConfig.
# ~11765 UZS/USD (CBU Sep 2026). Hold ~$34.
DEFAULT_HOLD_AMOUNT_UZS = Decimal("400000")
DEFAULT_NEW_ACCOUNT_HOURS = 24
REHAB_SETTLES_REQUIRED = 3
REHAB_SCORE_FLOOR = 40
FIRST_OPS_PROBATION_MAX = 2

# Hard velocity — spam of LARGE tickets only (not retail micro-buys).
# Count-based HOLDs apply only when the current op is >= VELOCITY_LARGE_MIN_UZS.
VELOCITY_LARGE_MIN_UZS = Decimal("400000")  # ~$34 — same band as DEFAULT_HOLD_AMOUNT
VELOCITY_PAYMENTS_5M_HOLD = 3
VELOCITY_PAYMENTS_1H_HOLD = 6
VELOCITY_ORDERS_24H_HOLD = 8
VELOCITY_WITHDRAWS_24H_HOLD = 3
VELOCITY_AMOUNT_1H_HOLD_UZS = Decimal("2000000")
VELOCITY_LARGE_WITHDRAW_STARS = Decimal("2000")

# Automatic trust tiers (no per-user manual config).
TIER_PROBATION = "probation"
TIER_ESTABLISHED = "established"
TIER_TRUSTED = "trusted"

# UZB retail caps (~$34 / $68 / $127 / $300 / $425 / $680).
TRUST_TIER_LIMITS: dict[str, dict[str, Decimal | int | bool]] = {
    TIER_PROBATION: {
        "max_order_uzs": Decimal("400000"),
        "max_withdraw_stars": Decimal("2000"),
        "max_topup_uzs": Decimal("400000"),
        "daily_volume_uzs": Decimal("800000"),
        "daily_withdraw_stars": Decimal("5000"),
        "auto_fulfill": True,
    },
    TIER_ESTABLISHED: {
        "max_order_uzs": Decimal("1500000"),
        "max_withdraw_stars": Decimal("15000"),
        "max_topup_uzs": Decimal("1000000"),
        "daily_volume_uzs": Decimal("3500000"),
        "daily_withdraw_stars": Decimal("40000"),
        "auto_fulfill": True,
    },
    TIER_TRUSTED: {
        # Trusted still capped — never unlimited.
        "max_order_uzs": Decimal("5000000"),
        "max_withdraw_stars": Decimal("80000"),
        "max_topup_uzs": Decimal("3000000"),
        "daily_volume_uzs": Decimal("8000000"),
        "daily_withdraw_stars": Decimal("150000"),
        "auto_fulfill": True,
    },
}

# Risk-level caps (combined with trust tier via min()). Aligned so LOW does not
# inflate above trusted tier caps.
DEFAULT_LIMITS: dict[str, dict[str, Decimal | int | bool]] = {
    LEVEL_LOW: {
        "max_order_uzs": Decimal("5000000"),
        "max_withdraw_stars": Decimal("80000"),
        "max_topup_uzs": Decimal("3000000"),
        "daily_volume_uzs": Decimal("8000000"),
        "daily_withdraw_stars": Decimal("150000"),
        "auto_fulfill": True,
    },
    LEVEL_MEDIUM: {
        "max_order_uzs": Decimal("1500000"),
        "max_withdraw_stars": Decimal("15000"),
        "max_topup_uzs": Decimal("1000000"),
        "daily_volume_uzs": Decimal("3500000"),
        "daily_withdraw_stars": Decimal("40000"),
        "auto_fulfill": True,
    },
    LEVEL_HIGH: {
        "max_order_uzs": Decimal("400000"),
        "max_withdraw_stars": Decimal("0"),
        "max_topup_uzs": Decimal("0"),
        "daily_volume_uzs": Decimal("800000"),
        "daily_withdraw_stars": Decimal("0"),
        "auto_fulfill": False,
    },
    LEVEL_BLOCKED: {
        "max_order_uzs": Decimal("0"),
        "max_withdraw_stars": Decimal("0"),
        "max_topup_uzs": Decimal("0"),
        "daily_volume_uzs": Decimal("0"),
        "daily_withdraw_stars": Decimal("0"),
        "auto_fulfill": False,
    },
}

FREEZE_CODE_RISK_HOLD = "RISK_HOLD"
FREEZE_CODE_USER_BLOCKED = "USER_BLOCKED"
FREEZE_CODE_ADMIN = "ADMIN_FREEZE"
FREEZE_CODE_BALANCE_FROZEN = "REWARD_BALANCE_FROZEN"
FREEZE_CODE_NEW_ACCOUNT = "NEW_ACCOUNT_HOLD"
FREEZE_CODE_AMOUNT_HOLD = "AMOUNT_HOLD"

# Immutable assessment provenance.
ENGINE_VERSION = "1.6.0"
POLICY_VERSION = "uzb_staged_v1"

# Staged daily/order limits (fractions of the user's personal ceiling).
STAGE_CLEAR = "clear"
STAGE_SOFT = "soft"
STAGE_THROTTLE = "throttle"
STAGE_HARD = "hard"
STAGE_EMERGENCY = "emergency"

STAGE_SOFT_RATIO = Decimal("0.50")
STAGE_THROTTLE_RATIO = Decimal("0.75")
STAGE_HARD_RATIO = Decimal("1.00")
STAGE_EMERGENCY_RATIO = Decimal("1.25")

# Personal ceiling bonus/penalty in basis points (10000 = 1.0).
LIMIT_BP_UNIT = 10000
LIMIT_BONUS_BP_MIN = 8000
LIMIT_BONUS_BP_MAX = 14000
LIMIT_PENALTY_BP_MIN = 5000
LIMIT_PENALTY_BP_MAX = 10000
LIMIT_BONUS_STEP_BP = 100  # +1% on clean settle (capped once/day)
LIMIT_PENALTY_STEP_BP = 500  # -5% on hard transaction freeze
LIMIT_PENALTY_EMERGENCY_BP = 5000
LIMIT_PENALTY_RECOVER_STEP_BP = 1000  # +10% back per clean-settle day (≤5 days from emergency)

# Reason codes that arm sticky account hold (block subsequent money creates).
# Ordinary limit/velocity HOLDs are transaction-scoped only.
ACCOUNT_ARM_CODES = frozenset(
    {
        "ACCOUNT_RISK_HOLD",
        "MODULE_CRITICAL",
        "MULTI_HIGH",
        "ACCOUNT_PAYMENT_HIGH",
        "USER_BLOCKED",
        "LEVEL_BLOCKED",
        "SCORE_BLOCKED",
        "LIMIT_EMERGENCY",
    }
)
