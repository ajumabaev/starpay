"""Integration gates: create limits + post-settle fulfill decisions."""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any

from ..exceptions import ClientError
from ..models import BuyOrder, CryptoOperation, Payment, User
from .constants import (
    DECISION_DELAY,
    DECISION_HOLD,
    DECISION_REJECT,
    FREEZE_CODE_AMOUNT_HOLD,
    FREEZE_CODE_BALANCE_FROZEN,
    FREEZE_CODE_NEW_ACCOUNT,
    FREEZE_CODE_RISK_HOLD,
    FREEZE_CODE_USER_BLOCKED,
    LEVEL_BLOCKED,
)
from .engine import Decision, assess_and_decide
from .fingerprint import (
    META_KEY,
    fingerprint_signals,
    merge_payment_fingerprint,
)
from .freeze import (
    FREEZE_SOURCE_RISK,
    FREEZE_SOURCE_SYSTEM,
    mark_op_frozen,
    mark_order_frozen,
    user_money_ops_frozen,
)

logger = logging.getLogger(__name__)


def enforce_user_not_blocked_for_money(user: User | None) -> None:
    if user is not None and getattr(user, "is_blocked", False):
        raise ClientError("USER_BLOCKED", "User is blocked", 403)


def _raise_if_account_already_restricted(user: User) -> None:
    """Subsequent money actions: block at start when account money ops are frozen."""
    if user_money_ops_frozen(user):
        # Prefer ACCOUNT_FROZEN for admin soft-freeze; RISK_REVIEW for engine hold.
        code = (
            "ACCOUNT_FROZEN"
            if bool(getattr(user, "money_ops_frozen", False))
            else "RISK_REVIEW"
        )
        raise ClientError(
            code,
            "Your account is temporarily frozen. Please try again later.",
            409,
        )


def _as_create_hold(decision: Decision, *, extra_factor: dict | None = None) -> Decision:
    """Tag create as soft HOLD for free users — invoice/pay allowed; settle freezes."""
    factors = list(decision.factors or [])
    if extra_factor:
        factors.append(extra_factor)
    codes = tuple(decision.reason_codes or ())
    return Decision(
        decision=DECISION_HOLD,
        risk_score=decision.risk_score,
        risk_level=decision.risk_level,
        factors=factors,
        reason=decision.reason or "Held for review",
        assessment_id=decision.assessment_id,
        reason_codes=codes or ("CREATE_SOFT_HOLD",),
        limit_stage=getattr(decision, "limit_stage", "") or "",
        arm_account_hold=False,
    )


def _force_account_hold(user: User | None, meta: dict | None = None) -> bool:
    """True while admin money_ops_frozen or risk_hold_active. Stale inherited flags ignored."""
    del meta  # kept for call-site compatibility; cleared on clear-hold
    return user_money_ops_frozen(user)


def _maybe_alert_limit_stage(user: User, decision: Decision) -> None:
    """Notify ops on soft/throttle bands without freezing the account."""
    codes = set(decision.reason_codes or ())
    if not codes & {"LIMIT_SOFT", "LIMIT_THROTTLE"}:
        return
    try:
        from ..ops_alerts import enqueue_risk_review_alert
        from django.utils import timezone

        stage = getattr(decision, "limit_stage", "") or (
            "soft" if "LIMIT_SOFT" in codes else "throttle"
        )
        day = timezone.localdate().isoformat()
        enqueue_risk_review_alert(
            user=user,
            event=f"limit_{stage}:{day}",
            code=next(iter(codes & {"LIMIT_SOFT", "LIMIT_THROTTLE"}), "LIMIT_SOFT"),
            reason=decision.reason or "Limit stage elevated",
            headline="👀 Limit stage — manual glance",
            extra_lines=[
                f"Stage: {stage}",
                "Current op slowed/watched only — other money ops still allowed.",
            ],
        )
    except Exception:  # noqa: BLE001
        logger.exception("limit_stage_alert_failed user=%s", getattr(user, "id", None))


def _limit_penalty_from_decision(decision: Decision | None) -> bool:
    codes = set(getattr(decision, "reason_codes", None) or ())
    return bool(codes & {"LIMIT_HARD", "LIMIT_EMERGENCY"})


