"""Frozen status helpers for BuyOrder and CryptoOperation."""

from __future__ import annotations

import logging
from typing import Any

from django.db import transaction
from django.utils import timezone

from ..domain_events import CRYPTO_OPERATION_STATUS_CHANGED, ORDER_STATUS_CHANGED
from ..event_bus import publish_user_event, schedule_ops_order_changed
from ..exceptions import ClientError
from ..models import BuyOrder, CryptoOperation, Payment

logger = logging.getLogger(__name__)

FREEZE_SOURCE_RISK = "risk_engine"
FREEZE_SOURCE_SYSTEM = "system"
FREEZE_SOURCE_ADMIN = "admin"

ORDER_TERMINAL = frozenset(
    {
        BuyOrder.STATUS_COMPLETED,
        BuyOrder.STATUS_CANCELLED,
        BuyOrder.STATUS_EXPIRED,
    }
)
ORDER_FREEZABLE = frozenset(
    {
        BuyOrder.STATUS_PAID,
        BuyOrder.STATUS_FULFILLING,
        BuyOrder.STATUS_SWAPPING,
        BuyOrder.STATUS_SENDING,
        BuyOrder.STATUS_FAILED,
        # pending_payment only via admin? Plan: freeze non-terminal active fulfill.
        # Also allow from paid path right after settle.
    }
)

OP_TERMINAL = frozenset(
    {
        CryptoOperation.STATUS_COMPLETED,
        CryptoOperation.STATUS_CANCELLED,
    }
)
OP_FREEZABLE = frozenset(
    {
        CryptoOperation.STATUS_PENDING,
        CryptoOperation.STATUS_SUBMITTING,
        CryptoOperation.STATUS_FAILED,
    }
)


def client_order_status(order: BuyOrder | str) -> str:
    """Status exposed to Mini App — never leak frozen."""
    status = order if isinstance(order, str) else order.status
    if status == BuyOrder.STATUS_FROZEN:
        return BuyOrder.STATUS_FULFILLING
    return status


def client_op_status(op: CryptoOperation | str) -> str:
    status = op if isinstance(op, str) else op.status
    if status == CryptoOperation.STATUS_FROZEN:
        return CryptoOperation.STATUS_PENDING
    return status


def can_freeze_order(order: BuyOrder) -> bool:
    if order.status in ORDER_TERMINAL:
        return False
    if order.status == BuyOrder.STATUS_FROZEN:
        return False
    if order.status == BuyOrder.STATUS_PENDING_PAYMENT:
        return False
    if order.status == BuyOrder.STATUS_QUOTE:
        return False
    return True


def can_freeze_op(op: CryptoOperation) -> bool:
    if op.status in OP_TERMINAL:
        return False
    if op.status == CryptoOperation.STATUS_FROZEN:
        return False
    return op.status in OP_FREEZABLE or op.status == CryptoOperation.STATUS_FAILED


def activate_account_risk_hold(
    user,
    *,
    code: str,
    reason: str,
    order=None,
    op=None,
    alert: bool = True,
    alert_context: str = "",
) -> bool:
    """Soft account hold after a risk/admin freeze. User can browse; money ops force-held.

    Returns True when hold newly activated. Order/op freeze callers already alert;
    standalone activations (subscription / NFT / admin) notify ops once.
    """
    from .engine import get_or_create_risk_profile

    if user is None:
        return False
    profile = get_or_create_risk_profile(user)
    if profile.risk_hold_active:
        # Keep original trigger; refresh reason lightly.
        profile.risk_hold_reason = (reason or profile.risk_hold_reason or "")[:255]
        profile.risk_hold_code = (code or profile.risk_hold_code or "")[:64]
        profile.save(update_fields=["risk_hold_reason", "risk_hold_code", "updated_at"])
        return False
    profile.risk_hold_active = True
    profile.risk_hold_at = timezone.now()
    profile.risk_hold_code = (code or "RISK_HOLD")[:64]
    profile.risk_hold_reason = (reason or "Account under review")[:255]
    profile.rehab_required = True
    update = [
        "risk_hold_active",
        "risk_hold_at",
        "risk_hold_code",
        "risk_hold_reason",
        "rehab_required",
        "updated_at",
    ]
    if order is not None:
        profile.risk_hold_trigger_order = order
        update.append("risk_hold_trigger_order")
    if op is not None:
        profile.risk_hold_trigger_op = op
        update.append("risk_hold_trigger_op")
    profile.last_review_at = timezone.now()
    update.append("last_review_at")
    profile.save(update_fields=update)

    try:
        from .personal import note_emergency_limit_penalty

        note_emergency_limit_penalty(profile)
    except Exception:  # noqa: BLE001
        logger.exception("emergency_limit_penalty_failed user=%s", getattr(user, "id", None))

    from .events import current_actor, record_risk_event

    source = (
        getattr(order, "freeze_source", "")
        or getattr(op, "freeze_source", "")
        or (FREEZE_SOURCE_ADMIN if current_actor() is not None else FREEZE_SOURCE_RISK)
    )
    record_risk_event(
        user=user,
        event_type="account_hold_armed",
        source=source,
        code=profile.risk_hold_code,
        reason=profile.risk_hold_reason,
        order=order,
        crypto_operation=op,
        metadata={
            "limit_penalty_bp": int(profile.limit_penalty_bp or 0),
            "alert_context": (alert_context or "")[:255],
        },
    )

    # Order/op frozen alerts already cover the same moment — skip duplicate.
    if alert and order is None and op is None:
        try:
            from ..ops_alerts import enqueue_risk_review_alert

            extra = []
            ctx = (alert_context or "").strip()
            if ctx:
                extra.append(ctx)
            extra.append("Money actions now force-held until admin clear-hold.")
            enqueue_risk_review_alert(
                user=user,
                event="account_hold",
                code=profile.risk_hold_code,
                reason=profile.risk_hold_reason,
                headline="🛡️ Account risk hold armed",
                extra_lines=extra,
            )
        except Exception:  # noqa: BLE001
            logger.exception("account_risk_hold_alert_failed user=%s", getattr(user, "id", None))
    return True


