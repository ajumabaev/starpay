"""Risk engine: profile persistence + multi-dimensional decisioning."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from django.db import transaction
from django.utils import timezone

from ..models import BuyOrder, CryptoOperation, Payment, RiskAssessment, User, UserRiskProfile
from .constants import (
    DECISION_ALLOW,
    DECISION_DELAY,
    DECISION_HOLD,
    DECISION_REJECT,
    LEVEL_BLOCKED,
)
from .decision import decide as decision_engine_decide
from .features import get_user_risk_features, invalidate_user_risk_features
from .modules import composite_from_modules, run_all_modules, soften_level
from .scoring import level_from_score

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Decision:
    decision: str  # allow | delay | hold | reject
    risk_score: int
    risk_level: str
    factors: list[dict]
    reason: str = ""
    assessment_id: str | None = None
    reason_codes: tuple[str, ...] = ()
    limit_stage: str = ""
    arm_account_hold: bool = False


def get_or_create_risk_profile(user: User) -> UserRiskProfile:
    profile, _ = UserRiskProfile.objects.get_or_create(
        user=user,
        defaults={
            "first_seen_at": getattr(user, "date_joined", None) or timezone.now(),
        },
    )
    return profile


def _sanitize_fingerprint(fingerprint: dict | None) -> dict:
    """Never persist PAN / initData secrets into RiskAssessment."""
    raw = dict(fingerprint or {})
    blocked = {
        "card_number",
        "pan",
        "cvv",
        "init_data",
        "initData",
        "hash",
        "password",
        "mnemonic",
    }
    return {k: v for k, v in raw.items() if k not in blocked and not str(k).lower().endswith("_pan")}


@transaction.atomic
def refresh_user_risk(
    *,
    user: User,
    amount_uzs: Decimal | None = None,
    amount_stars: Decimal | None = None,
    kind: str = "order",
    cfg=None,
    fingerprint: dict | None = None,
    assessments: list | None = None,
    component_scores: dict[str, int] | None = None,
    total_score: int | None = None,
) -> UserRiskProfile:
    from ..services import get_or_create_app_config

    if cfg is None:
        cfg = get_or_create_app_config()

    profile = get_or_create_risk_profile(user)
    if assessments is None:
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
        total_score, component_scores = composite_from_modules(assessments)

    score = int(total_score if total_score is not None else 0)
    comps = component_scores or {}
    level = level_from_score(score)
    if profile.manual_override_level:
        level = profile.manual_override_level
    else:
        level, score = soften_level(level, score, assessments)

    profile.risk_score = score
    profile.risk_level = level
    profile.account_score = int(comps.get("account_score") or 0)
    profile.amount_score = int(comps.get("amount_score") or 0)
    profile.velocity_score = int(comps.get("velocity_score") or 0)
    profile.payment_score = int(comps.get("payment_score") or 0)
    profile.behavior_score = int(comps.get("behavior_score") or 0)
    profile.device_score = int(comps.get("device_score") or 0)
    if not profile.first_seen_at:
        profile.first_seen_at = getattr(user, "date_joined", None) or timezone.now()
    profile.save(
        update_fields=[
            "risk_score",
            "risk_level",
            "account_score",
            "amount_score",
            "velocity_score",
            "payment_score",
            "behavior_score",
            "device_score",
            "first_seen_at",
            "updated_at",
        ]
    )
    return profile


def _persist_assessment(
    *,
    user: User,
    profile: UserRiskProfile,
    decision: str,
    bd_factors: list[dict],
    score: int,
    level: str,
    reason: str,
    kind: str,
    amount_uzs: Decimal | None,
    amount_stars: Decimal | None,
    order: BuyOrder | None = None,
    payment: Payment | None = None,
    crypto_operation: CryptoOperation | None = None,
    fingerprint: dict | None = None,
    reason_codes: tuple[str, ...] | list[str] | None = None,
    features: dict | None = None,
    assessments: list | None = None,
    limit_stage: str = "",
    arm_account_hold: bool = False,
) -> RiskAssessment:
    from .constants import ENGINE_VERSION, POLICY_VERSION
    from .context import build_context_snapshot

    codes = list(reason_codes or ())
    ctx = build_context_snapshot(
        user=user,
        profile=profile,
        kind=kind,
        amount_uzs=amount_uzs,
        amount_stars=amount_stars,
        fingerprint=fingerprint,
        features=features,
        assessments=assessments if assessments is not None else bd_factors,
        payment=payment,
        order=order,
        crypto_operation=crypto_operation,
        reason_codes=codes,
        limit_stage=limit_stage,
        arm_account_hold=arm_account_hold,
        decision=decision,
    )
    return RiskAssessment.objects.create(
        user=user,
        order=order,
        payment=payment,
        crypto_operation=crypto_operation,
        kind=kind,
        decision=decision,
        risk_score=score,
        risk_level=level,
        user_risk_score=profile.risk_score,
        user_risk_level=profile.risk_level,
        factors=list(bd_factors or []),
        fingerprint=_sanitize_fingerprint(fingerprint),
        reason_codes=codes,
        context_snapshot=ctx,
        engine_version=ENGINE_VERSION,
        policy_version=POLICY_VERSION,
        limit_stage=(limit_stage or "")[:16],
        arm_account_hold=bool(arm_account_hold),
        amount_uzs=amount_uzs,
        amount_stars=amount_stars,
        reason=(reason or "")[:255],
    )


def assess_and_decide(
    *,
    user: User,
    kind: str = "order",
    amount_uzs: Decimal | None = None,
    amount_stars: Decimal | None = None,
    order: BuyOrder | None = None,
    payment: Payment | None = None,
    crypto_operation: CryptoOperation | None = None,
    fingerprint: dict | None = None,
    cfg=None,
    persist: bool = True,
) -> Decision:
    """Multi-dimensional assess → Decision Engine → allow/delay/hold/reject."""
    from ..services import get_or_create_app_config

    if cfg is None:
        cfg = get_or_create_app_config()

    if getattr(user, "is_blocked", False):
        profile = get_or_create_risk_profile(user)
        factors = [
            {
                "module": "hard_rules",
                "score": 100,
                "level": "CRITICAL",
                "confidence": 1.0,
                "reasons": ["User is blocked"],
                "signals": {},
            }
        ]
        assessment = None
        if persist:
            assessment = _persist_assessment(
                user=user,
                profile=profile,
                decision=DECISION_REJECT,
                bd_factors=factors,
                score=100,
                level=LEVEL_BLOCKED,
                reason="User is blocked",
                kind=kind,
                amount_uzs=amount_uzs,
                amount_stars=amount_stars,
                order=order,
                payment=payment,
                crypto_operation=crypto_operation,
                fingerprint=fingerprint,
                reason_codes=("USER_BLOCKED",),
                arm_account_hold=True,
            )
        return Decision(
            decision=DECISION_REJECT,
            risk_score=100,
            risk_level=LEVEL_BLOCKED,
            factors=factors,
            reason="User is blocked",
            assessment_id=str(assessment.id) if assessment else None,
            reason_codes=("USER_BLOCKED",),
            limit_stage="",
            arm_account_hold=True,
        )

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
        crypto_operation=crypto_operation,
    )
    total, comps = composite_from_modules(assessments)
    profile = refresh_user_risk(
        user=user,
        amount_uzs=amount_uzs,
        amount_stars=amount_stars,
        kind=kind,
        cfg=cfg,
        fingerprint=fingerprint,
        assessments=assessments,
        component_scores=comps,
        total_score=total,
    )

    level = profile.risk_level or level_from_score(total)
    score = int(profile.risk_score)
    factors = [a.to_factor() for a in assessments]

    engine = decision_engine_decide(
        assessments=assessments,
        user=user,
        kind=kind,
        amount_uzs=amount_uzs,
        amount_stars=amount_stars,
        level=level,
        score=score,
        cfg=cfg,
        profile=profile,
        order=order,
        crypto_operation=crypto_operation,
        features=features,
    )
    decision = engine.decision
    reason = engine.reason

    assessment = None
    if persist:
        assessment = _persist_assessment(
            user=user,
            profile=profile,
            decision=decision,
            bd_factors=factors,
            score=score,
            level=level,
            reason=reason,
            kind=kind,
            amount_uzs=amount_uzs,
            amount_stars=amount_stars,
            order=order,
            payment=payment,
            crypto_operation=crypto_operation,
            fingerprint=fingerprint,
            reason_codes=engine.reason_codes,
            features=features,
            assessments=assessments,
            limit_stage=getattr(engine, "limit_stage", "") or "",
            arm_account_hold=bool(getattr(engine, "arm_account_hold", False)),
        )
        if payment is not None:
            profile.last_payment_at = timezone.now()
            profile.save(update_fields=["last_payment_at", "updated_at"])
        if assessment is not None and decision in {DECISION_HOLD, DECISION_REJECT}:
            from .events import record_risk_event

            record_risk_event(
                user=user,
                event_type="decision_hold" if decision == DECISION_HOLD else "decision_reject",
                source="risk_engine",
                code=(list(engine.reason_codes or ()) or [""])[0],
                reason=reason,
                order=order,
                crypto_operation=crypto_operation,
                assessment=assessment,
                metadata={
                    "kind": kind,
                    "reason_codes": list(engine.reason_codes or ()),
                    "limit_stage": getattr(engine, "limit_stage", "") or "",
                    "arm_account_hold": bool(getattr(engine, "arm_account_hold", False)),
                    "amount_uzs": str(amount_uzs) if amount_uzs is not None else None,
                    "amount_stars": str(amount_stars) if amount_stars is not None else None,
                },
            )

    return Decision(
        decision=decision,
        risk_score=score,
        risk_level=level,
        factors=factors,
        reason=reason,
        assessment_id=str(assessment.id) if assessment else None,
        reason_codes=engine.reason_codes,
        limit_stage=getattr(engine, "limit_stage", "") or "",
        arm_account_hold=bool(getattr(engine, "arm_account_hold", False)),
    )


def decay_risk_profiles(*, batch: int = 200) -> dict[str, int]:
    """Gently lower scores when suspicious activity stops (beat task).

    Never clears risk_hold_active / rehab_required — admin only for those.
    While rehab_required, score will not decay below REHAB_SCORE_FLOOR.
    """
    from datetime import timedelta

    from .constants import REHAB_SCORE_FLOOR

    cutoff = timezone.now() - timedelta(hours=24)
    qs = (
        UserRiskProfile.objects.filter(updated_at__lte=cutoff, risk_score__gt=0)
        .exclude(risk_level=LEVEL_BLOCKED)
        .exclude(manual_override_level__isnull=False)
        .exclude(manual_override_level="")
        .order_by("updated_at")[:batch]
    )
    updated = 0
    for profile in qs:
        floor = int(REHAB_SCORE_FLOOR) if profile.rehab_required else 0
        new_score = max(floor, int(profile.risk_score) - 5)
        if new_score == profile.risk_score:
            continue
        profile.risk_score = new_score
        if not profile.manual_override_level:
            profile.risk_level = level_from_score(new_score)
        profile.save(update_fields=["risk_score", "risk_level", "updated_at"])
        invalidate_user_risk_features(profile.user_id)
        updated += 1
    return {"updated": updated}