def _arm_from_decision(decision: Decision | None) -> bool:
    return bool(decision is not None and getattr(decision, "arm_account_hold", False))


def _freeze_source_for(decision: Decision | None) -> str:
    return FREEZE_SOURCE_RISK if _arm_from_decision(decision) else FREEZE_SOURCE_SYSTEM


def mark_risk_hold_inherited(obj) -> None:
    """Tag metadata so settle paths know this subject inherits account hold."""
    if obj is None:
        return
    meta = obj.metadata if isinstance(getattr(obj, "metadata", None), dict) else {}
    meta = dict(meta)
    meta["risk_hold_inherited"] = True
    obj.metadata = meta
    if getattr(obj, "pk", None):
        fields = ["metadata"]
        if hasattr(obj, "updated_at"):
            fields.append("updated_at")
        try:
            obj.save(update_fields=fields)
        except Exception:  # noqa: BLE001
            logger.exception("mark_risk_hold_inherited_failed")


def user_risk_review_payload(user: User | None) -> dict[str, Any]:
    """Safe client flag for toast — never leaks scores."""
    if user is not None and user_money_ops_frozen(user):
        return {"risk_review": True}
    return {}


def enforce_create_buy_order(
    *,
    user: User,
    amount_fiat: Decimal,
    fiat_currency: str = "UZS",
    fingerprint: dict | None = None,
) -> Decision:
    """Free user: always create. Already restricted: block at start. Settle freezes over-limit pays."""
    enforce_user_not_blocked_for_money(user)
    _raise_if_account_already_restricted(user)
    from ..services import get_or_create_app_config

    cfg = get_or_create_app_config()
    uzs = Decimal(amount_fiat) if (fiat_currency or "").upper() == "UZS" else Decimal(amount_fiat)
    fp = fingerprint_signals(user, fingerprint)
    decision = assess_and_decide(
        user=user,
        kind="order",
        amount_uzs=uzs,
        fingerprint=fp,
        cfg=cfg,
        persist=True,
    )
    # Soft-hold for free users — pay then freeze (fulfilling mask).
    if decision.decision in {DECISION_HOLD, DECISION_REJECT} or decision.risk_level == LEVEL_BLOCKED:
        return _as_create_hold(decision)
    return decision


def enforce_create_withdraw(
    *,
    user: User,
    amount_stars: Decimal,
    fingerprint: dict | None = None,
) -> Decision:
    """Free user: create OK, execution freezes. Already restricted: block at start."""
    enforce_user_not_blocked_for_money(user)
    _raise_if_account_already_restricted(user)
    from ..nft_inventory_admin import user_reward_balance_frozen

    if user_reward_balance_frozen(user):
        raise ClientError("REWARD_BALANCE_FROZEN", "Reward balance is frozen", 403)

    open_wd = (
        CryptoOperation.objects.filter(
            user=user,
            op_type=CryptoOperation.OP_REWARD_WITHDRAW,
            status__in={
                CryptoOperation.STATUS_PENDING,
                CryptoOperation.STATUS_SUBMITTING,
                CryptoOperation.STATUS_FROZEN,
            },
        )
        .exclude(status=CryptoOperation.STATUS_CANCELLED)
        .exists()
    )
    if open_wd:
        raise ClientError(
            "WITHDRAW_IN_FLIGHT",
            "A withdrawal is already in progress",
            409,
        )

    from ..services import get_or_create_app_config

    cfg = get_or_create_app_config()
    fp = fingerprint_signals(user, fingerprint)
    decision = assess_and_decide(
        user=user,
        kind="withdraw",
        amount_stars=Decimal(amount_stars),
        fingerprint=fp,
        cfg=cfg,
        persist=True,
    )
    if decision.decision in {DECISION_HOLD, DECISION_REJECT} or decision.risk_level == LEVEL_BLOCKED:
        return _as_create_hold(decision)
    return decision