def clear_account_risk_hold(user, *, reason: str = "") -> dict[str, Any]:
    from .constants import REHAB_SCORE_FLOOR, REHAB_SETTLES_REQUIRED
    from .engine import get_or_create_risk_profile
    from .scoring import level_from_score

    profile = get_or_create_risk_profile(user)
    if not profile.risk_hold_active:
        return {"ok": True, "cleared": False, "already_clear": True}
    previous = {
        "hold_code": profile.risk_hold_code,
        "hold_reason": profile.risk_hold_reason,
        "hold_at": profile.risk_hold_at.isoformat() if profile.risk_hold_at else None,
        "trigger_order_id": str(profile.risk_hold_trigger_order_id or "") or None,
        "trigger_op_id": str(profile.risk_hold_trigger_op_id or "") or None,
    }
    trigger_order = profile.risk_hold_trigger_order
    trigger_op = profile.risk_hold_trigger_op
    profile.risk_hold_active = False
    profile.risk_hold_at = None
    profile.risk_hold_code = ""
    profile.risk_hold_reason = (reason or "Cleared by admin")[:255]
    profile.risk_hold_trigger_order = None
    profile.risk_hold_trigger_op = None
    # Elevated scrutiny until N more successful settles (persisted on profile).
    profile.rehab_required = True
    target = int(profile.successful_money_settles or 0) + int(REHAB_SETTLES_REQUIRED)
    profile.rehab_until_settles = target
    # Score floor so limits do not jump back to LOW immediately after clear.
    if int(profile.risk_score or 0) < int(REHAB_SCORE_FLOOR):
        profile.risk_score = int(REHAB_SCORE_FLOOR)
        if not profile.manual_override_level:
            profile.risk_level = level_from_score(profile.risk_score)
    profile.last_review_at = timezone.now()
    profile.save(
        update_fields=[
            "risk_hold_active",
            "risk_hold_at",
            "risk_hold_code",
            "risk_hold_reason",
            "risk_hold_trigger_order",
            "risk_hold_trigger_op",
            "rehab_required",
            "rehab_until_settles",
            "risk_score",
            "risk_level",
            "last_review_at",
            "updated_at",
        ]
    )
    cleared_subjects = _clear_inherited_hold_flags(user)
    from .events import record_risk_event

    record_risk_event(
        user=user,
        event_type="account_hold_cleared",
        source=FREEZE_SOURCE_ADMIN,
        code=previous["hold_code"] or "",
        reason=profile.risk_hold_reason,
        order=trigger_order,
        crypto_operation=trigger_op,
        link_assessment=False,
        metadata={
            **previous,
            "rehab_until_settles": target,
            "cleared_inherited_subjects": cleared_subjects,
        },
    )
    try:
        from .features import invalidate_user_risk_features

        invalidate_user_risk_features(user.id)
    except Exception:  # noqa: BLE001
        logger.exception("clear_hold_feature_invalidate_failed")
    return {
        "ok": True,
        "cleared": True,
        "rehab_required": True,
        "rehab_until_settles": target,
        "cleared_inherited_subjects": cleared_subjects,
        "score_floor": int(REHAB_SCORE_FLOOR),
    }


def reset_risk_profile(user, *, reason: str = "") -> dict[str, Any]:
    """Admin verdict "false positive": drop hold, rehab, score floor and limit penalty."""
    from ..models import UserRiskProfile
    from .engine import get_or_create_risk_profile
    from .events import record_risk_event
    from .features import invalidate_user_risk_features

    profile = get_or_create_risk_profile(user)
    before = {
        "risk_score": int(profile.risk_score or 0),
        "risk_level": profile.risk_level,
        "hold_active": bool(profile.risk_hold_active),
        "hold_code": profile.risk_hold_code,
        "hold_reason": profile.risk_hold_reason,
        "rehab_required": bool(profile.rehab_required),
        "limit_penalty_bp": int(profile.limit_penalty_bp or 0),
    }
    profile.risk_hold_active = False
    profile.risk_hold_at = None
    profile.risk_hold_code = ""
    profile.risk_hold_reason = (reason or "Risk reset by admin (false positive)")[:255]
    profile.risk_hold_trigger_order = None
    profile.risk_hold_trigger_op = None
    profile.rehab_required = False
    profile.rehab_until_settles = 0
    profile.limit_penalty_bp = 10000
    profile.risk_score = 0
    if not profile.manual_override_level:
        profile.risk_level = UserRiskProfile.LEVEL_LOW
    for field in (
        "velocity_score",
        "payment_score",
        "account_score",
        "device_score",
        "behavior_score",
        "amount_score",
    ):
        setattr(profile, field, 0)
    profile.last_review_at = timezone.now()
    profile.save()
    cleared_subjects = _clear_inherited_hold_flags(user)
    invalidate_user_risk_features(user.id)
    record_risk_event(
        user=user,
        event_type="risk_reset",
        source=FREEZE_SOURCE_ADMIN,
        code=before["hold_code"] or "",
        reason=profile.risk_hold_reason,
        metadata={**before, "cleared_inherited_subjects": cleared_subjects},
    )
    return {"ok": True, "before": before, "cleared_inherited_subjects": cleared_subjects}


