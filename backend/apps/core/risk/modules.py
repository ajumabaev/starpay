"""Multi-dimensional risk module assessments."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from typing import Any

from django.utils import timezone

from ..models import BuyOrder, CryptoOperation, Payment, User
from .constants import (
    DEFAULT_HOLD_AMOUNT_UZS,
    DEFAULT_NEW_ACCOUNT_HOURS,
    LEVEL_HIGH,
    LEVEL_MEDIUM,
    MODULE_CLEAR,
    MODULE_CRITICAL,
    MODULE_HIGH,
    MODULE_LOW,
    MODULE_MEDIUM,
    SCORE_MEDIUM_MAX,
)
from .velocity import VelocitySnapshot, collect_velocity, velocity_score


@dataclass
class ModuleAssessment:
    module: str
    score: int = 0
    level: str = MODULE_CLEAR
    confidence: float = 0.85
    reasons: list[str] = field(default_factory=list)
    signals: dict[str, Any] = field(default_factory=dict)

    def to_factor(self) -> dict[str, Any]:
        return {
            "module": self.module,
            "score": int(self.score),
            "level": self.level,
            "confidence": float(self.confidence),
            "reasons": list(self.reasons),
            "signals": dict(self.signals),
        }


def level_from_module_score(score: int) -> str:
    s = max(0, min(100, int(score)))
    if s <= 14:
        return MODULE_CLEAR
    if s <= 29:
        return MODULE_LOW
    if s <= 59:
        return MODULE_MEDIUM
    if s <= 84:
        return MODULE_HIGH
    return MODULE_CRITICAL


def _cfg_hold_uzs(cfg) -> Decimal:
    raw = getattr(cfg, "risk_hold_amount_uzs", None) if cfg is not None else None
    try:
        if raw is None or raw == "":
            return DEFAULT_HOLD_AMOUNT_UZS
        return Decimal(str(raw))
    except Exception:  # noqa: BLE001
        return DEFAULT_HOLD_AMOUNT_UZS


def _cfg_new_hours(cfg) -> int:
    raw = getattr(cfg, "risk_new_account_hours", None) if cfg is not None else None
    try:
        return max(1, int(raw if raw is not None else DEFAULT_NEW_ACCOUNT_HOURS))
    except Exception:  # noqa: BLE001
        return DEFAULT_NEW_ACCOUNT_HOURS


def _successful_settles(user: User, profile=None) -> int:
    from .features import sync_settles_from_history

    if profile is not None:
        n = int(getattr(profile, "successful_money_settles", 0) or 0)
        if n > 0:
            return n
    return sync_settles_from_history(user)


def evaluate_account(
    *,
    user: User,
    cfg=None,
    profile=None,
    features: dict[str, Any] | None = None,
) -> ModuleAssessment:
    score = 0
    reasons: list[str] = []
    signals: dict[str, Any] = {}
    now = timezone.now()
    new_hours = _cfg_new_hours(cfg)
    created = getattr(user, "date_joined", None) or getattr(user, "created_at", None)
    age = (now - created) if created else timedelta(0)
    signals["account_age_hours"] = round(age.total_seconds() / 3600, 2)

    if age < timedelta(hours=1):
        score += 30
        reasons.append("Account age under 1 hour")
    elif age < timedelta(hours=new_hours):
        score += 20
        reasons.append(f"New account (under {new_hours}h)")
    elif age < timedelta(days=7):
        score += 10
        reasons.append("Account age under 7 days")

    settles = int((features or {}).get("successful_settles") or _successful_settles(user, profile))
    signals["successful_settles"] = settles
    if settles == 0:
        score += 15
        reasons.append("No successful money settles yet")
    elif settles >= 30:
        score = max(0, score - 15)
        reasons.append("30+ successful settles")
    elif settles >= 10:
        score = max(0, score - 10)
        reasons.append("10+ successful settles")
    elif settles <= 2:
        score += 10
        reasons.append("Probation: first money operations")

    # Rehab is scored once, in the trust_rehab module — not here as well.
    if profile is not None and getattr(profile, "rehab_required", False):
        signals["rehab_required"] = True

    score = max(0, min(100, score))
    return ModuleAssessment(
        module="account",
        score=score,
        level=level_from_module_score(score),
        confidence=0.9,
        reasons=reasons,
        signals=signals,
    )


def evaluate_payment(
    *,
    amount_uzs: Decimal | None,
    amount_stars: Decimal | None,
    kind: str,
    cfg=None,
    fingerprint: dict | None = None,
) -> ModuleAssessment:
    score = 0
    reasons: list[str] = []
    signals: dict[str, Any] = {}
    hold_uzs = _cfg_hold_uzs(cfg)
    amt = Decimal(amount_uzs or 0)
    signals["amount_uzs"] = str(amt)

    if amt >= Decimal("3000000"):
        score += 30
        reasons.append("Amount >= 3M UZS")
    elif amt >= Decimal("1000000"):
        score += 25
        reasons.append("Amount >= 1M UZS")
    elif amt >= hold_uzs:
        score += 20
        reasons.append(f"Amount >= hold threshold ({hold_uzs} UZS)")
    elif amt >= Decimal("100000"):
        score += 8
        reasons.append("Amount >= 100k UZS")

    stars = Decimal(amount_stars or 0)
    if kind == "withdraw" and stars >= Decimal("10000"):
        score += 15
        reasons.append("Large withdraw")
        signals["amount_stars"] = str(stars)

    fp = fingerprint or {}
    if fp.get("new_payment_method"):
        score += 10
        reasons.append("New payment method")
    fails = int(fp.get("failed_attempts") or 0)
    if fails >= 3:
        score += 15
        reasons.append(f"Failed payment attempts: {fails}")
        signals["failed_attempts"] = fails

    score = max(0, min(100, score))
    return ModuleAssessment(
        module="payment",
        score=score,
        level=level_from_module_score(score),
        confidence=0.88,
        reasons=reasons,
        signals=signals,
    )


def evaluate_velocity(
    *,
    user: User,
    features: dict[str, Any] | None = None,
) -> ModuleAssessment:
    snap: VelocitySnapshot
    feat = features or {}
    if feat.get("velocity"):
        v = feat["velocity"]
        snap = VelocitySnapshot(
            payments_5m=int(v.get("payments_5m") or 0),
            payments_1h=int(v.get("payments_1h") or 0),
            payments_24h=int(v.get("payments_24h") or 0),
            large_payments_5m=int(v.get("large_payments_5m") or 0),
            large_payments_1h=int(v.get("large_payments_1h") or 0),
            large_payments_24h=int(v.get("large_payments_24h") or 0),
            amount_uzs_5m=Decimal(str(v.get("amount_uzs_5m") or 0)),
            amount_uzs_1h=Decimal(str(v.get("amount_uzs_1h") or 0)),
            amount_uzs_24h=Decimal(str(v.get("amount_uzs_24h") or 0)),
            large_amount_uzs_5m=Decimal(str(v.get("large_amount_uzs_5m") or 0)),
            large_amount_uzs_1h=Decimal(str(v.get("large_amount_uzs_1h") or 0)),
            large_amount_uzs_24h=Decimal(str(v.get("large_amount_uzs_24h") or 0)),
            orders_24h=int(v.get("orders_24h") or 0),
            large_orders_24h=int(v.get("large_orders_24h") or 0),
            withdraws_24h=int(v.get("withdraws_24h") or 0),
            large_withdraws_24h=int(v.get("large_withdraws_24h") or 0),
        )
    else:
        snap = collect_velocity(user_id=user.id)

    raw, factors = velocity_score(snap)
    # Map 0..40 velocity points onto 0..100 module scale.
    score = min(100, int(raw * 2.2))
    reasons = [str(f.get("code") or "") for f in factors if f.get("code")]
    if not reasons and score == 0:
        reasons = ["Normal velocity"]
    return ModuleAssessment(
        module="velocity",
        score=score,
        level=level_from_module_score(score),
        confidence=0.91,
        reasons=reasons or ["Velocity checked"],
        signals={
            "payments_5m": snap.payments_5m,
            "payments_1h": snap.payments_1h,
            "large_payments_5m": snap.large_payments_5m,
            "large_payments_1h": snap.large_payments_1h,
            "amount_uzs_24h": str(snap.amount_uzs_24h),
            "large_amount_uzs_1h": str(snap.large_amount_uzs_1h),
            "orders_24h": snap.orders_24h,
            "large_orders_24h": snap.large_orders_24h,
            "withdraws_24h": snap.withdraws_24h,
            "large_withdraws_24h": snap.large_withdraws_24h,
            "factors": factors,
        },
    )


def evaluate_device(*, fingerprint: dict | None = None) -> ModuleAssessment:
    fp = fingerprint or {}
    score = 0
    reasons: list[str] = []
    if fp.get("unusual_device"):
        score += 30
        reasons.append("Device changed vs history")
    if fp.get("new_ip"):
        # Mobile carriers / VPNs rotate IPs constantly — weak signal on its own.
        score += 10
        reasons.append("New IP vs history")
    score = max(0, min(100, score))
    if not reasons:
        reasons = ["Known device/IP"]
    return ModuleAssessment(
        module="device",
        score=score,
        level=level_from_module_score(score),
        confidence=0.8,
        reasons=reasons,
        signals={
            "unusual_device": bool(fp.get("unusual_device")),
            "new_ip": bool(fp.get("new_ip")),
            "device_id": str(fp.get("device_id") or "")[:32],
        },
    )


def evaluate_behavior(
    *,
    user: User,
    amount_uzs: Decimal | None = None,
    cfg=None,
    profile=None,
    features: dict[str, Any] | None = None,
) -> ModuleAssessment:
    score = 0
    reasons: list[str] = []
    hold_uzs = _cfg_hold_uzs(cfg)
    amt = Decimal(amount_uzs or 0)
    settles = int((features or {}).get("successful_settles") or _successful_settles(user, profile))

    if getattr(user, "reward_balance_frozen", False):
        score += 40
        reasons.append("Reward balance frozen")
    if getattr(user, "is_blocked", False):
        score = 100
        reasons.append("User blocked")

    created = getattr(user, "date_joined", None)
    age_ok = bool(created and (timezone.now() - created) >= timedelta(days=30))
    if settles >= 5 and age_ok and amt < hold_uzs:
        score = max(0, score - 15)
        reasons.append("Stable history")

    score = max(0, min(100, score))
    if not reasons:
        reasons = ["Behavior normal"]
    return ModuleAssessment(
        module="behavior",
        score=score,
        level=level_from_module_score(score),
        confidence=0.82,
        reasons=reasons,
        signals={"settles": settles},
    )


def evaluate_destination(
    *,
    kind: str,
    fingerprint: dict | None = None,
    crypto_operation: CryptoOperation | None = None,
) -> ModuleAssessment:
    score = 0
    reasons: list[str] = []
    signals: dict[str, Any] = {}
    dest = ""
    if crypto_operation is not None:
        dest = (crypto_operation.destination_address or "")[:64]
    fp = fingerprint or {}
    if kind == "withdraw" and dest and crypto_operation is not None and crypto_operation.user_id:
        signals["destination"] = dest
        prior = CryptoOperation.objects.filter(
            user_id=crypto_operation.user_id,
            op_type=CryptoOperation.OP_REWARD_WITHDRAW,
            destination_address=dest,
            status=CryptoOperation.STATUS_COMPLETED,
        ).count()
        signals["prior_dest_success"] = prior
        if prior == 0:
            score += 20
            reasons.append("New withdraw destination")
    if fp.get("new_recipient"):
        score += 15
        reasons.append("New recipient")
    score = max(0, min(100, score))
    if not reasons:
        reasons = ["Destination OK"]
    return ModuleAssessment(
        module="destination",
        score=score,
        level=level_from_module_score(score),
        confidence=0.75,
        reasons=reasons,
        signals=signals,
    )


def evaluate_trust_rehab(*, profile=None) -> ModuleAssessment:
    score = 0
    reasons: list[str] = []
    if profile is not None and getattr(profile, "risk_hold_active", False):
        score = 90
        reasons.append("Account risk hold active")
    elif profile is not None and getattr(profile, "rehab_required", False):
        # Elevated scrutiny only — Decision Engine maps this to DELAY on large ops, not sticky HOLD.
        score = 55
        reasons.append("Rehab required after risk hold — elevated scrutiny")
    else:
        reasons.append("No rehab flag")
    return ModuleAssessment(
        module="trust_rehab",
        score=score,
        level=level_from_module_score(score),
        confidence=0.95,
        reasons=reasons,
        signals={
            "rehab_required": bool(getattr(profile, "rehab_required", False)),
            "risk_hold_active": bool(getattr(profile, "risk_hold_active", False)),
            "rehab_until_settles": int(getattr(profile, "rehab_until_settles", 0) or 0),
        },
    )


def run_all_modules(
    *,
    user: User,
    kind: str = "order",
    amount_uzs: Decimal | None = None,
    amount_stars: Decimal | None = None,
    cfg=None,
    fingerprint: dict | None = None,
    profile=None,
    features: dict[str, Any] | None = None,
    crypto_operation: CryptoOperation | None = None,
) -> list[ModuleAssessment]:
    return [
        evaluate_account(user=user, cfg=cfg, profile=profile, features=features),
        evaluate_payment(
            amount_uzs=amount_uzs,
            amount_stars=amount_stars,
            kind=kind,
            cfg=cfg,
            fingerprint=fingerprint,
        ),
        evaluate_velocity(user=user, features=features),
        evaluate_device(fingerprint=fingerprint),
        evaluate_behavior(
            user=user,
            amount_uzs=amount_uzs,
            cfg=cfg,
            profile=profile,
            features=features,
        ),
        evaluate_destination(
            kind=kind,
            fingerprint=fingerprint,
            crypto_operation=crypto_operation,
        ),
        evaluate_trust_rehab(profile=profile),
    ]


def soften_level(
    level: str,
    score: int,
    assessments: list[ModuleAssessment],
    *,
    manual_override: bool = False,
) -> tuple[str, int]:
    """A HIGH total built only from mild signals (no single module at HIGH) is not
    evidence of fraud — report and treat it as MEDIUM. BLOCKED (90+) is untouched."""
    if manual_override or level != LEVEL_HIGH:
        return level, score
    if any(a.level in (MODULE_HIGH, MODULE_CRITICAL) for a in assessments):
        return level, score
    return LEVEL_MEDIUM, min(int(score), SCORE_MEDIUM_MAX)


def composite_from_modules(assessments: list[ModuleAssessment]) -> tuple[int, dict[str, int]]:
    """Weighted blend into legacy component scores + total 0..100."""
    by = {a.module: a for a in assessments}
    account = int(by.get("account").score if by.get("account") else 0)
    payment = int(by.get("payment").score if by.get("payment") else 0)
    velocity = int(by.get("velocity").score if by.get("velocity") else 0)
    device = int(by.get("device").score if by.get("device") else 0)
    behavior = int(by.get("behavior").score if by.get("behavior") else 0)
    destination = int(by.get("destination").score if by.get("destination") else 0)
    rehab = int(by.get("trust_rehab").score if by.get("trust_rehab") else 0)
    # Amount lives inside payment module for profile.amount_score continuity.
    amount = payment
    total = account + amount + min(40, velocity // 2) + (payment // 4) + behavior + device + (destination // 4) + (rehab // 3)
    total = max(0, min(100, int(total)))
    return total, {
        "account_score": max(0, min(100, account)),
        "amount_score": max(0, min(100, amount)),
        "velocity_score": max(0, min(100, velocity)),
        "payment_score": max(0, min(100, payment)),
        "behavior_score": max(0, min(100, behavior)),
        "device_score": max(0, min(100, device)),
    }