def enforce_create_topup(
    *,
    user: User,
    amount_fiat: Decimal,
    fingerprint: dict | None = None,
) -> Decision:
    """Free user: create OK, credit freezes. Already restricted: block at start."""
    enforce_user_not_blocked_for_money(user)
    _raise_if_account_already_restricted(user)
    from ..nft_inventory_admin import user_reward_balance_frozen

    if user_reward_balance_frozen(user):
        raise ClientError("REWARD_BALANCE_FROZEN", "Reward balance is frozen", 403)

    from ..services import get_or_create_app_config

    cfg = get_or_create_app_config()
    fp = fingerprint_signals(user, fingerprint)
    decision = assess_and_decide(
        user=user,
        kind="topup",
        amount_uzs=Decimal(amount_fiat),
        fingerprint=fp,
        cfg=cfg,
        persist=True,
    )
    if decision.decision in {DECISION_HOLD, DECISION_REJECT} or decision.risk_level == LEVEL_BLOCKED:
        return _as_create_hold(decision)
    return decision


def enforce_create_subscription(
    *,
    user: User,
    amount_fiat: Decimal | None = None,
    fingerprint: dict | None = None,
) -> Decision:
    """Free user: create OK, activation held after pay. Already restricted: block at start."""
    enforce_user_not_blocked_for_money(user)
    _raise_if_account_already_restricted(user)
    from ..services import get_or_create_app_config

    cfg = get_or_create_app_config()
    fp = fingerprint_signals(user, fingerprint)
    uzs = Decimal(amount_fiat or 0)
    decision = assess_and_decide(
        user=user,
        kind="subscription",
        amount_uzs=uzs,
        fingerprint=fp,
        cfg=cfg,
        persist=True,
    )
    if decision.decision in {DECISION_HOLD, DECISION_REJECT} or decision.risk_level == LEVEL_BLOCKED:
        return _as_create_hold(decision)
    return decision