def _clear_inherited_hold_flags(user) -> int:
    """Remove risk_hold_inherited from open orders/ops so settle does not re-freeze."""
    from ..models import BuyOrder, CryptoOperation, SubscriptionOrder

    n = 0
    for model, open_statuses in (
        (
            BuyOrder,
            {
                BuyOrder.STATUS_PENDING_PAYMENT,
                BuyOrder.STATUS_PAID,
                BuyOrder.STATUS_FULFILLING,
                BuyOrder.STATUS_SWAPPING,
                BuyOrder.STATUS_SENDING,
                BuyOrder.STATUS_FROZEN,
            },
        ),
        (
            CryptoOperation,
            {
                CryptoOperation.STATUS_PENDING,
                CryptoOperation.STATUS_SUBMITTING,
                CryptoOperation.STATUS_FROZEN,
            },
        ),
    ):
        qs = model.objects.filter(user_id=user.id, status__in=open_statuses)
        for row in qs.iterator(chunk_size=100):
            meta = row.metadata if isinstance(row.metadata, dict) else {}
            if not meta.get("risk_hold_inherited"):
                continue
            meta = dict(meta)
            meta.pop("risk_hold_inherited", None)
            row.metadata = meta
            row.save(update_fields=["metadata", "updated_at"] if hasattr(row, "updated_at") else ["metadata"])
            n += 1
    for row in SubscriptionOrder.objects.filter(
        user_id=user.id,
        status__in={
            SubscriptionOrder.STATUS_PENDING_PAYMENT,
            SubscriptionOrder.STATUS_PAID,
        },
    ).iterator(chunk_size=50):
        meta = row.metadata if isinstance(row.metadata, dict) else {}
        if not (meta.get("risk_hold_inherited") or meta.get("activation_held")):
            continue
        meta = dict(meta)
        meta.pop("risk_hold_inherited", None)
        # Keep activation_held so admin can still use Activate held; only clear inherited.
        row.metadata = meta
        row.save(update_fields=["metadata", "updated_at"])
        n += 1
    return n


def user_has_risk_hold(user) -> bool:
    if user is None:
        return False
    try:
        profile = getattr(user, "risk_profile", None)
        if profile is None:
            from ..models import UserRiskProfile

            profile = UserRiskProfile.objects.filter(user_id=user.id).first()
        return bool(profile and profile.risk_hold_active)
    except Exception:  # noqa: BLE001
        return False


def user_money_ops_frozen(user) -> bool:
    """Admin soft freeze and/or risk-engine account hold — browse OK, money blocked."""
    if user is None:
        return False
    if bool(getattr(user, "money_ops_frozen", False)):
        return True
    return user_has_risk_hold(user)


def freeze_active_money_ops_for_user(user, *, code: str = "ACCOUNT_FROZEN", reason: str = "") -> dict[str, int]:
    """When admin arms money_ops_frozen, pin in-flight money subjects so beat cannot fulfill."""
    if user is None:
        return {"orders": 0, "ops": 0}
    reason = (reason or "Account money operations frozen by admin").strip()
    orders = 0
    ops = 0
    for order in BuyOrder.objects.filter(
        user_id=user.id,
        status__in=[
            BuyOrder.STATUS_PAID,
            BuyOrder.STATUS_FULFILLING,
            BuyOrder.STATUS_SWAPPING,
            BuyOrder.STATUS_SENDING,
            BuyOrder.STATUS_FAILED,
        ],
    ).iterator():
        mark_order_frozen(
            order,
            code=code,
            reason=reason,
            source=FREEZE_SOURCE_ADMIN,
            alert=False,
            arm_account_hold=False,
        )
        orders += 1
    for op in CryptoOperation.objects.filter(
        user_id=user.id,
        status__in=[
            CryptoOperation.STATUS_PENDING,
            CryptoOperation.STATUS_SUBMITTING,
            CryptoOperation.STATUS_FAILED,
        ],
    ).iterator():
        mark_op_frozen(
            op,
            code=code,
            reason=reason,
            source=FREEZE_SOURCE_ADMIN,
            alert=False,
            arm_account_hold=False,
        )
        ops += 1
    return {"orders": orders, "ops": ops}


