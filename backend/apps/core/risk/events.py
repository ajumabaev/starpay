"""Append-only risk history (freezes, holds, releases, account restrictions)."""

from __future__ import annotations

import logging
import re
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from django.db import transaction

logger = logging.getLogger(__name__)

_actor: ContextVar[Any] = ContextVar("risk_event_actor", default=None)

USER_FLAG_EVENTS: dict[str, tuple[str, str]] = {
    "is_blocked": ("user_blocked", "user_unblocked"),
    "money_ops_frozen": ("money_ops_frozen", "money_ops_unfrozen"),
    "reward_balance_frozen": ("reward_balance_frozen", "reward_balance_unfrozen"),
    "nft_inventory_frozen": ("nft_inventory_frozen", "nft_inventory_unfrozen"),
}


@contextmanager
def risk_event_actor(user):
    """Attribute events recorded inside this block to an admin user."""
    token = _actor.set(user if getattr(user, "is_authenticated", False) else None)
    try:
        yield
    finally:
        _actor.reset(token)


def current_actor():
    return _actor.get()


def _latest_assessment(*, order=None, crypto_operation=None):
    from ..models import RiskAssessment

    qs = RiskAssessment.objects.exclude(decision=RiskAssessment.DECISION_ALLOW)
    if order is not None:
        qs = qs.filter(order_id=order.pk)
    elif crypto_operation is not None:
        qs = qs.filter(crypto_operation_id=crypto_operation.pk)
    else:
        return None
    return qs.order_by("-created_at").first()


def record_risk_event(
    *,
    user,
    event_type: str,
    source: str = "",
    code: str = "",
    reason: str = "",
    order=None,
    crypto_operation=None,
    assessment=None,
    metadata: dict[str, Any] | None = None,
    link_assessment: bool = True,
):
    """Persist one history row. Never raises — history must not break money flows."""
    from ..models import RiskEvent, UserRiskProfile

    if user is None or not getattr(user, "pk", None):
        return None
    try:
        actor = current_actor()
        if not source:
            source = RiskEvent.SOURCE_ADMIN if actor is not None else RiskEvent.SOURCE_SYSTEM
        if link_assessment and assessment is None and (order is not None or crypto_operation is not None):
            assessment = _latest_assessment(order=order, crypto_operation=crypto_operation)
        score = None
        level = ""
        if assessment is not None:
            score = int(assessment.risk_score or 0)
            level = assessment.risk_level or ""
        else:
            row = (
                UserRiskProfile.objects.filter(user_id=user.pk)
                .values("risk_score", "risk_level")
                .first()
            )
            if row:
                score = int(row["risk_score"] or 0)
                level = row["risk_level"] or ""
        # Savepoint: a failed insert must not poison the caller's transaction.
        with transaction.atomic():
            return RiskEvent.objects.create(
                user_id=user.pk,
                event_type=event_type,
                source=(source or "")[:32],
                code=(code or "")[:64],
                reason=(reason or "")[:255],
                order_id=getattr(order, "pk", None),
                crypto_operation_id=getattr(crypto_operation, "pk", None),
                assessment_id=getattr(assessment, "pk", None),
                actor_id=getattr(actor, "pk", None),
                risk_score=score,
                risk_level=level[:16],
                metadata=dict(metadata or {}),
            )
    except Exception:  # noqa: BLE001
        logger.exception("risk_event_record_failed user=%s type=%s", getattr(user, "pk", None), event_type)
        return None


RESTRICTION_CODES = frozenset(
    {
        "USER_BLOCKED",
        "ACCOUNT_FROZEN",
        "RISK_REVIEW",
        "REWARD_BALANCE_FROZEN",
        "NFT_INVENTORY_FROZEN",
        "NFT_FROZEN",
    }
)

# (path regex relative to /api, operation label) — first match wins.
_OPERATION_PATTERNS: tuple[tuple[re.Pattern, str], ...] = tuple(
    (re.compile(p), label)
    for p, label in (
        (r"^/auth/(telegram|refresh)", "login"),
        (r"^/orders/[^/]+/checkout", "order_checkout"),
        (r"^/orders/quote", "order_quote"),
        (r"^/orders/?$", "order"),
        (r"^/balance/topup/[^/]+/checkout", "topup_checkout"),
        (r"^/balance/topup/?$", "topup"),
        (r"^/rewards/withdraw", "reward_withdraw"),
        (r"^/rewards/claim", "reward_claim"),
        (r"^/spend-gifts/claim", "spend_gift_claim"),
        (r"^/subscriptions/orders/[^/]+/checkout", "subscription_checkout"),
        (r"^/subscriptions/orders/?$", "subscription"),
        (r"^/inventory/[^/]+/withdraw", "nft_withdraw"),
        (r"^/inventory/", "nft_inventory"),
    )
)

MUTATION_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
ATTEMPT_DEDUPE_SECONDS = 600


def operation_for_path(path: str) -> str:
    normalized = path[len("/api") :] if path.startswith("/api") else path
    for pattern, label in _OPERATION_PATTERNS:
        if pattern.search(normalized):
            return label
    return "other"


def record_blocked_attempt(request, *, code: str, message: str, status_code: int):
    """User tried a money/NFT action and the API refused it because of a freeze or block.

    Repeats of the same user+code+operation within 10 minutes bump a counter on one row.
    """
    from django.core.cache import cache
    from django.utils import timezone

    from ..models import RiskEvent

    if code not in RESTRICTION_CODES:
        return None
    method = (getattr(request, "method", "") or "").upper()
    if method not in MUTATION_METHODS:
        return None
    user = getattr(request, "starpay_user", None)
    if user is None or not getattr(user, "pk", None):
        return None
    path = getattr(request, "path", "") or ""
    operation = operation_for_path(path)
    now = timezone.now()
    key = f"risk:attempt:{user.pk}:{code}:{operation}"
    try:
        existing_id = cache.get(key)
        if existing_id:
            row = RiskEvent.objects.filter(pk=existing_id).first()
            if row is not None:
                meta = dict(row.metadata or {})
                meta["attempts"] = int(meta.get("attempts") or 1) + 1
                meta["last_attempt_at"] = now.isoformat()
                row.metadata = meta
                row.save(update_fields=["metadata"])
                return row
    except Exception:  # noqa: BLE001
        logger.exception("risk_attempt_dedupe_failed user=%s", user.pk)
    row = record_risk_event(
        user=user,
        event_type=RiskEvent.TYPE_ATTEMPT_BLOCKED,
        source=RiskEvent.SOURCE_SYSTEM,
        code=code,
        reason=f"{operation}: {message}",
        metadata={
            "operation": operation,
            "path": path[:200],
            "method": method,
            "status": int(status_code),
            "attempts": 1,
            "last_attempt_at": now.isoformat(),
        },
    )
    if row is not None:
        try:
            cache.set(key, row.pk, timeout=ATTEMPT_DEDUPE_SECONDS)
        except Exception:  # noqa: BLE001
            logger.exception("risk_attempt_cache_set_failed user=%s", user.pk)
    return row


def record_user_flag_changes(user, previous: dict[str, bool]) -> int:
    """Log admin toggles of is_blocked / money_ops_frozen / reward / NFT freezes."""
    n = 0
    for field, (on_type, off_type) in USER_FLAG_EVENTS.items():
        if field not in previous:
            continue
        before = bool(previous[field])
        after = bool(getattr(user, field, False))
        if before == after:
            continue
        record_risk_event(
            user=user,
            event_type=on_type if after else off_type,
            code=field.upper(),
            reason=f"{field} {'enabled' if after else 'disabled'} by admin",
        )
        n += 1
    return n
