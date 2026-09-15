"""Hidden risk limits: min(risk_level, trust_tier) × score factor. Always capped."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from .constants import (
    DEFAULT_LIMITS,
    FIRST_OPS_PROBATION_MAX,
    LEVEL_BLOCKED,
    LEVEL_HIGH,
    LEVEL_LOW,
    SCORE_HIGH_MAX,
    SCORE_LOW_MAX,
    SCORE_MEDIUM_MAX,
    TIER_ESTABLISHED,
    TIER_PROBATION,
    TIER_TRUSTED,
    TRUST_TIER_LIMITS,
)


def _dec(value: Any, default: Decimal) -> Decimal:
    try:
        if value is None or value == "":
            return default
        return Decimal(str(value))
    except Exception:  # noqa: BLE001
        return default


_LIMIT_KEYS = (
    "max_order_uzs",
    "max_withdraw_stars",
    "max_topup_uzs",
    "daily_volume_uzs",
    "daily_withdraw_stars",
)


def _row(base: dict) -> dict[str, Decimal | bool]:
    out: dict[str, Decimal | bool] = {
        "max_order_uzs": Decimal(base["max_order_uzs"]),
        "max_withdraw_stars": Decimal(base["max_withdraw_stars"]),
        "max_topup_uzs": Decimal(base["max_topup_uzs"]),
        "daily_volume_uzs": Decimal(base["daily_volume_uzs"]),
        "auto_fulfill": bool(base["auto_fulfill"]),
    }
    if "daily_withdraw_stars" in base:
        out["daily_withdraw_stars"] = Decimal(base["daily_withdraw_stars"])
    else:
        # Fallback: 2.5× per-tx max when older override rows omit the field.
        out["daily_withdraw_stars"] = Decimal(base["max_withdraw_stars"]) * Decimal("2.5")
    return out


def trust_tier_for(profile=None, *, settles: int | None = None) -> str:
    """Automatic trust tier from successful settles + rehab/hold flags."""
    if profile is not None and getattr(profile, "risk_hold_active", False):
        return TIER_PROBATION
    if profile is not None and getattr(profile, "rehab_required", False):
        return TIER_PROBATION
    n = settles
    if n is None:
        n = int(getattr(profile, "successful_money_settles", 0) or 0) if profile is not None else 0
    if n <= FIRST_OPS_PROBATION_MAX:
        return TIER_PROBATION
    if n < 10:
        return TIER_ESTABLISHED
    return TIER_TRUSTED


def limits_for_tier(tier: str) -> dict[str, Decimal | bool]:
    key = (tier or TIER_PROBATION).lower()
    if key not in TRUST_TIER_LIMITS:
        key = TIER_PROBATION
    return _row(dict(TRUST_TIER_LIMITS[key]))


def limits_for_level(level: str, cfg=None) -> dict[str, Decimal | bool]:
    """Return max_* and auto_fulfill for a risk level, merging AppConfig overrides."""
    key = (level or LEVEL_LOW).upper()
    if key not in DEFAULT_LIMITS:
        key = LEVEL_LOW
    base = dict(DEFAULT_LIMITS[key])
    if cfg is None:
        return _row(base)

    overrides = getattr(cfg, "risk_limits", None)
    if isinstance(overrides, dict):
        row = overrides.get(key) or overrides.get(key.lower()) or {}
        if isinstance(row, dict):
            for field in _LIMIT_KEYS:
                if field in row:
                    base[field] = _dec(row[field], Decimal(base.get(field) or 0))
            if "auto_fulfill" in row:
                base["auto_fulfill"] = bool(row["auto_fulfill"])

    hold_uzs = _dec(getattr(cfg, "risk_hold_amount_uzs", None), Decimal("0"))
    if key == LEVEL_HIGH and hold_uzs > 0:
        base["max_order_uzs"] = min(Decimal(base["max_order_uzs"]), hold_uzs)

    return _row(base)


def _min_limits(a: dict[str, Decimal | bool], b: dict[str, Decimal | bool]) -> dict[str, Decimal | bool]:
    return {
        "max_order_uzs": min(Decimal(a["max_order_uzs"]), Decimal(b["max_order_uzs"])),
        "max_withdraw_stars": min(Decimal(a["max_withdraw_stars"]), Decimal(b["max_withdraw_stars"])),
        "max_topup_uzs": min(Decimal(a["max_topup_uzs"]), Decimal(b["max_topup_uzs"])),
        "daily_volume_uzs": min(Decimal(a["daily_volume_uzs"]), Decimal(b["daily_volume_uzs"])),
        "daily_withdraw_stars": min(
            Decimal(a.get("daily_withdraw_stars") or 0),
            Decimal(b.get("daily_withdraw_stars") or 0),
        ),
        "auto_fulfill": bool(a["auto_fulfill"]) and bool(b["auto_fulfill"]),
    }


def score_limit_factor(score: int | None) -> Decimal:
    """Composite risk score shrinks effective caps (Decision Engine still final)."""
    try:
        s = int(score if score is not None else 0)
    except Exception:  # noqa: BLE001
        s = 0
    if s <= SCORE_LOW_MAX:
        return Decimal("1")
    if s <= SCORE_MEDIUM_MAX:
        return Decimal("0.7")
    if s <= SCORE_HIGH_MAX:
        return Decimal("0.35")
    return Decimal("0")


def _scale_limits(row: dict[str, Decimal | bool], factor: Decimal) -> dict[str, Decimal | bool]:
    if factor >= 1:
        return row
    out = dict(row)
    for key in _LIMIT_KEYS:
        if key not in out:
            continue
        out[key] = (Decimal(out[key]) * factor).quantize(Decimal("1"))
    # auto_fulfill unchanged here; HIGH/BLOCKED already false.
    return out


def _apply_personal_factor(row: dict[str, Decimal | bool], factor: Decimal) -> dict[str, Decimal | bool]:
    """Scale numeric caps by personal bonus×penalty (1.0 = unchanged)."""
    if factor == 1:
        return row
    out = dict(row)
    for key in _LIMIT_KEYS:
        if key not in out:
            continue
        out[key] = (Decimal(out[key]) * factor).quantize(Decimal("1"))
    return out


def effective_limits(
    *,
    level: str,
    profile=None,
    cfg=None,
    settles: int | None = None,
    score: int | None = None,
) -> dict[str, Decimal | bool]:
    """Always-on caps: min(risk-level, trust-tier) × score × personal factor."""
    from .personal import personal_limit_factor

    level_caps = limits_for_level(level, cfg)
    tier = trust_tier_for(profile, settles=settles)
    tier_caps = limits_for_tier(tier)
    out = _min_limits(level_caps, tier_caps)
    resolved_score = score
    if resolved_score is None and profile is not None:
        resolved_score = int(getattr(profile, "risk_score", 0) or 0)
    factor = score_limit_factor(resolved_score)
    out = _scale_limits(out, factor)
    personal = personal_limit_factor(profile)
    out = _apply_personal_factor(out, personal)
    out["trust_tier"] = tier  # type: ignore[assignment]
    out["score_factor"] = factor  # type: ignore[assignment]
    out["personal_factor"] = personal  # type: ignore[assignment]
    return out


def level_allows_auto_fulfill(level: str, cfg=None, *, profile=None, score: int | None = None) -> bool:
    if profile is not None or score is not None:
        return bool(
            effective_limits(level=level, profile=profile, cfg=cfg, score=score).get("auto_fulfill")
        )
    return bool(limits_for_level(level, cfg).get("auto_fulfill"))
