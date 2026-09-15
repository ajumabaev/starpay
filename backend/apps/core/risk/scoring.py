"""Legacy composite scoring helpers — delegates to multi-dimensional modules."""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from ..models import User
from .constants import (
    LEVEL_BLOCKED,
    LEVEL_HIGH,
    LEVEL_LOW,
    LEVEL_MEDIUM,
    SCORE_HIGH_MAX,
    SCORE_LOW_MAX,
    SCORE_MEDIUM_MAX,
)
from .modules import composite_from_modules, run_all_modules


@dataclass
class ScoreBreakdown:
    total: int = 0
    account_score: int = 0
    amount_score: int = 0
    velocity_score: int = 0
    payment_score: int = 0
    behavior_score: int = 0
    device_score: int = 0
    factors: list[dict] = field(default_factory=list)

    def clamp(self) -> "ScoreBreakdown":
        self.total = max(0, min(100, int(self.total)))
        self.account_score = max(0, min(100, int(self.account_score)))
        self.amount_score = max(0, min(100, int(self.amount_score)))
        self.velocity_score = max(0, min(100, int(self.velocity_score)))
        self.payment_score = max(0, min(100, int(self.payment_score)))
        self.behavior_score = max(0, min(100, int(self.behavior_score)))
        self.device_score = max(0, min(100, int(self.device_score)))
        return self


def level_from_score(score: int) -> str:
    s = max(0, min(100, int(score)))
    if s <= SCORE_LOW_MAX:
        return LEVEL_LOW
    if s <= SCORE_MEDIUM_MAX:
        return LEVEL_MEDIUM
    if s <= SCORE_HIGH_MAX:
        return LEVEL_HIGH
    return LEVEL_BLOCKED


def score_user_and_amount(
    *,
    user: User,
    amount_uzs: Decimal | None = None,
    amount_stars: Decimal | None = None,
    kind: str = "order",
    cfg=None,
    fingerprint: dict | None = None,
) -> ScoreBreakdown:
    """Compute composite risk score via independent module evaluators."""
    from .engine import get_or_create_risk_profile
    from .features import get_user_risk_features

    profile = get_or_create_risk_profile(user)
    features = get_user_risk_features(user)
    assessments = run_all_modules(
        user=user,
        kind=kind,
        amount_uzs=amount_uzs,
        amount_stars=amount_stars,
        cfg=cfg,
        fingerprint=fingerprint,
        profile=profile,
        features=features,
    )
    total, comps = composite_from_modules(assessments)
    bd = ScoreBreakdown(
        total=total,
        account_score=comps["account_score"],
        amount_score=comps["amount_score"],
        velocity_score=comps["velocity_score"],
        payment_score=comps["payment_score"],
        behavior_score=comps["behavior_score"],
        device_score=comps["device_score"],
        factors=[a.to_factor() for a in assessments],
    )
    return bd.clamp()