def _apply_hard_limit_penalty(user, *, code: str, order=None, op=None) -> None:
    try:
        from .engine import get_or_create_risk_profile
        from .events import record_risk_event
        from .personal import note_hard_limit_penalty

        profile = get_or_create_risk_profile(user)
        before = int(profile.limit_penalty_bp or 0)
        if note_hard_limit_penalty(profile):
            record_risk_event(
                user=user,
                event_type="limit_penalty",
                source=FREEZE_SOURCE_RISK,
                code=code,
                reason="Personal limits shrunk after hard limit freeze",
                order=order,
                crypto_operation=op,
                metadata={"penalty_bp_before": before, "penalty_bp_after": int(profile.limit_penalty_bp or 0)},
            )
    except Exception:  # noqa: BLE001
        logger.exception(
            "hard_limit_penalty_failed order=%s op=%s",
            getattr(order, "id", None),
            getattr(op, "id", None),
        )


def mark_order_frozen(
    order: BuyOrder,
    *,
    code: str,
    reason: str,
    source: str = FREEZE_SOURCE_SYSTEM,
    publish: bool = True,
    alert: bool = True,
    arm_account_hold: bool | None = None,
    apply_limit_penalty: bool = False,
) -> BuyOrder:
    """Move order to frozen. No-op / refuse for terminal statuses.

    ``arm_account_hold``: when False, freeze this order only (other money ops stay open).
    When None, legacy rule: RISK/ADMIN sources arm account hold.
    """
    should_arm = (
        bool(arm_account_hold)
        if arm_account_hold is not None
        else source in {FREEZE_SOURCE_RISK, FREEZE_SOURCE_ADMIN}
    )
    if order.status in ORDER_TERMINAL:
        logger.info(
            "freeze_skipped_terminal order=%s status=%s code=%s",
            order.id,
            order.status,
            code,
        )
        return order
    if order.status == BuyOrder.STATUS_FROZEN:
        from .freeze_policy import is_soft

        # A later soft error must not downgrade a critical hold into a partner-liftable one.
        if is_soft(code, source) and not is_soft(order.freeze_code, order.freeze_source):
            return order
        # Refresh reason if already frozen (keep first frozen_at).
        order.freeze_code = (code or order.freeze_code or "")[:64]
        order.freeze_reason = (reason or order.freeze_reason or "")[:255]
        order.freeze_source = (source or order.freeze_source or "")[:32]
        order.failure_code = order.freeze_code
        order.failure_reason = order.freeze_reason
        order.save(
            update_fields=[
                "freeze_code",
                "freeze_reason",
                "freeze_source",
                "failure_code",
                "failure_reason",
                "updated_at",
            ]
        )
        if should_arm:
            activate_account_risk_hold(
                order.user, code=order.freeze_code, reason=order.freeze_reason, order=order
            )
        _abort_fragment_fulfill_retries_safe(order)
        return order

    meta = dict(order.metadata or {})
    meta["frozen_from_status"] = order.status
    meta["last_freeze_code"] = (code or "RISK_HOLD")[:64]
    meta["last_freeze_source"] = (source or FREEZE_SOURCE_SYSTEM)[:32]
    order.metadata = meta
    order.status = BuyOrder.STATUS_FROZEN
    order.frozen_at = timezone.now()
    order.freeze_code = (code or "RISK_HOLD")[:64]
    order.freeze_reason = (reason or "Held for review")[:255]
    order.freeze_source = (source or FREEZE_SOURCE_SYSTEM)[:32]
    # Keep failure_* for admin list compatibility / search; client serialize strips them.
    order.failure_code = order.freeze_code
    order.failure_reason = order.freeze_reason
    order.failed_at = None
    order.save(
        update_fields=[
            "status",
            "frozen_at",
            "freeze_code",
            "freeze_reason",
            "freeze_source",
            "failure_code",
            "failure_reason",
            "failed_at",
            "metadata",
            "updated_at",
        ]
    )
    from .events import record_risk_event

    record_risk_event(
        user=order.user,
        event_type="order_frozen",
        source=order.freeze_source,
        code=order.freeze_code,
        reason=order.freeze_reason,
        order=order,
        metadata={
            "frozen_from_status": meta.get("frozen_from_status"),
            "arm_account_hold": should_arm,
            "amount_fiat": str(getattr(order, "amount_fiat", "") or ""),
        },
    )
    if should_arm:
        try:
            activate_account_risk_hold(
                order.user, code=order.freeze_code, reason=order.freeze_reason, order=order
            )
        except Exception:  # noqa: BLE001
            logger.exception("activate_risk_hold_failed order=%s", order.id)
    elif apply_limit_penalty:
        # Only LIMIT_HARD / LIMIT_EMERGENCY shrink personal ceilings — not velocity/treasury.
        _apply_hard_limit_penalty(order.user, code=order.freeze_code, order=order)
    if publish:
        data = {
            "order_id": str(order.id),
            "status": client_order_status(order),
        }
        if should_arm or source == FREEZE_SOURCE_RISK:
            data["risk_review"] = True
        publish_user_event(order.user_id, ORDER_STATUS_CHANGED, data=data)
        schedule_ops_order_changed(order.id, order.status, customer_id=order.user_id)
    if alert:
        try:
            from ..ops_alerts import enqueue_order_frozen_alert

            enqueue_order_frozen_alert(order)
        except Exception:  # noqa: BLE001
            logger.exception("order_frozen_alert_failed order=%s", order.id)
    _abort_fragment_fulfill_retries_safe(order)
    return order


