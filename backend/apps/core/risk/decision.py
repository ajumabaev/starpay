"""Decision Engine: hard rules + staged limits → allow/delay/hold/reject."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from django.utils import timezone

from .constants import (
    DECISION_ALLOW,
    DECISION_DELAY,
    DECISION_HOLD,
    DECISION_REJECT,
    FIRST_OPS_PROBATION_MAX,
    LEVEL_BLOCKED,
    LEVEL_HIGH,
    MODULE_CLEAR,
    MODULE_CRITICAL,
    MODULE_HIGH,
    MODULE_LOW,
    MODULE_MEDIUM,
    STAGE_CLEAR,
    STAGE_EMERGENCY,
    STAGE_HARD,
    STAGE_SOFT,
    STAGE_THROTTLE,
    TIER_ESTABLISHED,
    TIER_PROBATION,
    VELOCITY_AMOUNT_1H_HOLD_UZS,
    VELOCITY_LARGE_MIN_UZS,
    VELOCITY_LARGE_WITHDRAW_STARS,
    VELOCITY_ORDERS_24H_HOLD,
    VELOCITY_PAYMENTS_1H_HOLD,
    VELOCITY_PAYMENTS_5M_HOLD,
    VELOCITY_WITHDRAWS_24H_HOLD,
)
from .limits import effective_limits, trust_tier_for
from .modules import ModuleAssessment, _cfg_hold_uzs, _cfg_new_hours, soften_level
from .stages import amount_stage, should_arm_account_hold, usage_stage, worse_stage


_LEVEL_RANK = {
    MODULE_CLEAR: 0,
    MODULE_LOW: 1,
    MODULE_MEDIUM: 2,
    MODULE_HIGH: 3,
    MODULE_CRITICAL: 4,
}


@dataclass(frozen=True)
class EngineDecision:
    decision: str
    reason: str
    reason_codes: tuple[str, ...] = ()
    limit_stage: str = STAGE_CLEAR
    arm_account_hold: bool = False


def _rank(level: str) -> int:
    return _LEVEL_RANK.get((level or MODULE_CLEAR).upper(), 0)


def _by_module(assessments: list[ModuleAssessment]) -> dict[str, ModuleAssessment]:
    return {a.module: a for a in assessments}


def _velocity_signals(assessments: list[ModuleAssessment], features: dict[str, Any]) -> dict[str, Any]:
    by = _by_module(assessments)
    vel = by.get("velocity")
    signals = dict(vel.signals) if vel and isinstance(vel.signals, dict) else {}
    raw = features.get("velocity") if isinstance(features.get("velocity"), dict) else {}
    for key in (
        "payments_5m",
        "payments_1h",
        "payments_24h",
        "large_payments_5m",
        "large_payments_1h",
        "large_payments_24h",
        "orders_24h",
        "large_orders_24h",
        "withdraws_24h",
        "large_withdraws_24h",
        "amount_uzs_1h",
        "amount_uzs_5m",
        "amount_uzs_24h",
        "large_amount_uzs_1h",
        "large_amount_uzs_5m",
        "large_amount_uzs_24h",
    ):
        if key not in signals and key in raw:
            signals[key] = raw[key]
    return signals


def _with_arm(decision: EngineDecision) -> EngineDecision:
    arm = should_arm_account_hold(decision.reason_codes) or decision.arm_account_hold
    if arm == decision.arm_account_hold:
        return decision
    return EngineDecision(
        decision=decision.decision,
        reason=decision.reason,
        reason_codes=decision.reason_codes,
        limit_stage=decision.limit_stage,
        arm_account_hold=arm,
    )


def _stage_decision(stage: str, *, kind: str) -> EngineDecision | None:
    """Map limit stage → decision. Soft/throttle never arm account."""
    if stage == STAGE_CLEAR:
        return None
    if stage == STAGE_SOFT:
        return EngineDecision(
            DECISION_DELAY,
            "Approaching personal daily limit — elevated scrutiny",
            ("LIMIT_SOFT",),
            limit_stage=STAGE_SOFT,
            arm_account_hold=False,
        )
    if stage == STAGE_THROTTLE:
        return EngineDecision(
            DECISION_DELAY,
            "Throttle band of personal limit — slow path",
            ("LIMIT_THROTTLE",),
            limit_stage=STAGE_THROTTLE,
            arm_account_hold=False,
        )
    if stage == STAGE_HARD:
        return EngineDecision(
            DECISION_HOLD,
            "Hard personal limit — this operation held",
            ("LIMIT_HARD",),
            limit_stage=STAGE_HARD,
            arm_account_hold=False,
        )
    # EMERGENCY — only this stage arms account (blocks subsequent money ops).
    return EngineDecision(
        DECISION_HOLD,
        "Emergency limit — account money ops restricted",
        ("LIMIT_EMERGENCY",),
        limit_stage=STAGE_EMERGENCY,
        arm_account_hold=True,
    )


def decide(
    *,
    assessments: list[ModuleAssessment],
    user,
    kind: str,
    amount_uzs: Decimal | None,
    amount_stars: Decimal | None,
    level: str,
    score: int,
    cfg=None,
    profile=None,
    order=None,
    crypto_operation=None,
    features: dict[str, Any] | None = None,
) -> EngineDecision:
    """Map module assessments + staged personal limits into an operational decision."""
    if getattr(user, "is_blocked", False):
        return _with_arm(
            EngineDecision(DECISION_REJECT, "User is blocked", ("USER_BLOCKED",), arm_account_hold=True)
        )

    target_meta: dict = {}
    if order is not None and isinstance(order.metadata, dict):
        target_meta = order.metadata
    elif crypto_operation is not None and isinstance(crypto_operation.metadata, dict):
        target_meta = crypto_operation.metadata
    if target_meta.get("risk_admin_approved"):
        return EngineDecision(DECISION_ALLOW, "Admin approved", ("ADMIN_APPROVED",))

    # Sticky account hold only — inherited flag alone is not enough after clear-hold.
    if profile is not None and getattr(profile, "risk_hold_active", False):
        return _with_arm(
            EngineDecision(
                DECISION_HOLD,
                "Account under review",
                ("ACCOUNT_RISK_HOLD",),
                arm_account_hold=True,
            )
        )

    by = _by_module(assessments)
    account = by.get("account")
    payment = by.get("payment")
    device = by.get("device")

    high_count = sum(1 for a in assessments if _rank(a.level) >= _LEVEL_RANK[MODULE_HIGH])
    critical_count = sum(1 for a in assessments if _rank(a.level) >= _LEVEL_RANK[MODULE_CRITICAL])

    if critical_count >= 1 and (
        (account and _rank(account.level) >= _LEVEL_RANK[MODULE_CRITICAL])
        or (payment and _rank(payment.level) >= _LEVEL_RANK[MODULE_CRITICAL])
    ):
        return _with_arm(
            EngineDecision(
                DECISION_HOLD,
                "Critical risk module",
                ("MODULE_CRITICAL",),
                arm_account_hold=True,
            )
        )

    if high_count >= 2:
        return _with_arm(
            EngineDecision(
                DECISION_HOLD,
                "Multiple high-risk modules",
                ("MULTI_HIGH",),
                arm_account_hold=True,
            )
        )

    if (
        account
        and payment
        and _rank(account.level) >= _LEVEL_RANK[MODULE_HIGH]
        and _rank(payment.level) >= _LEVEL_RANK[MODULE_HIGH]
    ):
        return _with_arm(
            EngineDecision(
                DECISION_HOLD,
                "Account and payment risk high",
                ("ACCOUNT_PAYMENT_HIGH",),
                arm_account_hold=True,
            )
        )

    level, score = soften_level(
        level,
        score,
        assessments,
        manual_override=bool(profile is not None and getattr(profile, "manual_override_level", "")),
    )

    feat = features or {}
    settles = int(feat.get("successful_settles") or 0)
    limits = effective_limits(
        level=level, profile=profile, cfg=cfg, settles=settles, score=score
    )
    tier = str(limits.get("trust_tier") or trust_tier_for(profile, settles=settles))

    # Hard velocity — freeze THIS op only (large-ticket spam), not the whole account.
    vsig = _velocity_signals(assessments, feat)
    nested = feat.get("velocity") if isinstance(feat.get("velocity"), dict) else {}
    try:
        # Prefer large-ticket counters; fall back to all-payments for older snapshots.
        large_payments_5m = int(
            vsig.get("large_payments_5m")
            if vsig.get("large_payments_5m") is not None
            else nested.get("large_payments_5m")
            if nested.get("large_payments_5m") is not None
            else 0
        )
        large_payments_1h = int(
            vsig.get("large_payments_1h")
            if vsig.get("large_payments_1h") is not None
            else nested.get("large_payments_1h")
            if nested.get("large_payments_1h") is not None
            else 0
        )
        large_orders_24h = int(
            vsig.get("large_orders_24h")
            if vsig.get("large_orders_24h") is not None
            else nested.get("large_orders_24h")
            if nested.get("large_orders_24h") is not None
            else 0
        )
        large_withdraws_24h = int(
            vsig.get("large_withdraws_24h")
            if vsig.get("large_withdraws_24h") is not None
            else nested.get("large_withdraws_24h")
            if nested.get("large_withdraws_24h") is not None
            else 0
        )
        large_amount_1h = Decimal(
            str(
                nested.get("large_amount_uzs_1h")
                if nested.get("large_amount_uzs_1h") is not None
                else vsig.get("large_amount_uzs_1h")
                if vsig.get("large_amount_uzs_1h") is not None
                else 0
            )
        )
    except Exception:  # noqa: BLE001
        large_payments_5m = large_payments_1h = large_orders_24h = large_withdraws_24h = 0
        large_amount_1h = Decimal("0")

    try:
        current_uzs = Decimal(amount_uzs or 0)
    except Exception:  # noqa: BLE001
        current_uzs = Decimal("0")
    try:
        current_stars = Decimal(amount_stars or 0)
    except Exception:  # noqa: BLE001
        current_stars = Decimal("0")

    if kind in {"order", "topup", "subscription"}:
        large_ticket = current_uzs >= VELOCITY_LARGE_MIN_UZS
        # Count HOLD: only large payments in the window + current is large.
        if large_ticket and large_payments_5m >= VELOCITY_PAYMENTS_5M_HOLD:
            return EngineDecision(
                DECISION_HOLD,
                "Large-payment velocity 5m exceeded",
                ("VELOCITY_PAYMENTS_5M",),
                limit_stage=STAGE_HARD,
                arm_account_hold=False,
            )
        if large_ticket and large_payments_1h >= VELOCITY_PAYMENTS_1H_HOLD:
            return EngineDecision(
                DECISION_HOLD,
                "Large-payment velocity 1h exceeded",
                ("VELOCITY_PAYMENTS_1H",),
                limit_stage=STAGE_HARD,
                arm_account_hold=False,
            )
        # Large-ticket hourly volume spam (aggregate of big pays).
        if large_amount_1h >= VELOCITY_AMOUNT_1H_HOLD_UZS:
            return EngineDecision(
                DECISION_HOLD,
                "Large hourly volume exceeded",
                ("VELOCITY_AMOUNT_1H",),
                limit_stage=STAGE_HARD,
                arm_account_hold=False,
            )
        if (
            large_ticket
            and tier in {TIER_PROBATION, TIER_ESTABLISHED}
            and large_orders_24h >= VELOCITY_ORDERS_24H_HOLD
        ):
            return EngineDecision(
                DECISION_HOLD,
                "Daily large-order count exceeded",
                ("VELOCITY_ORDERS_24H",),
                limit_stage=STAGE_HARD,
                arm_account_hold=False,
            )

    if (
        kind == "withdraw"
        and current_stars >= VELOCITY_LARGE_WITHDRAW_STARS
        and large_withdraws_24h >= VELOCITY_WITHDRAWS_24H_HOLD
    ):
        return EngineDecision(
            DECISION_HOLD,
            "Large-withdraw velocity 24h exceeded",
            ("VELOCITY_WITHDRAWS_24H",),
            limit_stage=STAGE_HARD,
            arm_account_hold=False,
        )

    # Rehab alone: elevated scrutiny via probation caps — DELAY large amounts, not sticky HOLD.
    hold_uzs = _cfg_hold_uzs(cfg)
    rehab_active = bool(profile is not None and getattr(profile, "rehab_required", False))
    if rehab_active and not getattr(profile, "risk_hold_active", False):
        if kind in {"order", "topup"} and amount_uzs is not None and Decimal(amount_uzs) >= hold_uzs:
            return EngineDecision(
                DECISION_DELAY,
                "Trust rehab — large amount under elevated scrutiny",
                ("TRUST_REHAB_DELAY",),
                limit_stage=STAGE_SOFT,
                arm_account_hold=False,
            )
        if kind == "withdraw" and amount_stars is not None and Decimal(amount_stars) >= Decimal("2000"):
            return EngineDecision(
                DECISION_DELAY,
                "Trust rehab — withdraw under elevated scrutiny",
                ("TRUST_REHAB_DELAY",),
                limit_stage=STAGE_SOFT,
                arm_account_hold=False,
            )

    if level == LEVEL_BLOCKED:
        return _with_arm(
            EngineDecision(
                DECISION_REJECT,
                "Risk level blocked",
                ("LEVEL_BLOCKED",),
                arm_account_hold=True,
            )
        )

    # HIGH / no autofulfill: freeze THIS settlement only (not whole account).
    if not bool(limits.get("auto_fulfill", True)):
        return EngineDecision(
            DECISION_HOLD,
            f"Risk level {level} requires review",
            ("LEVEL_NO_AUTOFULFILL",),
            limit_stage=STAGE_HARD,
            arm_account_hold=False,
        )

    stage = STAGE_CLEAR

    if kind in {"order", "topup", "subscription"} and amount_uzs is not None:
        max_key = "max_topup_uzs" if kind == "topup" else "max_order_uzs"
        max_uzs = Decimal(limits[max_key])
        amt_stage = amount_stage(amount=amount_uzs, cap=max_uzs)
        stage = worse_stage(stage, amt_stage)

        daily_cap = Decimal(limits["daily_volume_uzs"])
        daily_used = Decimal(str(feat.get("daily_volume_uzs_live") or feat.get("daily_volume_uzs") or 0))
        reserved = bool(feat.get("volume_reserved"))
        day_stage = usage_stage(
            used=daily_used,
            amount=amount_uzs,
            cap=daily_cap,
            reserved=reserved,
        )
        stage = worse_stage(stage, day_stage)

    if kind == "withdraw" and amount_stars is not None:
        max_stars = Decimal(limits["max_withdraw_stars"])
        stage = worse_stage(stage, amount_stage(amount=amount_stars, cap=max_stars))
        daily_wd = Decimal(limits.get("daily_withdraw_stars") or 0)
        used_wd = Decimal(str(feat.get("daily_withdraw_stars") or 0))
        stage = worse_stage(
            stage,
            usage_stage(used=used_wd, amount=amount_stars, cap=daily_wd, reserved=False),
        )

    staged = _stage_decision(stage, kind=kind)
    if staged is not None and staged.decision in {DECISION_HOLD, DECISION_REJECT}:
        return _with_arm(staged)
    # Soft/throttle DELAY may still be overridden by first-large HOLD below —
    # keep staged DELAY as fallback after those checks.

    # First-ops / new-account large amount — transaction freeze only.
    new_hours = _cfg_new_hours(cfg)
    if kind in {"order", "topup"} and amount_uzs is not None and Decimal(amount_uzs) >= hold_uzs:
        from datetime import timedelta

        created = getattr(user, "date_joined", None)
        is_new = bool(created and (timezone.now() - created) < timedelta(hours=new_hours))
        if is_new or settles <= FIRST_OPS_PROBATION_MAX or tier == TIER_PROBATION:
            return EngineDecision(
                DECISION_HOLD,
                "Amount/new-account hold",
                ("FIRST_LARGE_OR_NEW",),
                limit_stage=STAGE_HARD,
                arm_account_hold=False,
            )
        if level == LEVEL_HIGH:
            return EngineDecision(
                DECISION_HOLD,
                "High risk level large amount hold",
                ("HIGH_LEVEL_LARGE",),
                limit_stage=STAGE_HARD,
                arm_account_hold=False,
            )

    if (
        device
        and _rank(device.level) >= _LEVEL_RANK[MODULE_HIGH]
        and amount_uzs
        and Decimal(amount_uzs) >= hold_uzs
    ):
        return EngineDecision(
            DECISION_DELAY,
            "New device on large payment",
            ("NEW_DEVICE_LARGE",),
            limit_stage=STAGE_SOFT,
            arm_account_hold=False,
        )

    if score >= 90:
        return _with_arm(
            EngineDecision(
                DECISION_REJECT,
                "Composite score blocked",
                ("SCORE_BLOCKED",),
                arm_account_hold=True,
            )
        )

    if staged is not None:
        return _with_arm(staged)

    return EngineDecision(DECISION_ALLOW, "", (), limit_stage=STAGE_CLEAR, arm_account_hold=False)
