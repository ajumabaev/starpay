"""Detect and repair late-bound / impossible referred_by edges + claw back rewards."""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any

from django.db import transaction
from django.utils import timezone

from .exceptions import ClientError
from .models import (
    ClaimableReward,
    ReferralReward,
    RewardLedgerEntry,
    TaskDefinition,
    User,
    UserTaskProgress,
)
from .rewards import REWARD_ASSET, apply_reward_ledger_entry

logger = logging.getLogger(__name__)


def is_invalid_referred_by(*, invitee: User, referrer: User | None) -> bool:
    """True when invitee→referrer cannot be a first-start invite (late-bind / time travel)."""
    if referrer is None:
        return False
    if invitee.id == referrer.id:
        return True
    if referrer.date_joined > invitee.date_joined:
        return True
    if referrer.date_joined == invitee.date_joined and referrer.id > invitee.id:
        return True
    return False


def iter_invalid_referral_edges() -> list[tuple[User, User]]:
    """Return (invitee, referrer) pairs that violate first-start chronology."""
    qs = (
        User.objects.filter(referred_by_id__isnull=False)
        .select_related("referred_by")
        .order_by("id")
    )
    out: list[tuple[User, User]] = []
    for invitee in qs:
        referrer = invitee.referred_by
        if referrer is None:
            continue
        if is_invalid_referred_by(invitee=invitee, referrer=referrer):
            out.append((invitee, referrer))
    return out


def _debit_clawback(
    *,
    user: User,
    amount: Decimal,
    idempotency_key: str,
    metadata: dict[str, Any],
) -> dict[str, Any]:
    amount = Decimal(amount)
    if amount <= 0:
        return {"ok": True, "debited": "0", "skipped": True}
    existing = RewardLedgerEntry.objects.filter(idempotency_key=idempotency_key).first()
    if existing:
        return {"ok": True, "debited": str(existing.amount), "already": True}
    try:
        entry = apply_reward_ledger_entry(
            user=user,
            entry_type=RewardLedgerEntry.DEBIT,
            amount=amount,
            reason=RewardLedgerEntry.REASON_REFERRAL_CLAWBACK,
            idempotency_key=idempotency_key,
            asset_symbol=REWARD_ASSET,
            metadata=metadata,
        )
        return {"ok": True, "debited": str(entry.amount)}
    except ClientError as exc:
        if exc.code != "INSUFFICIENT_REWARD_BALANCE":
            raise
        # Debit whatever is left so available cannot stay inflated from bad credits.
        from .rewards import get_or_create_reward_balance

        bal = get_or_create_reward_balance(user)
        available = Decimal(bal.available)
        if available <= 0:
            return {
                "ok": False,
                "debited": "0",
                "shortfall": str(amount),
                "error": "insufficient_balance",
            }
        take = min(available, amount)
        entry = apply_reward_ledger_entry(
            user=user,
            entry_type=RewardLedgerEntry.DEBIT,
            amount=take,
            reason=RewardLedgerEntry.REASON_REFERRAL_CLAWBACK,
            idempotency_key=idempotency_key,
            asset_symbol=REWARD_ASSET,
            metadata={**metadata, "requested": str(amount), "partial": True},
        )
        return {
            "ok": False,
            "debited": str(entry.amount),
            "shortfall": str(amount - take),
            "error": "partial_clawback",
        }


def _clawback_referral_reward_row(reward: ReferralReward, *, dry_run: bool) -> dict[str, Any]:
    key = f"referral_clawback:ref:{reward.id}"
    info: dict[str, Any] = {
        "reward_id": reward.id,
        "kind": reward.kind,
        "beneficiary_id": reward.beneficiary_id,
        "source_user_id": reward.source_user_id,
        "amount": str(reward.amount_stars),
        "order_id": str(reward.order_id),
    }
    if dry_run:
        info["action"] = "would_clawback"
        return info

    # Void pending claimable for this reward key.
    ClaimableReward.objects.filter(
        idempotency_key=f"claimable:ref:{reward.order_id}:{reward.kind}",
        status=ClaimableReward.STATUS_PENDING,
    ).update(status=ClaimableReward.STATUS_VOID)

    # Ledger credit may be ledger:ref:... or claim:N from orphan settle.
    credit = (
        RewardLedgerEntry.objects.filter(
            idempotency_key=f"ledger:ref:{reward.order_id}:{reward.kind}"
        ).first()
        or RewardLedgerEntry.objects.filter(
            referral_reward_id=reward.id,
            entry_type=RewardLedgerEntry.CREDIT,
        ).first()
    )
    if credit is not None:
        debit_info = _debit_clawback(
            user=reward.beneficiary,
            amount=Decimal(credit.amount),
            idempotency_key=key,
            metadata={
                "referral_reward_id": reward.id,
                "kind": reward.kind,
                "order_id": str(reward.order_id),
                "credit_idempotency_key": credit.idempotency_key,
            },
        )
        info["ledger"] = debit_info
    else:
        info["ledger"] = {"ok": True, "debited": "0", "skipped": "no_credit"}

    reward.delete()
    info["action"] = "clawed_back_and_deleted"
    return info