def _abort_fragment_fulfill_retries_safe(order: BuyOrder) -> None:
    try:
        from ..services import abort_fragment_fulfill_retries

        abort_fragment_fulfill_retries(order, reason=order.freeze_code or "frozen")
    except Exception:  # noqa: BLE001
        logger.exception("abort_fragment_retries_failed order=%s", order.id)


def mark_op_frozen(
    op: CryptoOperation,
    *,
    code: str,
    reason: str,
    source: str = FREEZE_SOURCE_SYSTEM,
    publish: bool = True,
    alert: bool = True,
    arm_account_hold: bool | None = None,
    apply_limit_penalty: bool = False,
) -> CryptoOperation:
    should_arm = (
        bool(arm_account_hold)
        if arm_account_hold is not None
        else source in {FREEZE_SOURCE_RISK, FREEZE_SOURCE_ADMIN}
    )
    if op.status in OP_TERMINAL:
        logger.info(
            "freeze_skipped_terminal op=%s status=%s code=%s",
            op.id,
            op.status,
            code,
        )
        return op
    if op.status == CryptoOperation.STATUS_FROZEN:
        op.freeze_code = (code or op.freeze_code or "")[:64]
        op.freeze_reason = (reason or op.freeze_reason or "")[:255]
        op.freeze_source = (source or op.freeze_source or "")[:32]
        op.failure_code = op.freeze_code
        op.failure_reason = op.freeze_reason
        op.save(
            update_fields=[
                "freeze_code",
                "freeze_reason",
                "freeze_source",
                "failure_code",
                "failure_reason",
                "updated_at",
            ]
        )
        if should_arm:
            activate_account_risk_hold(
                op.user, code=op.freeze_code, reason=op.freeze_reason, op=op
            )
        return op

    meta = dict(op.metadata or {})
    meta["frozen_from_status"] = op.status
    op.metadata = meta
    op.status = CryptoOperation.STATUS_FROZEN
    op.frozen_at = timezone.now()
    op.freeze_code = (code or "RISK_HOLD")[:64]
    op.freeze_reason = (reason or "Held for review")[:255]
    op.freeze_source = (source or FREEZE_SOURCE_SYSTEM)[:32]
    op.failure_code = op.freeze_code
    op.failure_reason = op.freeze_reason
    op.save(
        update_fields=[
            "status",
            "frozen_at",
            "freeze_code",
            "freeze_reason",
            "freeze_source",
            "failure_code",
            "failure_reason",
            "metadata",
            "updated_at",
        ]
    )
    from .events import record_risk_event

    record_risk_event(
        user=op.user,
        event_type="op_frozen",
        source=op.freeze_source,
        code=op.freeze_code,
        reason=op.freeze_reason,
        crypto_operation=op,
        metadata={
            "frozen_from_status": meta.get("frozen_from_status"),
            "arm_account_hold": should_arm,
            "op_type": op.op_type,
            "amount": str(op.amount),
        },
    )
    if should_arm:
        try:
            activate_account_risk_hold(
                op.user, code=op.freeze_code, reason=op.freeze_reason, op=op
            )
        except Exception:  # noqa: BLE001
            logger.exception("activate_risk_hold_failed op=%s", op.id)
    elif apply_limit_penalty:
        _apply_hard_limit_penalty(op.user, code=op.freeze_code, op=op)
    if publish:
        data = {
            "operation_id": str(op.id),
            "number": op.number,
            "status": client_op_status(op),
            "op_type": op.op_type,
            "amount": str(op.amount),
        }
        if should_arm or source == FREEZE_SOURCE_RISK:
            data["risk_review"] = True
        publish_user_event(op.user_id, CRYPTO_OPERATION_STATUS_CHANGED, data=data)
    if alert:
        try:
            from ..ops_alerts import enqueue_ops_alert

            hold_line = (
                "Account risk hold armed. User still sees Processing."
                if should_arm
                else "Transaction freeze only — other money ops still allowed."
            )
            enqueue_ops_alert(
                "\n".join(
                    [
                        "🧊 Operation frozen — manual review",
                        f"Op №{op.number or op.id}",
                        f"Type: {op.op_type}",
                        f"Code: {op.freeze_code or '—'}",
                        f"Reason: {op.freeze_reason or '—'}",
                        f"Source: {op.freeze_source or '—'}",
                        f"User: #{op.user_id}",
                        f"Amount: {op.amount} {op.asset_symbol}",
                        hold_line,
                    ]
                )
            )
        except Exception:  # noqa: BLE001
            logger.exception("op_frozen_alert_failed op=%s", op.id)
    return op


def _record_release(
    user,
    event_type: str,
    *,
    code: str,
    reason: str,
    source: str,
    frozen_at,
    resume: str,
    order=None,
    op=None,
) -> None:
    from .events import record_risk_event

    record_risk_event(
        user=user,
        event_type=event_type,
        source=FREEZE_SOURCE_ADMIN,
        code=code or "",
        reason=reason or "",
        order=order,
        crypto_operation=op,
        link_assessment=False,
        metadata={
            "freeze_source": source or "",
            "frozen_at": frozen_at.isoformat() if frozen_at else None,
            "resume_status": resume,
        },
    )