def after_buy_order_paid(
    order: BuyOrder,
    *,
    payment: Payment | None = None,
    fingerprint: dict | None = None,
) -> dict[str, Any]:
    """Decide fulfill vs freeze after payment settled. Never trusts payment alone."""
    from ..services import get_or_create_app_config
    from .fingerprint import KIND_SETTLE_PAYMENT, SOURCE_WEBHOOK, persist_action_snapshot

    cfg = get_or_create_app_config()
    user = order.user
    from ..services import is_manual_premium_order

    if is_manual_premium_order(order):
        try:
            from ..order_notify import enqueue_premium_manual_paid_notify

            enqueue_premium_manual_paid_notify(str(order.id))
        except Exception:  # noqa: BLE001
            import logging

            logging.getLogger(__name__).exception(
                "premium_manual_paid_notify_failed order=%s", order.id
            )
    if getattr(user, "is_blocked", False):
        mark_order_frozen(
            order,
            code=FREEZE_CODE_USER_BLOCKED,
            reason="User is blocked — fulfillment held",
            source=FREEZE_SOURCE_SYSTEM,
        )
        return {"queued": False, "frozen": True, "reason": "user_blocked"}

    meta = order.metadata if isinstance(order.metadata, dict) else {}
    if getattr(order, "manual_fulfill_only", False) or is_manual_premium_order(order):
        return {
            "queued": False,
            "frozen": False,
            "reason": "manual_fulfill_only",
            "manual": True,
        }
    if meta.get("risk_admin_approved"):
        from ..tasks import schedule_fulfill_buy_order

        schedule_fulfill_buy_order(str(order.id))
        return {"queued": True, "frozen": False, "reason": "admin_approved"}

    # Force-hold while account money ops are frozen (admin flag or risk hold).
    # Ignore stale risk_hold_inherited after clear-hold.
    if _force_account_hold(user, meta):
        fp = fingerprint or merge_payment_fingerprint(payment, meta)
        persist_action_snapshot(
            user=user,
            kind=KIND_SETTLE_PAYMENT,
            snapshot=fp,
            subject=order,
            payment_provider=(payment.provider if payment else ""),
            provider_ref=(payment.provider_ref if payment else ""),
            card_id=getattr(payment, "card_id", None) if payment else None,
            source=SOURCE_WEBHOOK,
        )
        admin_frozen = bool(getattr(user, "money_ops_frozen", False))
        mark_order_frozen(
            order,
            code="ACCOUNT_FROZEN" if admin_frozen else FREEZE_CODE_RISK_HOLD,
            reason=(
                "Account money operations frozen — fulfillment held"
                if admin_frozen
                else "Account under review — fulfillment held"
            ),
            source=FREEZE_SOURCE_SYSTEM if admin_frozen else FREEZE_SOURCE_RISK,
            arm_account_hold=False if admin_frozen else None,
        )
        return {
            "queued": False,
            "frozen": True,
            "reason": "account_frozen" if admin_frozen else "account_risk_hold",
        }

    if not getattr(cfg, "risk_engine_enabled", True):
        from ..tasks import schedule_fulfill_buy_order

        schedule_fulfill_buy_order(str(order.id))
        return {"queued": True, "frozen": False, "reason": "risk_engine_disabled"}

    amount_uzs = Decimal(order.amount_fiat or 0)
    from .features import note_payment_for_risk

    note_payment_for_risk(user=user, amount_uzs=amount_uzs)

    fp = fingerprint_signals(user, fingerprint or merge_payment_fingerprint(payment, meta))
    persist_action_snapshot(
        user=user,
        kind=KIND_SETTLE_PAYMENT,
        snapshot=fp,
        subject=order,
        payment_provider=(payment.provider if payment else ""),
        provider_ref=(payment.provider_ref if payment else ""),
        card_id=getattr(payment, "card_id", None) if payment else None,
        source=SOURCE_WEBHOOK,
    )

    decision = assess_and_decide(
        user=user,
        kind="order",
        amount_uzs=amount_uzs,
        amount_stars=Decimal(order.amount_crypto or 0),
        order=order,
        payment=payment,
        fingerprint=fp,
        cfg=cfg,
        persist=True,
    )

    if decision.decision == DECISION_DELAY:
        codes = set(decision.reason_codes or ())
        # Soft/throttle limit bands + rehab/new-device: fulfill, watch, do not lock account.
        if codes & {
            "TRUST_REHAB_DELAY",
            "NEW_DEVICE_LARGE",
            "LIMIT_SOFT",
            "LIMIT_THROTTLE",
        } or not codes:
            meta = dict(order.metadata or {})
            meta["risk_delay"] = True
            meta["risk_delay_reason"] = (decision.reason or "")[:120]
            meta["limit_stage"] = getattr(decision, "limit_stage", "") or ""
            order.metadata = meta
            order.save(update_fields=["metadata", "updated_at"])
            _maybe_alert_limit_stage(user, decision)
            from ..tasks import schedule_fulfill_buy_order

            schedule_fulfill_buy_order(str(order.id))
            return {
                "queued": True,
                "frozen": False,
                "delayed": True,
                "reason": decision.reason,
                "limit_stage": getattr(decision, "limit_stage", "") or "",
            }
        # Unknown DELAY → treat as HOLD for safety (transaction only unless armed).
        mark_order_frozen(
            order,
            code=FREEZE_CODE_RISK_HOLD,
            reason=decision.reason or "Risk delay held",
            source=_freeze_source_for(decision),
            arm_account_hold=_arm_from_decision(decision),
            apply_limit_penalty=_limit_penalty_from_decision(decision),
        )
        return {"queued": False, "frozen": True, "reason": decision.reason}

    if decision.decision in {DECISION_HOLD, DECISION_REJECT}:
        code = FREEZE_CODE_RISK_HOLD
        if decision.risk_level == LEVEL_BLOCKED or "blocked" in (decision.reason or "").lower():
            code = FREEZE_CODE_USER_BLOCKED
        elif "new" in (decision.reason or "").lower():
            code = FREEZE_CODE_NEW_ACCOUNT
        elif "amount" in (decision.reason or "").lower() or "volume" in (decision.reason or "").lower() or "limit" in (decision.reason or "").lower():
            code = FREEZE_CODE_AMOUNT_HOLD
        mark_order_frozen(
            order,
            code=code,
            reason=decision.reason or "Risk hold",
            source=_freeze_source_for(decision),
            arm_account_hold=_arm_from_decision(decision),
            apply_limit_penalty=_limit_penalty_from_decision(decision),
        )
        return {
            "queued": False,
            "frozen": True,
            "reason": decision.reason,
            "arm_account_hold": _arm_from_decision(decision),
            "limit_stage": getattr(decision, "limit_stage", "") or "",
        }

    from ..tasks import schedule_fulfill_buy_order

    schedule_fulfill_buy_order(str(order.id))
    return {
        "queued": True,
        "frozen": False,
    }


