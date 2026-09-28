"""Per-user adaptive ceilings: bonus grows on clean, penalty shrinks on risk."""

from __future__ import annotations

import logging
from decimal import Decimal

from django.core.cache import cache
from django.utils import timezone

from .constants import (
    LIMIT_BONUS_BP_MAX,
    LIMIT_BONUS_BP_MIN,
    LIMIT_BONUS_STEP_BP,
    LIMIT_BP_UNIT,
    LIMIT_PENALTY_BP_MAX,
    LIMIT_PENALTY_BP_MIN,
    LIMIT_PENALTY_EMERGENCY_BP,
    LIMIT_PENALTY_RECOVER_STEP_BP,
    LIMIT_PENALTY_STEP_BP,
)

logger = logging.getLogger(__name__)


def _clamp_bp(value: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, int(value)))


def personal_limit_factor(profile) -> Decimal:
    """bonus_bp/10000 * penalty_bp/10000. Neutral profile → 1.0."""
    if profile is None:
        return Decimal("1")
    bonus = int(getattr(profile, "limit_bonus_bp", LIMIT_BP_UNIT) or LIMIT_BP_UNIT)
    penalty = int(getattr(profile, "limit_penalty_bp", LIMIT_BP_UNIT) or LIMIT_BP_UNIT)
    bonus = _clamp_bp(bonus, LIMIT_BONUS_BP_MIN, LIMIT_BONUS_BP_MAX)
    penalty = _clamp_bp(penalty, LIMIT_PENALTY_BP_MIN, LIMIT_PENALTY_BP_MAX)
    return (Decimal(bonus) * Decimal(penalty)) / Decimal(LIMIT_BP_UNIT * LIMIT_BP_UNIT)


def _day_key() -> str:
    return timezone.localdate().isoformat()


def note_clean_settle_limit_bump(profile) -> bool:
    """+1% bonus at most once per local day when settle is clean. Returns True if changed."""
    if profile is None:
        return False
    user_id = getattr(profile, "user_id", None) or getattr(getattr(profile, "user", None), "id", None)
    if not user_id:
        return False
    if getattr(profile, "risk_hold_active", False):
        return False
    key = f"risk:limit_bump:{int(user_id)}:{_day_key()}"
    try:
        if not cache.add(key, "1", timeout=86400):
            return False
    except Exception:  # noqa: BLE001
        # If cache fails, still allow one bump via last_limit_adjust_on date.
        today = timezone.localdate()
        last = getattr(profile, "last_limit_adjust_on", None)
        if last == today:
            return False

    bonus = int(getattr(profile, "limit_bonus_bp", LIMIT_BP_UNIT) or LIMIT_BP_UNIT)
    new_bonus = _clamp_bp(bonus + LIMIT_BONUS_STEP_BP, LIMIT_BONUS_BP_MIN, LIMIT_BONUS_BP_MAX)
    # Penalties heal on clean days too — otherwise one old hold shrinks limits forever.
    penalty = int(getattr(profile, "limit_penalty_bp", LIMIT_BP_UNIT) or LIMIT_BP_UNIT)
    new_penalty = _clamp_bp(penalty + LIMIT_PENALTY_RECOVER_STEP_BP, LIMIT_PENALTY_BP_MIN, LIMIT_PENALTY_BP_MAX)
    if new_bonus == bonus and new_penalty == penalty:
        return False
    profile.limit_bonus_bp = new_bonus
    profile.limit_penalty_bp = new_penalty
    profile.last_limit_adjust_on = timezone.localdate()
    try:
        profile.save(
            update_fields=["limit_bonus_bp", "limit_penalty_bp", "last_limit_adjust_on", "updated_at"]
        )
    except Exception:  # noqa: BLE001
        logger.exception("limit_bonus_bump_failed user=%s", user_id)
        return False
    return True


def note_hard_limit_penalty(profile) -> bool:
    """Shrink personal ceilings after a hard (transaction) limit freeze."""
    if profile is None:
        return False
    penalty = int(getattr(profile, "limit_penalty_bp", LIMIT_BP_UNIT) or LIMIT_BP_UNIT)
    new_penalty = _clamp_bp(penalty - LIMIT_PENALTY_STEP_BP, LIMIT_PENALTY_BP_MIN, LIMIT_PENALTY_BP_MAX)
    if new_penalty == penalty:
        return False
    profile.limit_penalty_bp = new_penalty
    profile.last_limit_adjust_on = timezone.localdate()
    try:
        profile.save(update_fields=["limit_penalty_bp", "last_limit_adjust_on", "updated_at"])
    except Exception:  # noqa: BLE001
        logger.exception("limit_hard_penalty_failed profile=%s", getattr(profile, "pk", None))
        return False
    return True


def note_emergency_limit_penalty(profile) -> bool:
    """Strong shrink when account emergency hold arms."""
    if profile is None:
        return False
    profile.limit_penalty_bp = LIMIT_PENALTY_EMERGENCY_BP
    # Pull bonus toward neutral — do not wipe below unit.
    bonus = int(getattr(profile, "limit_bonus_bp", LIMIT_BP_UNIT) or LIMIT_BP_UNIT)
    profile.limit_bonus_bp = min(bonus, LIMIT_BP_UNIT)
    profile.last_limit_adjust_on = timezone.localdate()
    try:
        profile.save(
            update_fields=[
                "limit_penalty_bp",
                "limit_bonus_bp",
                "last_limit_adjust_on",
                "updated_at",
            ]
        )
    except Exception:  # noqa: BLE001
        logger.exception("limit_emergency_penalty_failed profile=%s", getattr(profile, "pk", None))
        return False
    return True