def clawback_rewards_for_invalid_edge(
    *,
    invitee: User,
    referrer: User,
    dry_run: bool,
) -> dict[str, Any]:
    """Claw purchase % / invitee-stage Stars earned from this impossible edge."""
    # Referrer % paid to the (invalid) newer "referrer" from invitee's buys.
    referrer_rows = list(
        ReferralReward.objects.filter(
            kind=ReferralReward.KIND_REFERRER,
            beneficiary_id=referrer.id,
            source_user_id=invitee.id,
        )
    )
    # Invitee stage bonuses the older user got only because referred_by was set wrongly.
    invitee_rows = list(
        ReferralReward.objects.filter(
            kind=ReferralReward.KIND_INVITEE_STAGE,
            beneficiary_id=invitee.id,
            source_user_id=invitee.id,
        )
    )
    clawed = []
    for row in referrer_rows + invitee_rows:
        clawed.append(_clawback_referral_reward_row(row, dry_run=dry_run))
    return {
        "invitee_id": invitee.id,
        "referrer_id": referrer.id,
        "referral_rewards": clawed,
    }


def repair_invite_task_overclaims(
    *,
    user: User,
    dry_run: bool,
    clearing_invitee_ids: set[int] | None = None,
) -> list[dict[str, Any]]:
    """If invite tasks were completed thanks to invalid invites, void/claw and reset progress."""
    clearing = clearing_invitee_ids or set()
    # Count only edges that remain after this repair (dry-run must exclude too).
    actual = (
        User.objects.filter(referred_by_id=user.id)
        .exclude(id__in=clearing)
        .count()
    )
    defs = TaskDefinition.objects.filter(
        is_enabled=True,
        metric=TaskDefinition.METRIC_INVITE_COUNT,
        cadence=TaskDefinition.CADENCE_ONCE,
    )
    out: list[dict[str, Any]] = []
    for definition in defs:
        target = max(1, int(definition.target_count or 1))
        row = UserTaskProgress.objects.filter(
            user_id=user.id,
            definition_id=definition.id,
            period_key="",
        ).first()
        if row is None:
            continue
        if row.status == UserTaskProgress.STATUS_ACTIVE and int(row.progress) <= actual:
            continue
        if actual >= target and row.status in {
            UserTaskProgress.STATUS_COMPLETED,
            UserTaskProgress.STATUS_CLAIMED,
        }:
            # Still legitimately earned.
            if int(row.progress) != actual:
                if not dry_run:
                    row.progress = actual
                    row.save(update_fields=["progress", "updated_at"])
            continue

        # Over-claimed / over-completed relative to real invite count.
        info: dict[str, Any] = {
            "user_id": user.id,
            "task_code": definition.code,
            "progress_id": row.id,
            "status": row.status,
            "progress": row.progress,
            "actual_invites": actual,
            "target": target,
        }
        claimable = ClaimableReward.objects.filter(
            idempotency_key=f"claimable:task:{row.id}"
        ).first()
        if dry_run:
            info["action"] = "would_reset_invite_task"
            if claimable:
                info["claimable_id"] = claimable.id
                info["claimable_status"] = claimable.status
                info["claimable_amount"] = str(claimable.amount)
            out.append(info)
            continue

        if claimable is not None:
            if claimable.status == ClaimableReward.STATUS_PENDING:
                claimable.status = ClaimableReward.STATUS_VOID
                claimable.save(update_fields=["status"])
                info["claimable"] = "voided_pending"
            elif claimable.status == ClaimableReward.STATUS_CLAIMED:
                credit = RewardLedgerEntry.objects.filter(
                    idempotency_key=f"claim:{claimable.id}"
                ).first()
                amt = Decimal(credit.amount) if credit else Decimal(claimable.amount)
                info["claimable"] = _debit_clawback(
                    user=user,
                    amount=amt,
                    idempotency_key=f"referral_clawback:task:{row.id}",
                    metadata={
                        "task_code": definition.code,
                        "progress_id": row.id,
                        "claimable_id": claimable.id,
                    },
                )
        row.progress = actual
        row.status = UserTaskProgress.STATUS_ACTIVE
        row.completed_at = None
        row.claimed_at = None
        row.save(
            update_fields=["progress", "status", "completed_at", "claimed_at", "updated_at"]
        )
        info["action"] = "reset_invite_task"
        out.append(info)
    return out


@transaction.atomic
def repair_invalid_referrals(*, dry_run: bool = True) -> dict[str, Any]:
    """Find impossible referred_by edges, claw rewards, clear links, fix invite tasks."""
    edges = iter_invalid_referral_edges()
    referrer_ids: set[int] = set()
    clearing_by_referrer: dict[int, set[int]] = {}
    edge_reports: list[dict[str, Any]] = []

    for invitee, referrer in edges:
        report = clawback_rewards_for_invalid_edge(
            invitee=invitee, referrer=referrer, dry_run=dry_run
        )
        report["invitee_username"] = invitee.telegram_username or invitee.username
        report["referrer_username"] = referrer.telegram_username or referrer.username
        report["invitee_joined"] = invitee.date_joined.isoformat()
        report["referrer_joined"] = referrer.date_joined.isoformat()
        if dry_run:
            report["clear_referred_by"] = "would_clear"
        else:
            invitee.referred_by = None
            invitee.save(update_fields=["referred_by"])
            report["clear_referred_by"] = "cleared"
        referrer_ids.add(referrer.id)
        clearing_by_referrer.setdefault(referrer.id, set()).add(invitee.id)
        edge_reports.append(report)

    task_reports: list[dict[str, Any]] = []
    # Always re-check invite tasks for affected referrers (and dry-run preview).
    for rid in sorted(referrer_ids):
        user = User.objects.filter(id=rid).first()
        if user is None:
            continue
        task_reports.extend(
            repair_invite_task_overclaims(
                user=user,
                dry_run=dry_run,
                clearing_invitee_ids=clearing_by_referrer.get(rid, set()),
            )
        )

    return {
        "ok": True,
        "dry_run": dry_run,
        "invalid_edges": len(edge_reports),
        "edges": edge_reports,
        "invite_tasks": task_reports,
        "repaired_at": timezone.now().isoformat(),
    }