def should_credit_balance_topup(
    *,
    op: CryptoOperation,
    payment: Payment,
    fingerprint: dict | None = None,
) -> tuple[bool, Decision | None]:
    """Return (allow_credit, decision). If False, caller must freeze without crediting."""
    user = op.user
    if getattr(user, "is_blocked", False):
        mark_op_frozen(
            op,
            code=FREEZE_CODE_USER_BLOCKED,
            reason="User is blocked — top-up credit held",
            source=FREEZE_SOURCE_SYSTEM,
        )
        return False, None

    from ..nft_inventory_admin import user_reward_balance_frozen

    if user_reward_balance_frozen(user):
        mark_op_frozen(
            op,
            code=FREEZE_CODE_BALANCE_FROZEN,
            reason="Reward balance frozen — top-up credit held",
            source=FREEZE_SOURCE_SYSTEM,
        )
        return False, None

    meta = op.metadata if isinstance(op.metadata, dict) else {}
    if meta.get("risk_admin_approved"):
        return True, None

    if _force_account_hold(user, meta):
        admin_frozen = bool(getattr(user, "money_ops_frozen", False))
        mark_op_frozen(
            op,
            code="ACCOUNT_FROZEN" if admin_frozen else FREEZE_CODE_RISK_HOLD,
            reason=(
                "Account money operations frozen — top-up credit held"
                if admin_frozen
                else "Account under review — top-up credit held"
            ),
            source=FREEZE_SOURCE_SYSTEM if admin_frozen else FREEZE_SOURCE_RISK,
            arm_account_hold=False if admin_frozen else None,
        )
        return False, None

    from ..services import get_or_create_app_config

    cfg = get_or_create_app_config()
    if not getattr(cfg, "risk_engine_enabled", True):
        return True, None

    amount_uzs = Decimal(payment.amount_fiat or 0)
    from .features import note_payment_for_risk

    note_payment_for_risk(user=user, amount_uzs=amount_uzs)
    fp = fingerprint_signals(user, fingerprint or merge_payment_fingerprint(payment, meta))
    decision = assess_and_decide(
        user=user,
        kind="topup",
        amount_uzs=amount_uzs,
        amount_stars=Decimal(op.amount or 0),
        payment=payment,
        crypto_operation=op,
        fingerprint=fp,
        persist=True,
    )
    if decision.decision == DECISION_DELAY:
        codes = set(decision.reason_codes or ())
        if codes & {"LIMIT_SOFT"}:
            # Soft band on topup: still credit, ops glance only.
            _maybe_alert_limit_stage(user, decision)
            return True, decision
        # Throttle / rehab DELAY → freeze THIS topup only (no account lock).
        _maybe_alert_limit_stage(user, decision)
        mark_op_frozen(
            op,
            code=FREEZE_CODE_RISK_HOLD,
            reason=decision.reason or "Risk delay — top-up credit held",
            source=FREEZE_SOURCE_SYSTEM,
            arm_account_hold=False,
            apply_limit_penalty=_limit_penalty_from_decision(decision),
        )
        return False, decision
    if decision.decision in {DECISION_HOLD, DECISION_REJECT}:
        mark_op_frozen(
            op,
            code=FREEZE_CODE_RISK_HOLD,
            reason=decision.reason or "Risk hold",
            source=_freeze_source_for(decision),
            arm_account_hold=_arm_from_decision(decision),
            apply_limit_penalty=_limit_penalty_from_decision(decision),
        )
        return False, decision
    return True, decision