@transaction.atomic
def admin_freeze_order(*, order_id: str, reason: str = "", by_partner: bool = False) -> dict[str, Any]:
    order = (
        BuyOrder.objects.select_for_update()
        .select_related("user", "asset")
        .filter(id=order_id)
        .first()
    )
    if not order:
        raise ClientError("ORDER_NOT_FOUND", "Order not found", 404)
    if not can_freeze_order(order):
        raise ClientError(
            "ORDER_NOT_FREEZABLE",
            "Order cannot be frozen in its current state",
            400,
        )
    if by_partner:
        from .freeze_policy import FREEZE_CODE_PARTNER, FREEZE_SOURCE_PARTNER

        # Holds this order only; it never arms a hold on the buyer account.
        mark_order_frozen(
            order,
            code=FREEZE_CODE_PARTNER,
            reason=(reason or "").strip() or "Frozen by partner",
            source=FREEZE_SOURCE_PARTNER,
        )
        return {"ok": True, "status": order.status}
    mark_order_frozen(
        order,
        code="ADMIN_FREEZE",
        reason=(reason or "Manually frozen by admin").strip() or "Manually frozen by admin",
        source=FREEZE_SOURCE_ADMIN,
    )
    return {"ok": True, "status": order.status}


@transaction.atomic
def admin_freeze_op(*, operation_id: str, reason: str = "") -> dict[str, Any]:
    op = (
        CryptoOperation.objects.select_for_update()
        .select_related("user")
        .filter(id=operation_id)
        .first()
    )
    if not op:
        raise ClientError("OPERATION_NOT_FOUND", "Operation not found", 404)
    if not can_freeze_op(op):
        raise ClientError(
            "OPERATION_NOT_FREEZABLE",
            "Operation cannot be frozen in its current state",
            400,
        )
    mark_op_frozen(
        op,
        code="ADMIN_FREEZE",
        reason=(reason or "Manually frozen by admin").strip() or "Manually frozen by admin",
        source=FREEZE_SOURCE_ADMIN,
    )
    return {"ok": True, "status": op.status}


@transaction.atomic
def admin_unfreeze_order(*, order_id: str, by_partner: bool = False) -> dict[str, Any]:
    """Clear freeze only — restore prior status. Does not enqueue fulfill."""
    order = (
        BuyOrder.objects.select_for_update()
        .select_related("user", "asset")
        .filter(id=order_id)
        .first()
    )
    if not order:
        raise ClientError("ORDER_NOT_FOUND", "Order not found", 404)
    if order.status != BuyOrder.STATUS_FROZEN:
        raise ClientError("ORDER_NOT_FROZEN", "Order is not frozen", 400)
    if by_partner:
        from .freeze_policy import partner_can_unfreeze

        # Checked under the row lock, so a newer critical hold cannot be lifted.
        if not partner_can_unfreeze(order):
            raise ClientError("ORDER_CRITICAL_HOLD", "Only StarPay can release this hold", 403)

    meta = dict(order.metadata or {})
    resume = str(meta.pop("frozen_from_status", "") or "").strip()
    allowed_resume = {
        BuyOrder.STATUS_PAID,
        BuyOrder.STATUS_FULFILLING,
        BuyOrder.STATUS_SWAPPING,
        BuyOrder.STATUS_SENDING,
        BuyOrder.STATUS_FAILED,
        BuyOrder.STATUS_PENDING_PAYMENT,
    }
    if resume not in allowed_resume:
        resume = BuyOrder.STATUS_PAID

    _record_release(
        order.user,
        "order_unfrozen",
        order=order,
        code=order.freeze_code,
        reason=order.freeze_reason,
        source=order.freeze_source,
        frozen_at=order.frozen_at,
        resume=resume,
    )
    order.status = resume
    order.frozen_at = None
    order.freeze_code = ""
    order.freeze_reason = ""
    order.freeze_source = ""
    order.failure_code = ""
    order.failure_reason = ""
    order.failed_at = None
    order.metadata = meta
    order.save(
        update_fields=[
            "status",
            "frozen_at",
            "freeze_code",
            "freeze_reason",
            "freeze_source",
            "failure_code",
            "failure_reason",
            "failed_at",
            "metadata",
            "updated_at",
        ]
    )
    publish_user_event(
        order.user_id,
        ORDER_STATUS_CHANGED,
        data={"order_id": str(order.id), "status": order.status},
    )
    schedule_ops_order_changed(order.id, order.status, customer_id=order.user_id)
    return {"ok": True, "status": order.status, "queued": False}


