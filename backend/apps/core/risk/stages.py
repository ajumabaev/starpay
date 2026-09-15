"""Staged limit ladder: soft → throttle → hard (current op) → emergency (account)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .constants import (
    ACCOUNT_ARM_CODES,
    STAGE_CLEAR,
    STAGE_EMERGENCY,
    STAGE_EMERGENCY_RATIO,
    STAGE_HARD,
    STAGE_HARD_RATIO,
    STAGE_SOFT,
    STAGE_SOFT_RATIO,
    STAGE_THROTTLE,
    STAGE_THROTTLE_RATIO,
)


def _dec(value: Any, default: Decimal = Decimal("0")) -> Decimal:
    try:
        if value is None or value == "":
            return default
        return Decimal(str(value))
    except Exception:  # noqa: BLE001
        return default


def usage_stage(
    *,
    used: Decimal | Any,
    amount: Decimal | Any,
    cap: Decimal | Any,
    reserved: bool = False,
) -> str:
    """Map projected usage against a personal ceiling into a stage."""
    cap_d = _dec(cap)
    if cap_d <= 0:
        return STAGE_HARD
    used_d = _dec(used)
    amount_d = _dec(amount)
    projected = used_d if reserved else (used_d + amount_d)
    if projected <= 0:
        return STAGE_CLEAR
    ratio = projected / cap_d
    if ratio <= STAGE_SOFT_RATIO:
        return STAGE_CLEAR
    if ratio <= STAGE_THROTTLE_RATIO:
        return STAGE_SOFT
    if ratio <= STAGE_HARD_RATIO:
        return STAGE_THROTTLE
    if ratio <= STAGE_EMERGENCY_RATIO:
        return STAGE_HARD
    return STAGE_EMERGENCY


def amount_stage(*, amount: Decimal | Any, cap: Decimal | Any) -> str:
    """Single-shot amount vs per-tx ceiling (order/topup/withdraw)."""
    cap_d = _dec(cap)
    amount_d = _dec(amount)
    if cap_d <= 0:
        return STAGE_HARD
    if amount_d <= 0:
        return STAGE_CLEAR
    ratio = amount_d / cap_d
    if ratio <= STAGE_SOFT_RATIO:
        return STAGE_CLEAR
    if ratio <= STAGE_THROTTLE_RATIO:
        return STAGE_SOFT
    if ratio <= STAGE_HARD_RATIO:
        return STAGE_THROTTLE
    if ratio <= STAGE_EMERGENCY_RATIO:
        return STAGE_HARD
    return STAGE_EMERGENCY


def worse_stage(a: str, b: str) -> str:
    rank = {
        STAGE_CLEAR: 0,
        STAGE_SOFT: 1,
        STAGE_THROTTLE: 2,
        STAGE_HARD: 3,
        STAGE_EMERGENCY: 4,
    }
    return a if rank.get(a, 0) >= rank.get(b, 0) else b


def should_arm_account_hold(reason_codes: tuple[str, ...] | list[str] | None) -> bool:
    codes = set(reason_codes or ())
    return bool(codes & ACCOUNT_ARM_CODES)