def gate_withdraw_execution(op: CryptoOperation) -> bool:
    """Return True if withdraw may execute; otherwise freeze and return False."""
    from .fingerprint import KIND_WITHDRAW_EXECUTE, SOURCE_WORKER, persist_action_snapshot

    user = op.user
    if getattr(user, "is_blocked", False):
        mark_op_frozen(
            op,
            code=FREEZE_CODE_USER_BLOCKED,
            reason="User is blocked — withdraw held",
            source=FREEZE_SOURCE_SYSTEM,
        )
        return False

    from ..nft_inventory_admin import user_reward_balance_frozen

    if user_reward_balance_frozen(user):
        mark_op_frozen(
            op,
            code=FREEZE_CODE_BALANCE_FROZEN,
            reason="Reward balance frozen — withdraw held",
            source=FREEZE_SOURCE_SYSTEM,
        )
        return False

    meta = op.metadata if isinstance(op.metadata, dict) else {}
    if meta.get("risk_admin_approved"):
        return True

    fp = fingerprint_signals(user, meta.get(META_KEY) if isinstance(meta.get(META_KEY), dict) else meta)
    persist_action_snapshot(
        user=user,
        kind=KIND_WITHDRAW_EXECUTE,
        snapshot=fp,
        subject=op,
        source=SOURCE_WORKER,
    )

    if _force_account_hold(user, meta):
        admin_frozen = bool(getattr(user, "money_ops_frozen", False))
        mark_op_frozen(
            op,
            code="ACCOUNT_FROZEN" if admin_frozen else FREEZE_CODE_RISK_HOLD,
            reason=(
                "Account money operations frozen — withdraw held"
                if admin_frozen
                else "Account under review — withdraw held"
            ),
            source=FREEZE_SOURCE_SYSTEM if admin_frozen else FREEZE_SOURCE_RISK,
            arm_account_hold=False if admin_frozen else None,
        )
        return False

    from ..services import get_or_create_app_config

    cfg = get_or_create_app_config()
    if not getattr(cfg, "risk_engine_enabled", True):
        return True

    decision = assess_and_decide(
        user=user,
        kind="withdraw",
        amount_stars=Decimal(op.amount or 0),
        crypto_operation=op,
        fingerprint=fp,
        persist=True,
    )
    if decision.decision == DECISION_DELAY:
        # Soft DELAY: allow withdraw with glance; throttle/rehab: freeze THIS withdraw only.
        codes = set(decision.reason_codes or ())
        if codes & {"LIMIT_SOFT", "NEW_DEVICE_LARGE"} and "LIMIT_THROTTLE" not in codes:
            _maybe_alert_limit_stage(user, decision)
            return True
        _maybe_alert_limit_stage(user, decision)
        mark_op_frozen(
            op,
            code=FREEZE_CODE_RISK_HOLD,
            reason=decision.reason or "Risk delay — withdraw held for review",
            source=FREEZE_SOURCE_SYSTEM,
            arm_account_hold=False,
            apply_limit_penalty=_limit_penalty_from_decision(decision),
        )
        return False
    if decision.decision in {DECISION_HOLD, DECISION_REJECT}:
        mark_op_frozen(
            op,
            code=FREEZE_CODE_RISK_HOLD,
            reason=decision.reason or "Risk hold",
            source=_freeze_source_for(decision),
            arm_account_hold=_arm_from_decision(decision),
            apply_limit_penalty=_limit_penalty_from_decision(decision),
        )
        return False
    return True


def extract_payment_fingerprint(payment: Payment | None, metadata: dict | None = None) -> dict:
    """Safe payment fingerprint (no PAN/CVV) — includes stored client snapshot."""
    return merge_payment_fingerprint(payment, metadata)


def gate_nft_withdraw(*, user: User, fingerprint: dict | None = None) -> Decision | None:
    """Already-restricted → RISK_REVIEW at start. Free user → return decision (caller holds)."""
    enforce_user_not_blocked_for_money(user)
    _raise_if_account_already_restricted(user)
    from ..services import get_or_create_app_config

    cfg = get_or_create_app_config()
    if not getattr(cfg, "risk_engine_enabled", True):
        return None
    fp = fingerprint_signals(user, fingerprint)
    decision = assess_and_decide(
        user=user,
        kind="withdraw",
        fingerprint=fp,
        cfg=cfg,
        persist=True,
    )
    return decision