@transaction.atomic
def admin_unfreeze_order_and_process(*, order_id: str) -> dict[str, Any]:
    """Clear freeze → paid and enqueue fulfill (admin-approved)."""
    order = (
        BuyOrder.objects.select_for_update()
        .select_related("user", "asset")
        .filter(id=order_id)
        .first()
    )
    if not order:
        raise ClientError("ORDER_NOT_FOUND", "Order not found", 404)
    if order.status != BuyOrder.STATUS_FROZEN:
        raise ClientError("ORDER_NOT_FROZEN", "Order is not frozen", 400)

    if getattr(order, "manual_fulfill_only", False):
        raise ClientError(
            "ORDER_MANUAL_FULFILL_ONLY",
            "Manual fulfill only is ON — Unfreeze+Process is blocked. "
            "Unfreeze alone if needed, send Stars yourself, then Mark as complete.",
            400,
        )

    _record_release(
        order.user,
        "order_approved",
        order=order,
        code=order.freeze_code,
        reason=order.freeze_reason,
        source=order.freeze_source,
        frozen_at=order.frozen_at,
        resume=BuyOrder.STATUS_PAID,
    )
    meta = dict(order.metadata or {})
    meta.pop("frozen_from_status", None)
    meta["risk_admin_approved"] = True
    meta["risk_admin_approved_at"] = timezone.now().isoformat()
    meta["admin_fulfill_requested"] = True
    meta["admin_fulfill_requested_at"] = timezone.now().isoformat()
    order.status = BuyOrder.STATUS_PAID
    order.frozen_at = None
    order.freeze_code = ""
    order.freeze_reason = ""
    order.freeze_source = ""
    order.failure_code = ""
    order.failure_reason = ""
    order.failed_at = None
    order.metadata = meta
    order.save(
        update_fields=[
            "status",
            "frozen_at",
            "freeze_code",
            "freeze_reason",
            "freeze_source",
            "failure_code",
            "failure_reason",
            "failed_at",
            "metadata",
            "updated_at",
        ]
    )
    publish_user_event(
        order.user_id,
        ORDER_STATUS_CHANGED,
        data={"order_id": str(order.id), "status": order.status},
    )
    schedule_ops_order_changed(order.id, order.status, customer_id=order.user_id)
    from ..services import _admin_preflight_treasury

    _admin_preflight_treasury(order)
    from ..tasks import schedule_fulfill_buy_order

    schedule_fulfill_buy_order(str(order.id))
    return {"ok": True, "status": order.status, "queued": True}


@transaction.atomic
def admin_unfreeze_op(*, operation_id: str) -> dict[str, Any]:
    """Clear freeze only — restore prior status. Does not credit / enqueue."""
    op = (
        CryptoOperation.objects.select_for_update()
        .select_related("user")
        .filter(id=operation_id)
        .first()
    )
    if not op:
        raise ClientError("OPERATION_NOT_FOUND", "Operation not found", 404)
    if op.status != CryptoOperation.STATUS_FROZEN:
        raise ClientError("OPERATION_NOT_FROZEN", "Operation is not frozen", 400)

    meta = dict(op.metadata or {})
    resume = str(meta.pop("frozen_from_status", "") or "").strip()
    if resume not in {
        CryptoOperation.STATUS_PENDING,
        CryptoOperation.STATUS_SUBMITTING,
        CryptoOperation.STATUS_FAILED,
    }:
        resume = CryptoOperation.STATUS_PENDING

    _record_release(
        op.user,
        "op_unfrozen",
        op=op,
        code=op.freeze_code,
        reason=op.freeze_reason,
        source=op.freeze_source,
        frozen_at=op.frozen_at,
        resume=resume,
    )
    op.status = resume
    op.frozen_at = None
    op.freeze_code = ""
    op.freeze_reason = ""
    op.freeze_source = ""
    op.failure_code = ""
    op.failure_reason = ""
    op.metadata = meta
    op.save(
        update_fields=[
            "status",
            "frozen_at",
            "freeze_code",
            "freeze_reason",
            "freeze_source",
            "failure_code",
            "failure_reason",
            "metadata",
            "updated_at",
        ]
    )
    publish_user_event(
        op.user_id,
        CRYPTO_OPERATION_STATUS_CHANGED,
        data={
            "operation_id": str(op.id),
            "number": op.number,
            "status": op.status,
            "op_type": op.op_type,
            "amount": str(op.amount),
        },
    )
    return {"ok": True, "status": op.status, "queued": False}


@transaction.atomic
def admin_process_op(*, operation_id: str) -> dict[str, Any]:
    """Admin Process for non-frozen ops — credit topup / enqueue withdraw. Refuses frozen."""
    op = (
        CryptoOperation.objects.select_for_update()
        .select_related("user")
        .filter(id=operation_id)
        .first()
    )
    if not op:
        raise ClientError("OPERATION_NOT_FOUND", "Operation not found", 404)
    if op.status == CryptoOperation.STATUS_COMPLETED:
        return {"ok": True, "status": op.status, "queued": False, "already_done": True}
    if op.status == CryptoOperation.STATUS_FROZEN:
        raise ClientError(
            "OPERATION_FROZEN",
            "Operation is frozen — Unfreeze first, then Process.",
            400,
        )
    if op.status == CryptoOperation.STATUS_CANCELLED:
        raise ClientError("OPERATION_CANCELLED", "Operation is cancelled", 400)

    meta = dict(op.metadata or {})
    meta["risk_admin_approved"] = True
    meta["risk_admin_approved_at"] = timezone.now().isoformat()
    op.metadata = meta
    op.save(update_fields=["metadata", "updated_at"])

    if op.op_type == CryptoOperation.OP_BALANCE_TOPUP:
        payment = op.payments.filter(status=Payment.STATUS_SUCCEEDED).order_by("-created_at").first()
        if not payment:
            payment = (
                Payment.objects.filter(
                    crypto_operation_id=op.id, status=Payment.STATUS_SUCCEEDED
                )
                .order_by("-created_at")
                .first()
            )
        if not payment:
            raise ClientError(
                "PAYMENT_NOT_FOUND",
                "No succeeded payment to credit this top-up",
                400,
            )
        if op.status == CryptoOperation.STATUS_FAILED:
            op.status = CryptoOperation.STATUS_PENDING
            op.failure_code = ""
            op.failure_reason = ""
            op.save(update_fields=["status", "failure_code", "failure_reason", "updated_at"])
        from ..balance_topup import complete_balance_topup_from_payment

        complete_balance_topup_from_payment(
            op=op,
            payment=payment,
            provider_ref=payment.provider_ref or f"admin:process:{op.id}",
            metadata={"admin_process": True},
        )
        return {"ok": True, "status": CryptoOperation.STATUS_COMPLETED, "queued": False}

    if op.op_type == CryptoOperation.OP_REWARD_WITHDRAW:
        if op.status == CryptoOperation.STATUS_FAILED:
            op.status = CryptoOperation.STATUS_PENDING
            op.failure_code = ""
            op.failure_reason = ""
            op.save(update_fields=["status", "failure_code", "failure_reason", "updated_at"])
        elif op.status not in {
            CryptoOperation.STATUS_PENDING,
            CryptoOperation.STATUS_SUBMITTING,
        }:
            raise ClientError(
                "OPERATION_NOT_PROCESSABLE",
                "Operation cannot be processed in its current state",
                400,
            )
        from ..tasks import execute_crypto_operation_task

        execute_crypto_operation_task.delay(str(op.id))
        return {"ok": True, "status": op.status, "queued": True}

    raise ClientError("OPERATION_NOT_PROCESSABLE", "Unsupported operation type", 400)


@transaction.atomic
def admin_unfreeze_op_and_process(*, operation_id: str) -> dict[str, Any]:
    op = (
        CryptoOperation.objects.select_for_update()
        .select_related("user")
        .filter(id=operation_id)
        .first()
    )
    if not op:
        raise ClientError("OPERATION_NOT_FOUND", "Operation not found", 404)
    if op.status != CryptoOperation.STATUS_FROZEN:
        raise ClientError("OPERATION_NOT_FROZEN", "Operation is not frozen", 400)

    _record_release(
        op.user,
        "op_approved",
        op=op,
        code=op.freeze_code,
        reason=op.freeze_reason,
        source=op.freeze_source,
        frozen_at=op.frozen_at,
        resume=CryptoOperation.STATUS_PENDING,
    )
    if op.op_type == CryptoOperation.OP_BALANCE_TOPUP:
        # Resume credit path via complete helper (payment already succeeded).
        payment = op.payments.filter(status=Payment.STATUS_SUCCEEDED).order_by("-created_at").first()
        if not payment:
            payment = (
                Payment.objects.filter(
                    crypto_operation_id=op.id, status=Payment.STATUS_SUCCEEDED
                )
                .order_by("-created_at")
                .first()
            )
        meta = dict(op.metadata or {})
        meta.pop("frozen_from_status", None)
        meta["risk_admin_approved"] = True
        op.status = CryptoOperation.STATUS_PENDING
        op.frozen_at = None
        op.freeze_code = ""
        op.freeze_reason = ""
        op.freeze_source = ""
        op.failure_code = ""
        op.failure_reason = ""
        op.metadata = meta
        op.save(
            update_fields=[
                "status",
                "frozen_at",
                "freeze_code",
                "freeze_reason",
                "freeze_source",
                "failure_code",
                "failure_reason",
                "metadata",
                "updated_at",
            ]
        )
        if payment:
            from ..balance_topup import complete_balance_topup_from_payment

            complete_balance_topup_from_payment(
                op=op,
                payment=payment,
                provider_ref=payment.provider_ref or f"admin:unfreeze:{op.id}",
                metadata={"admin_unfreeze": True},
            )
            return {"ok": True, "status": CryptoOperation.STATUS_COMPLETED, "queued": False}
        return {"ok": True, "status": op.status, "queued": False}

    # Withdraw: back to pending and enqueue execute.
    meta = dict(op.metadata or {})
    meta.pop("frozen_from_status", None)
    meta["risk_admin_approved"] = True
    op.status = CryptoOperation.STATUS_PENDING
    op.frozen_at = None
    op.freeze_code = ""
    op.freeze_reason = ""
    op.freeze_source = ""
    op.failure_code = ""
    op.failure_reason = ""
    op.metadata = meta
    op.save(
        update_fields=[
            "status",
            "frozen_at",
            "freeze_code",
            "freeze_reason",
            "freeze_source",
            "failure_code",
            "failure_reason",
            "metadata",
            "updated_at",
        ]
    )
    from ..tasks import execute_crypto_operation_task

    execute_crypto_operation_task.delay(str(op.id))
    return {"ok": True, "status": op.status, "queued": True}
