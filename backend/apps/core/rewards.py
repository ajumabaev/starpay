"""Referral rewards + reward-balance ledger + CryptoOperation withdraw.

Accrual math: reward_stars = base_stars * percent / 100 (ROUND_DOWN).
For Stars buys, base_stars = amount_crypto. For Premium, amount_crypto is months —
base is Stars-equivalent of amount_usdt_charged at the live Fragment Stars unit price.
BuyOrder is never used for withdraws — that is CryptoOperation.
"""

from __future__ import annotations

import logging
import secrets
from decimal import Decimal, ROUND_DOWN
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import Count, Sum
from django.utils import timezone

from .domain_events import CRYPTO_OPERATION_STATUS_CHANGED, REWARD_BALANCE_CHANGED, REWARD_CLAIMED
from .event_bus import publish_user_event
from .exceptions import ClientError
from .models import (
    AppConfigSingleton,
    BuyOrder,
    ClaimableReward,
    CryptoOperation,
    ReferralReward,
    RewardBalance,
    RewardLedgerEntry,
    User,
)

logger = logging.getLogger(__name__)

REWARD_ASSET = "STARS"
REWARD_DECIMALS = Decimal("1")  # whole Stars
MAX_REFERRAL_PERCENT = Decimal("50")

# ClientError codes that mean payout definitely failed — safe to refund even with external_id.
_TERMINAL_WITHDRAW_ERROR_CODES = frozenset(
    {
        "REWARD_WITHDRAW_FAILED",
        "AMOUNT_TOO_SMALL",
        "LIVE_EXECUTION_REQUIRED",
        "TREASURY_NOT_FUNDED",
        "INVALID_RECIPIENT",
    }
)


def _is_terminal_withdraw_error(code: str) -> bool:
    if code in _TERMINAL_WITHDRAW_ERROR_CODES:
        return True
    if code.startswith("FRAGMENT_") or code.startswith("INSUFFICIENT_"):
        return True
    return False


def _clamp_percent(raw: Decimal | int | str | None, default: Decimal) -> Decimal:
    try:
        value = Decimal(str(raw if raw is not None else default))
    except Exception:  # noqa: BLE001
        value = default
    if value < 0:
        return Decimal("0")
    if value > MAX_REFERRAL_PERCENT:
        return MAX_REFERRAL_PERCENT
    return value.quantize(Decimal("0.01"))


def compute_reward_stars(base_amount: Decimal, percent: Decimal) -> Decimal:
    """Percent of purchased STARS, never over-credit (ROUND_DOWN)."""
    base = Decimal(base_amount)
    pct = Decimal(percent)
    if base <= 0 or pct <= 0:
        return Decimal("0")
    return (base * pct / Decimal("100")).quantize(REWARD_DECIMALS, rounding=ROUND_DOWN)


# Alias for any leftover callers from the GRAM-era copy.
compute_reward_gram = compute_reward_stars


def _order_product_type(order: BuyOrder) -> str:
    meta = order.metadata or {}
    product = str(meta.get("product_type") or "").strip().lower()
    if product:
        return product
    symbol = ""
    if order.asset_id:
        try:
            symbol = str(order.asset.symbol or "").upper()
        except Exception:  # noqa: BLE001
            symbol = ""
    if symbol == "PREMIUM":
        return "premium"
    if symbol == "GIFTS":
        return "gifts"
    if symbol == "NFT":
        return "nft"
    return "stars"


def referral_base_stars(order: BuyOrder) -> Decimal:
    """Stars base for referral % — Stars qty, or Premium/Gifts/NFT USDT→Stars equivalent."""
    product = _order_product_type(order)
    if product not in {"premium", "gifts", "nft"}:
        return Decimal(order.amount_crypto or 0)

    charged = Decimal(order.amount_usdt_charged or 0)
    if charged <= 0:
        return Decimal("0")

    from .fragment_client import get_stars_usd_price

    sample_qty = 100
    sample_usd = Decimal(get_stars_usd_price(sample_qty) or 0)
    if sample_usd <= 0:
        return Decimal("0")
    unit = sample_usd / Decimal(sample_qty)
    if unit <= 0:
        return Decimal("0")
    return (charged / unit).quantize(REWARD_DECIMALS, rounding=ROUND_DOWN)


def get_or_create_reward_balance(user: User, asset_symbol: str = REWARD_ASSET) -> RewardBalance:
    bal, _ = RewardBalance.objects.get_or_create(
        user=user,
        asset_symbol=asset_symbol.upper(),
        defaults={
            "available": Decimal("0"),
            "lifetime_earned": Decimal("0"),
            "lifetime_withdrawn": Decimal("0"),
        },
    )
    return bal


@transaction.atomic
def apply_reward_ledger_entry(
    *,
    user: User,
    entry_type: str,
    amount: Decimal,
    reason: str,
    idempotency_key: str,
    asset_symbol: str = REWARD_ASSET,
    metadata: dict | None = None,
    referral_reward: ReferralReward | None = None,
    crypto_operation: CryptoOperation | None = None,
    claimable_reward: ClaimableReward | None = None,
) -> RewardLedgerEntry:
    """Idempotent credit/debit against RewardBalance (row-locked)."""
    existing = RewardLedgerEntry.objects.filter(idempotency_key=idempotency_key).first()
    if existing:
        return existing

    amount = Decimal(amount)
    if amount <= 0:
        raise ClientError("INVALID_AMOUNT", "Amount must be positive", 400)
    if entry_type not in {RewardLedgerEntry.CREDIT, RewardLedgerEntry.DEBIT}:
        raise ClientError("INVALID_AMOUNT", "Invalid ledger entry type", 400)

    symbol = (asset_symbol or REWARD_ASSET).upper()
    bal, _ = RewardBalance.objects.select_for_update().get_or_create(
        user_id=user.id,
        asset_symbol=symbol,
        defaults={
            "available": Decimal("0"),
            "lifetime_earned": Decimal("0"),
            "lifetime_withdrawn": Decimal("0"),
        },
    )

    if entry_type == RewardLedgerEntry.DEBIT and reason != RewardLedgerEntry.REASON_ADMIN_ADJUST:
        from .nft_inventory_admin import user_reward_balance_frozen

        if user_reward_balance_frozen(user):
            raise ClientError("REWARD_BALANCE_FROZEN", "Reward balance is frozen", 403)

    if entry_type == RewardLedgerEntry.DEBIT and bal.available < amount:
        raise ClientError("INSUFFICIENT_REWARD_BALANCE", "Not enough reward balance", 400)

    if entry_type == RewardLedgerEntry.CREDIT:
        bal.available = bal.available + amount
        if reason in {
            RewardLedgerEntry.REASON_REFERRER,
            RewardLedgerEntry.REASON_INVITEE_STAGE,
            RewardLedgerEntry.REASON_ADMIN_ADJUST,
            RewardLedgerEntry.REASON_CLAIM,
            RewardLedgerEntry.REASON_NFT_SALE,
            RewardLedgerEntry.REASON_BALANCE_TOPUP,
            RewardLedgerEntry.REASON_GIFT_ORDER_REFUND,
            RewardLedgerEntry.REASON_PRIZE_LEADERBOARD,
            RewardLedgerEntry.REASON_PROMO_CODE,
        }:
            bal.lifetime_earned = bal.lifetime_earned + amount
        # WITHDRAW_REFUND only restores available — lifetime_withdrawn is bumped on complete only.
    else:
        bal.available = bal.available - amount
        # WITHDRAW debit is a hold on available; lifetime_withdrawn updates on STATUS_COMPLETED.
        if reason == RewardLedgerEntry.REASON_ADMIN_ADJUST:
            pass

    bal.save(update_fields=["available", "lifetime_earned", "lifetime_withdrawn", "updated_at"])

    entry = RewardLedgerEntry.objects.create(
        user_id=user.id,
        entry_type=entry_type,
        asset_symbol=symbol,
        amount=amount,
        reason=reason,
        idempotency_key=idempotency_key,
        referral_reward=referral_reward,
        crypto_operation=crypto_operation,
        claimable_reward=claimable_reward,
        metadata=metadata or {},
    )
    publish_user_event(
        user.id,
        REWARD_BALANCE_CHANGED,
        data={
            "asset_symbol": symbol,
            "available": str(bal.available),
            "amount": str(amount),
            "entry_type": entry_type,
            "reason": reason,
        },
    )
    return entry


@transaction.atomic
def admin_adjust_reward_balance(
    *,
    user: User,
    entry_type: str,
    amount: Decimal,
    note: str = "",
    admin_username: str = "",
    operation_id: str = "",
    asset_symbol: str = REWARD_ASSET,
) -> RewardLedgerEntry:
    """Manual STARS reward credit/debit from Django admin (idempotent per operation_id)."""
    amount = Decimal(amount)
    if amount != amount.to_integral_value():
        raise ClientError("INVALID_AMOUNT", "Amount must be a whole number of Stars", 400)
    amount = amount.quantize(REWARD_DECIMALS, rounding=ROUND_DOWN)
    if amount <= 0:
        raise ClientError("INVALID_AMOUNT", "Amount must be a positive whole number of Stars", 400)
    if entry_type not in {RewardLedgerEntry.CREDIT, RewardLedgerEntry.DEBIT}:
        raise ClientError("INVALID_AMOUNT", "Invalid adjustment type", 400)
    operation_token = (operation_id or secrets.token_hex(16)).strip()
    key = f"admin_reward:{user.id}:{operation_token}"
    return apply_reward_ledger_entry(
        user=user,
        entry_type=entry_type,
        amount=amount,
        reason=RewardLedgerEntry.REASON_ADMIN_ADJUST,
        idempotency_key=key,
        asset_symbol=asset_symbol,
        metadata={
            "note": (note or "")[:200],
            "admin_username": (admin_username or "")[:64],
        },
    )


def create_claimable_reward(
    *,
    user: User,
    amount: Decimal,
    source_type: str,
    idempotency_key: str,
    source_id: str = "",
    title: str = "",
    asset_symbol: str = REWARD_ASSET,
    metadata: dict | None = None,
) -> ClaimableReward:
    """Idempotent pending grant — does not touch RewardBalance until claim."""
    existing = ClaimableReward.objects.filter(idempotency_key=idempotency_key).first()
    if existing:
        return existing
    amount = Decimal(amount)
    if amount <= 0:
        raise ClientError("INVALID_AMOUNT", "Amount must be positive", 400)
    try:
        return ClaimableReward.objects.create(
            user=user,
            asset_symbol=(asset_symbol or REWARD_ASSET).upper(),
            amount=amount,
            status=ClaimableReward.STATUS_PENDING,
            source_type=source_type,
            source_id=(source_id or "")[:128],
            idempotency_key=idempotency_key,
            title=(title or "")[:128],
            metadata=metadata or {},
        )
    except IntegrityError:
        existing = ClaimableReward.objects.filter(idempotency_key=idempotency_key).first()
        if existing:
            return existing
        raise


@transaction.atomic
def claim_rewards(*, user: User, ids: list[int] | None = None) -> dict[str, Any]:
    """Move pending ClaimableReward rows into RewardBalance (idempotent per row)."""
    qs = ClaimableReward.objects.select_for_update().filter(
        user_id=user.id,
        status=ClaimableReward.STATUS_PENDING,
    )
    if ids:
        qs = qs.filter(id__in=ids)
    rows = list(qs.order_by("id"))
    claimed: list[dict[str, Any]] = []
    total = Decimal("0")
    now = timezone.now()
    for row in rows:
        apply_reward_ledger_entry(
            user=user,
            entry_type=RewardLedgerEntry.CREDIT,
            amount=row.amount,
            reason=RewardLedgerEntry.REASON_CLAIM,
            idempotency_key=f"claim:{row.id}",
            asset_symbol=row.asset_symbol,
            claimable_reward=row,
            metadata={
                "claimable_id": row.id,
                "source_type": row.source_type,
                "source_id": row.source_id,
            },
        )
        row.status = ClaimableReward.STATUS_CLAIMED
        row.claimed_at = now
        row.save(update_fields=["status", "claimed_at"])
        if row.source_type == ClaimableReward.SOURCE_TASK and row.source_id:
            from .models import UserTaskProgress

            try:
                progress_id = int(row.source_id)
            except (TypeError, ValueError):
                progress_id = -1
            UserTaskProgress.objects.filter(
                id=progress_id,
                user_id=user.id,
                status=UserTaskProgress.STATUS_COMPLETED,
            ).update(status=UserTaskProgress.STATUS_CLAIMED, claimed_at=now)
        claimed.append(
            {
                "id": row.id,
                "amount": str(row.amount),
                "asset_symbol": row.asset_symbol,
                "source_type": row.source_type,
            }
        )
        total += row.amount
    bal = get_or_create_reward_balance(user)
    bal.refresh_from_db()
    if claimed:
        publish_user_event(
            user.id,
            REWARD_CLAIMED,
            data={
                "claimed_count": len(claimed),
                "claimed_total": str(total),
                "asset_symbol": REWARD_ASSET,
                "available": str(bal.available),
                "items": claimed,
            },
        )
    return {
        "claimed_count": len(claimed),
        "claimed_total": str(total),
        "available": str(bal.available),
        "items": claimed,
    }


def list_claimable(*, user: User, page: int = 1, page_size: int = 20) -> dict[str, Any]:
    qs = ClaimableReward.objects.filter(user=user, status=ClaimableReward.STATUS_PENDING).order_by(
        "-created_at"
    )
    total_count = qs.count()
    page = max(int(page or 1), 1)
    page_size = max(1, min(int(page_size or 20), 50))
    rows = list(qs[(page - 1) * page_size : page * page_size])
    total_amount = (
        ClaimableReward.objects.filter(user=user, status=ClaimableReward.STATUS_PENDING).aggregate(
            v=Sum("amount")
        )["v"]
        or Decimal("0")
    )
    return {
        "page": page,
        "page_size": page_size,
        "total": total_count,
        "total_amount": str(total_amount),
        "items": [
            {
                "id": r.id,
                "amount": str(r.amount),
                "asset_symbol": r.asset_symbol,
                "source_type": r.source_type,
                "title": r.title,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ],
    }


def _ledger_reason_for_referral_kind(kind: str) -> str:
    if kind == ReferralReward.KIND_REFERRER:
        return RewardLedgerEntry.REASON_REFERRER
    return RewardLedgerEntry.REASON_INVITEE_STAGE


def _apply_referral_ledger_credit(*, beneficiary: User, reward: ReferralReward, key: str) -> None:
    """Credit available immediately (idempotent). Close any legacy pending claimable for this key."""
    apply_reward_ledger_entry(
        user=beneficiary,
        entry_type=RewardLedgerEntry.CREDIT,
        amount=reward.amount_stars,
        reason=_ledger_reason_for_referral_kind(reward.kind),
        idempotency_key=f"ledger:{key}",
        referral_reward=reward,
        metadata={
            "order_id": str(reward.order_id),
            "kind": reward.kind,
            "stage": reward.stage,
            "percent": str(reward.percent),
        },
    )
    now = timezone.now()
    ClaimableReward.objects.filter(
        idempotency_key=f"claimable:{key}",
        status=ClaimableReward.STATUS_PENDING,
    ).update(status=ClaimableReward.STATUS_CLAIMED, claimed_at=now)


def _settle_orphan_referral_claimables(user: User) -> None:
    """Claim leftover referral claimables that never got a ledger:ref credit (pre-auto-credit rows)."""
    pending = list(
        ClaimableReward.objects.select_for_update()
        .filter(
            user_id=user.id,
            status=ClaimableReward.STATUS_PENDING,
            source_type__in=(ClaimableReward.SOURCE_REFERRER, ClaimableReward.SOURCE_INVITEE),
        )
        .order_by("id")
    )
    if not pending:
        return
    orphan_ids: list[int] = []
    for row in pending:
        # New path uses ledger:ref:{order}:{kind}; claimable key is claimable:ref:...
        meta_key = (row.idempotency_key or "").removeprefix("claimable:")
        if meta_key and RewardLedgerEntry.objects.filter(idempotency_key=f"ledger:{meta_key}").exists():
            ClaimableReward.objects.filter(id=row.id, status=ClaimableReward.STATUS_PENDING).update(
                status=ClaimableReward.STATUS_CLAIMED,
                claimed_at=timezone.now(),
            )
            continue
        orphan_ids.append(row.id)
    if orphan_ids:
        claim_rewards(user=user, ids=orphan_ids)


def _credit_referral_reward(
    *,
    beneficiary: User,
    source_user: User,
    order: BuyOrder,
    kind: str,
    stage: int | None,
    percent: Decimal,
    base_amount: Decimal,
) -> ReferralReward | None:
    amount = compute_reward_stars(base_amount, percent)
    if amount <= 0:
        return None

    key = f"ref:{order.id}:{kind}"
    existing = ReferralReward.objects.filter(idempotency_key=key).first()
    if existing:
        _apply_referral_ledger_credit(beneficiary=beneficiary, reward=existing, key=key)
        return existing

    try:
        reward = ReferralReward.objects.create(
            beneficiary=beneficiary,
            source_user=source_user,
            order=order,
            kind=kind,
            stage=stage,
            percent=percent,
            base_amount_stars=base_amount,
            amount_stars=amount,
            idempotency_key=key,
        )
    except IntegrityError:
        reward = ReferralReward.objects.filter(idempotency_key=key).first()
        if not reward:
            raise
        return _credit_referral_reward(
            beneficiary=beneficiary,
            source_user=source_user,
            order=order,
            kind=kind,
            stage=stage,
            percent=percent,
            base_amount=base_amount,
        )

    _apply_referral_ledger_credit(beneficiary=beneficiary, reward=reward, key=key)
    return reward


@transaction.atomic
def accrue_referral_rewards(order_id: str) -> dict[str, Any]:
    """Credit referrer + invitee stage bonuses for a completed buy (idempotent)."""
    order = (
        BuyOrder.objects.select_for_update(of=("self",))
        .select_related("user")
        .filter(id=order_id)
        .first()
    )
    if not order:
        return {"ok": False, "error": "not_found"}
    if order.status != BuyOrder.STATUS_COMPLETED or order.dry_run:
        return {"ok": True, "skipped": True, "reason": "not_eligible"}

    from .services import get_or_create_app_config

    cfg = get_or_create_app_config()
    if not cfg.referral_enabled:
        return {"ok": True, "skipped": True, "reason": "disabled"}

    buyer = order.user
    # Lock invitee row so concurrent completes cannot assign the same stage twice.
    buyer = User.objects.select_for_update().get(id=buyer.id)
    # Load referrer separately — nullable FK breaks select_for_update + select_related.
    referrer = None
    if buyer.referred_by_id:
        referrer = User.objects.select_for_update().filter(id=buyer.referred_by_id).first()
    base = referral_base_stars(order)
    created: list[str] = []

    # Invitee stages 1–3 + referrer % only when buyer was invited.
    # Existing orphan stage rows are not clawed back — gate applies to future accruals only.
    if referrer is not None and referrer.id != buyer.id:
        prior_stages = (
            ReferralReward.objects.filter(
                source_user_id=buyer.id,
                kind=ReferralReward.KIND_INVITEE_STAGE,
            )
            .exclude(order_id=order.id)
            .count()
        )
        if prior_stages < 3:
            stage = prior_stages + 1
            percent_map = {
                1: cfg.referral_invitee_percent_1,
                2: cfg.referral_invitee_percent_2,
                3: cfg.referral_invitee_percent_3,
            }
            pct = _clamp_percent(percent_map[stage], Decimal("0"))
            if pct > 0:
                row = _credit_referral_reward(
                    beneficiary=buyer,
                    source_user=buyer,
                    order=order,
                    kind=ReferralReward.KIND_INVITEE_STAGE,
                    stage=stage,
                    percent=pct,
                    base_amount=base,
                )
                if row:
                    created.append(f"invitee_stage_{stage}")

        pct = _clamp_percent(cfg.referral_referrer_percent, Decimal("5"))
        if pct > 0:
            row = _credit_referral_reward(
                beneficiary=referrer,
                source_user=buyer,
                order=order,
                kind=ReferralReward.KIND_REFERRER,
                stage=None,
                percent=pct,
                base_amount=base,
            )
            if row:
                created.append("referrer")

    _settle_orphan_referral_claimables(buyer)
    if referrer is not None and referrer.id != buyer.id:
        _settle_orphan_referral_claimables(referrer)

    return {"ok": True, "created": created, "order_id": str(order.id)}


def schedule_referral_accrual(order_id: str, *, dry_run: bool = False) -> None:
    """Run after BuyOrder completion commits; never blocks completion on failure."""
    if dry_run:
        return

    def _run() -> None:
        try:
            accrue_referral_rewards(str(order_id))
        except Exception:  # noqa: BLE001
            logger.exception("referral_accrual_failed order=%s — enqueue retry", order_id)
            from .tasks import accrue_referral_rewards_task

            accrue_referral_rewards_task.delay(str(order_id))

    transaction.on_commit(_run)


def next_crypto_operation_number() -> int:
    from .numbering import LOCK_CRYPTO_OPERATION, next_number_for
    from .models import CryptoOperation

    return next_number_for(CryptoOperation, lock_key=LOCK_CRYPTO_OPERATION)


def _stars_asset():
    from .models import Asset

    return Asset.objects.filter(symbol__iexact=REWARD_ASSET).first()


def effective_reward_withdraw_min(_cfg: AppConfigSingleton | None = None) -> Decimal:
    """Same Stars floor as home buy: asset ``min_buy_amount`` clamped to Fragment bounds."""
    from .services import stars_bounds

    asset = _stars_asset()
    if asset is None:
        return Decimal("0")
    lo, _ = stars_bounds(asset)
    return Decimal(lo)


def effective_reward_withdraw_max() -> Decimal:
    """Same Stars ceiling as home buy: asset ``max_buy_amount`` clamped to Fragment bounds."""
    from .services import stars_bounds

    asset = _stars_asset()
    if asset is None:
        return Decimal("0")
    _, hi = stars_bounds(asset)
    return Decimal(hi) if hi > 0 else Decimal("0")


@transaction.atomic
def create_reward_withdraw(
    *,
    user: User,
    amount: Decimal,
    destination_address: str,
    idempotency_key: str,
    client_fingerprint: dict | None = None,
) -> CryptoOperation:
    from . import fragment_client
    from .services import get_or_create_app_config

    cfg = get_or_create_app_config()
    if not cfg.reward_withdraw_enabled:
        raise ClientError("REWARD_WITHDRAW_DISABLED", "Reward withdrawals are temporarily unavailable", 503)

    from .risk.constants import DECISION_HOLD
    from .risk.fingerprint import (
        KIND_CREATE_WITHDRAW,
        attach_to_metadata,
        persist_action_snapshot,
    )
    from .risk.gates import enforce_create_withdraw, mark_risk_hold_inherited

    username = fragment_client.normalize_username(destination_address)
    amount = Decimal(amount).quantize(REWARD_DECIMALS, rounding=ROUND_DOWN)
    if amount <= 0:
        raise ClientError("INVALID_AMOUNT", "Amount must be positive", 400)

    decision = enforce_create_withdraw(
        user=user, amount_stars=amount, fingerprint=client_fingerprint
    )

    min_amount = effective_reward_withdraw_min()
    if amount < min_amount:
        raise ClientError(
            "AMOUNT_TOO_SMALL",
            f"Minimum withdraw is {min_amount} Stars",
            400,
        )

    max_amount = effective_reward_withdraw_max()
    if max_amount > 0 and amount > max_amount:
        raise ClientError(
            "AMOUNT_TOO_LARGE",
            f"Maximum withdraw is {max_amount} Stars",
            400,
        )

    key = (idempotency_key or "").strip() or f"rw:{user.id}:{secrets.token_hex(12)}"
    existing = CryptoOperation.objects.filter(idempotency_key=key).first()
    if existing:
        return existing

    from .numbering import LOCK_CRYPTO_OPERATION, create_with_unique_number, next_number_for

    def _allocate() -> int:
        return next_number_for(CryptoOperation, lock_key=LOCK_CRYPTO_OPERATION)

    def _create(number: int) -> CryptoOperation:
        return CryptoOperation.objects.create(
            number=number,
            user=user,
            op_type=CryptoOperation.OP_REWARD_WITHDRAW,
            status=CryptoOperation.STATUS_PENDING,
            provider="",
            asset_symbol=REWARD_ASSET,
            amount=amount,
            destination_address=username,
            idempotency_key=key,
            metadata={},
        )

    op = create_with_unique_number(
        lock_key=LOCK_CRYPTO_OPERATION,
        allocate=_allocate,
        create=_create,
        label="reward_withdraw",
    )
    if client_fingerprint:
        attach_to_metadata(op, client_fingerprint)
        persist_action_snapshot(
            user=user,
            kind=KIND_CREATE_WITHDRAW,
            snapshot=client_fingerprint,
            subject=op,
        )
    if decision.decision == DECISION_HOLD:
        mark_risk_hold_inherited(op)
    apply_reward_ledger_entry(
        user=user,
        entry_type=RewardLedgerEntry.DEBIT,
        amount=amount,
        reason=RewardLedgerEntry.REASON_WITHDRAW,
        idempotency_key=f"reward_withdraw:{op.id}",
        crypto_operation=op,
        metadata={"destination_address": username},
    )
    return op


def _bump_lifetime_withdrawn(op: CryptoOperation) -> None:
    """Increment lifetime_withdrawn once when op completes (hold already debited available)."""
    bal, _ = RewardBalance.objects.select_for_update().get_or_create(
        user_id=op.user_id,
        asset_symbol=(op.asset_symbol or REWARD_ASSET).upper(),
        defaults={
            "available": Decimal("0"),
            "lifetime_earned": Decimal("0"),
            "lifetime_withdrawn": Decimal("0"),
        },
    )
    meta = dict(op.metadata or {})
    if meta.get("lifetime_withdrawn_recorded"):
        return
    bal.lifetime_withdrawn = Decimal(bal.lifetime_withdrawn) + Decimal(op.amount)
    bal.save(update_fields=["lifetime_withdrawn", "updated_at"])
    meta["lifetime_withdrawn_recorded"] = True
    op.metadata = meta
    op.save(update_fields=["metadata", "updated_at"])


def _mark_op_failed(op: CryptoOperation, *, code: str, reason: str) -> None:
    """Operational withdraw errors → frozen with hold intact (no auto-refund)."""
    from .risk.freeze import FREEZE_SOURCE_SYSTEM, mark_op_frozen

    mark_op_frozen(
        op,
        code=(code or "REWARD_WITHDRAW_FAILED"),
        reason=(reason or "Withdrawal held for review"),
        source=FREEZE_SOURCE_SYSTEM,
    )


def _publish_crypto_operation_status(op: CryptoOperation) -> None:
    from .risk.freeze import client_op_status

    publish_user_event(
        op.user_id,
        CRYPTO_OPERATION_STATUS_CHANGED,
        data={
            "operation_id": str(op.id),
            "number": op.number,
            "status": client_op_status(op),
            "op_type": op.op_type,
            "amount": str(op.amount),
        },
    )


def _refund_withdraw(op: CryptoOperation) -> None:
    apply_reward_ledger_entry(
        user=op.user,
        entry_type=RewardLedgerEntry.CREDIT,
        amount=op.amount,
        reason=RewardLedgerEntry.REASON_WITHDRAW_REFUND,
        idempotency_key=f"reward_withdraw_refund:{op.id}",
        crypto_operation=op,
        metadata={"failure_code": op.failure_code},
    )


def execute_crypto_operation(operation_id: str) -> dict[str, Any]:
    """Submit reward_withdraw via Fragment Stars purchase (resume-safe)."""
    from .locks import try_named_lock

    with try_named_lock(f"crypto_op:{operation_id}", ttl_seconds=900) as owned:
        if not owned:
            logger.info("crypto_op_skipped_lock op=%s", operation_id)
            return {"ok": False, "error": "locked", "retry": True}
        return _execute_crypto_operation_locked(operation_id)


def _execute_crypto_operation_locked(operation_id: str) -> dict[str, Any]:
    """Submit reward_withdraw via Fragment Stars purchase (resume-safe)."""
    from . import fragment_client
    from .services import execution_enabled

    with transaction.atomic():
        op = (
            CryptoOperation.objects.select_for_update()
            .select_related("user")
            .filter(id=operation_id)
            .first()
        )
        if not op:
            return {"ok": False, "error": "not_found"}
        if op.status == CryptoOperation.STATUS_COMPLETED:
            return {"ok": True, "status": op.status, "already_done": True}
        if op.status == CryptoOperation.STATUS_FAILED:
            return {"ok": False, "error": "already_failed", "status": op.status}
        if op.status == CryptoOperation.STATUS_FROZEN:
            return {"ok": False, "error": "frozen", "status": op.status}
        if op.status == CryptoOperation.STATUS_CANCELLED:
            return {"ok": False, "error": "already_cancelled", "status": op.status}
        if op.op_type != CryptoOperation.OP_REWARD_WITHDRAW:
            return {"ok": False, "error": "unsupported_op"}

        from .risk.gates import gate_withdraw_execution

        if not gate_withdraw_execution(op):
            return {"ok": False, "error": "frozen", "status": CryptoOperation.STATUS_FROZEN}

        if not fragment_client.is_configured() or not execution_enabled():
            _mark_op_failed(
                op,
                code="LIVE_EXECUTION_REQUIRED",
                reason="Live execution is disabled or Fragment wallet is not configured",
            )
            return {"ok": False, "error": "LIVE_EXECUTION_REQUIRED"}

        op.status = CryptoOperation.STATUS_SUBMITTING
        op.provider = CryptoOperation.PROVIDER_FRAGMENT
        op.save(update_fields=["status", "provider", "updated_at"])

    external_id = (op.external_id or "").strip()

    try:
        if not external_id:
            from .partner_signer import main_wallet

            with main_wallet():
                result = fragment_client.purchase_stars(
                    username=op.destination_address,
                    quantity=int(op.amount),
                )
            external_id = (result.get("transaction_id") or "").strip()
            if external_id:
                CryptoOperation.objects.filter(id=op.id).update(
                    external_id=external_id,
                    provider=CryptoOperation.PROVIDER_FRAGMENT,
                    updated_at=timezone.now(),
                )
    except ClientError as exc:
        with transaction.atomic():
            locked = CryptoOperation.objects.select_for_update().select_related("user").get(id=op.id)
            if locked.status == CryptoOperation.STATUS_COMPLETED:
                return {"ok": True, "status": locked.status}
            in_flight = bool((locked.external_id or external_id or "").strip())
            # In-flight payout: do not refund unless the error is a known terminal failure.
            if in_flight and not _is_terminal_withdraw_error(exc.code):
                logger.warning(
                    "reward_withdraw_inflight op=%s code=%s — leave submitting for retry",
                    locked.id,
                    exc.code,
                )
                return {"ok": False, "error": exc.code, "retry": True}
            _mark_op_failed(locked, code=exc.code, reason=exc.client_message)
        try:
            from .ops_alerts import enqueue_ops_alert

            enqueue_ops_alert(
                f"Reward withdraw frozen op={op.id} user={op.user_id} code={exc.code}"
            )
        except Exception:  # noqa: BLE001
            logger.exception("ops_alert_reward_withdraw_failed")
        return {"ok": False, "error": exc.code}
    except Exception:  # noqa: BLE001
        logger.exception("reward_withdraw_crashed op=%s", op.id)
        with transaction.atomic():
            locked = CryptoOperation.objects.select_for_update().select_related("user").get(id=op.id)
            if locked.status == CryptoOperation.STATUS_COMPLETED:
                return {"ok": True, "status": locked.status}
            if locked.external_id or external_id:
                return {"ok": False, "error": "internal", "retry": True}
            _mark_op_failed(locked, code="REWARD_WITHDRAW_FAILED", reason="Withdrawal failed")
        return {"ok": False, "error": "internal"}

    with transaction.atomic():
        locked = CryptoOperation.objects.select_for_update().select_related("user").get(id=op.id)
        locked.status = CryptoOperation.STATUS_COMPLETED
        locked.external_id = external_id or locked.external_id
        locked.provider = CryptoOperation.PROVIDER_FRAGMENT
        locked.completed_at = timezone.now()
        locked.failure_code = ""
        locked.failure_reason = ""
        locked.save(
            update_fields=[
                "status",
                "external_id",
                "provider",
                "completed_at",
                "failure_code",
                "failure_reason",
                "updated_at",
            ]
        )
        _bump_lifetime_withdrawn(locked)
        _publish_crypto_operation_status(locked)
    try:
        from .risk.features import record_successful_money_settle

        record_successful_money_settle(
            user=op.user, kind="withdraw", amount_stars=Decimal(op.amount or 0)
        )
    except Exception:  # noqa: BLE001
        logger.exception("risk_settle_record_failed withdraw=%s", op.id)
    return {"ok": True, "status": CryptoOperation.STATUS_COMPLETED, "external_id": external_id}


def admin_cancel_crypto_operation(*, operation_id: str) -> dict[str, Any]:
    """Admin: cancel pending/submitting withdraw and refund the hold.

    Refuses when an external payout id already exists (money may be in flight).
    """
    from .locks import try_named_lock

    with try_named_lock(f"crypto_op:{operation_id}", ttl_seconds=60) as owned:
        if not owned:
            raise ClientError(
                "CRYPTO_OP_IN_PROGRESS",
                "Operation is locked — wait and retry",
                409,
            )
        return _admin_cancel_crypto_operation_locked(operation_id)


@transaction.atomic
def _admin_cancel_crypto_operation_locked(operation_id: str) -> dict[str, Any]:
    op = (
        CryptoOperation.objects.select_for_update()
        .select_related("user")
        .filter(id=operation_id)
        .first()
    )
    if not op:
        raise ClientError("CRYPTO_OP_NOT_FOUND", "Operation not found", 404)
    if op.status == CryptoOperation.STATUS_CANCELLED:
        return {"ok": True, "status": op.status, "already_done": True}
    if op.status == CryptoOperation.STATUS_COMPLETED:
        raise ClientError(
            "CRYPTO_OP_NOT_CANCELLABLE",
            "Completed operations cannot be cancelled",
            400,
        )
    if op.status == CryptoOperation.STATUS_FAILED:
        raise ClientError(
            "CRYPTO_OP_NOT_CANCELLABLE",
            "Failed operations were already refunded",
            400,
        )
    if op.status not in {
        CryptoOperation.STATUS_PENDING,
        CryptoOperation.STATUS_SUBMITTING,
        CryptoOperation.STATUS_FROZEN,
    }:
        raise ClientError(
            "CRYPTO_OP_NOT_CANCELLABLE",
            "Operation cannot be cancelled in its current state",
            400,
        )
    if op.op_type != CryptoOperation.OP_REWARD_WITHDRAW:
        raise ClientError(
            "CRYPTO_OP_NOT_CANCELLABLE",
            "Use Cancel top-up for balance top-ups — withdraw refund does not apply",
            400,
        )
    if (op.external_id or "").strip():
        raise ClientError(
            "CRYPTO_OP_IN_FLIGHT",
            "Payout already submitted on-chain — cannot cancel/refund safely",
            409,
        )

    op.status = CryptoOperation.STATUS_CANCELLED
    op.failure_code = "ADMIN_CANCELLED"
    op.failure_reason = "Cancelled by admin — balance refunded"
    meta = dict(op.metadata or {})
    meta["admin_cancelled"] = True
    meta["admin_cancelled_at"] = timezone.now().isoformat()
    op.metadata = meta
    op.save(
        update_fields=[
            "status",
            "failure_code",
            "failure_reason",
            "metadata",
            "updated_at",
        ]
    )
    _refund_withdraw(op)
    _publish_crypto_operation_status(op)
    return {"ok": True, "status": op.status, "refunded": True}


def admin_mark_crypto_operation_complete(*, operation_id: str) -> dict[str, Any]:
    """Admin: mark withdraw completed (manual on-chain send already done).

    Does not refund. Takes the same Redis lock as execute to avoid racing Celery.
    """
    from .locks import try_named_lock

    with try_named_lock(f"crypto_op:{operation_id}", ttl_seconds=60) as owned:
        if not owned:
            raise ClientError(
                "CRYPTO_OP_IN_PROGRESS",
                "Operation is locked — wait and retry",
                409,
            )
        return _admin_mark_crypto_operation_complete_locked(operation_id)


@transaction.atomic
def _admin_mark_crypto_operation_complete_locked(operation_id: str) -> dict[str, Any]:
    op = (
        CryptoOperation.objects.select_for_update()
        .select_related("user")
        .filter(id=operation_id)
        .first()
    )
    if not op:
        raise ClientError("CRYPTO_OP_NOT_FOUND", "Operation not found", 404)
    if op.status == CryptoOperation.STATUS_COMPLETED:
        return {"ok": True, "status": op.status, "already_done": True}
    if op.status in {CryptoOperation.STATUS_CANCELLED, CryptoOperation.STATUS_FAILED}:
        raise ClientError(
            "CRYPTO_OP_NOT_COMPLETABLE",
            "Cancelled/failed operations cannot be marked complete",
            400,
        )
    if op.status not in {
        CryptoOperation.STATUS_PENDING,
        CryptoOperation.STATUS_SUBMITTING,
        CryptoOperation.STATUS_FROZEN,
    }:
        raise ClientError(
            "CRYPTO_OP_NOT_COMPLETABLE",
            "Operation cannot be marked complete in its current state",
            400,
        )
    if op.op_type != CryptoOperation.OP_REWARD_WITHDRAW:
        raise ClientError(
            "CRYPTO_OP_NOT_COMPLETABLE",
            "Balance top-ups complete via payment webhook — do not force-complete here",
            400,
        )

    meta = dict(op.metadata or {})
    meta["admin_manual_complete"] = True
    meta["admin_manual_complete_at"] = timezone.now().isoformat()
    meta.pop("frozen_from_status", None)
    op.metadata = meta
    op.status = CryptoOperation.STATUS_COMPLETED
    op.completed_at = timezone.now()
    op.failure_code = ""
    op.failure_reason = ""
    op.frozen_at = None
    op.freeze_code = ""
    op.freeze_reason = ""
    op.freeze_source = ""
    op.save(
        update_fields=[
            "status",
            "completed_at",
            "failure_code",
            "failure_reason",
            "frozen_at",
            "freeze_code",
            "freeze_reason",
            "freeze_source",
            "metadata",
            "updated_at",
        ]
    )
    _bump_lifetime_withdrawn(op)
    _publish_crypto_operation_status(op)
    return {"ok": True, "status": op.status, "manual": True}


def serialize_reward_ledger_entry(entry: RewardLedgerEntry) -> dict[str, Any]:
    status = "completed"
    failure_code = ""
    failure_reason = ""
    op = entry.crypto_operation
    if op is not None:
        if op.status == CryptoOperation.STATUS_FAILED:
            status = "failed"
            failure_code = op.failure_code or ""
            failure_reason = op.failure_reason or ""
        elif op.status in {
            CryptoOperation.STATUS_PENDING,
            CryptoOperation.STATUS_SUBMITTING,
            CryptoOperation.STATUS_FROZEN,
        }:
            status = "pending"
    meta = entry.metadata if isinstance(entry.metadata, dict) else {}
    detail = str(meta.get("destination_address") or meta.get("detail") or "").strip()
    if not detail and op is not None:
        detail = (op.destination_address or "").strip()
    # Never leak internal failure/freeze codes via raw metadata.
    return {
        "id": entry.id,
        "entry_type": entry.entry_type,
        "asset_symbol": entry.asset_symbol,
        "amount": str(entry.amount),
        "reason": entry.reason,
        "created_at": entry.created_at.isoformat(),
        "status": status,
        "failure_code": failure_code or None,
        "failure_reason": failure_reason or None,
        "detail": detail or None,
    }


def serialize_crypto_operation(op: CryptoOperation) -> dict[str, Any]:
    from .risk.freeze import client_op_status
    from .risk.gates import user_risk_review_payload

    meta = op.metadata if isinstance(op.metadata, dict) else {}
    out: dict[str, Any] = {
        "id": str(op.id),
        "number": op.number,
        "op_type": op.op_type,
        "status": client_op_status(op),
        "asset_symbol": op.asset_symbol,
        "amount": str(op.amount),
        "destination_address": op.destination_address,
        "failure_code": None,
        "created_at": op.created_at.isoformat(),
        "completed_at": op.completed_at.isoformat() if op.completed_at else None,
    }
    review = user_risk_review_payload(op.user)
    if review.get("risk_review"):
        out["risk_review"] = True
        out["meta_safe"] = {"risk_review": True}
    return out


def referral_summary(user: User) -> dict[str, Any]:
    from .services import ensure_referral_code, get_or_create_app_config

    link = ensure_referral_code(user)
    cfg = get_or_create_app_config()
    bot = (cfg.bot_username or "").lstrip("@").strip()
    deep_link = f"https://t.me/{bot}?start={link.code}" if bot else None

    invitee_count = User.objects.filter(referred_by=user).count()
    earned = (
        ReferralReward.objects.filter(
            beneficiary=user,
            kind=ReferralReward.KIND_REFERRER,
        ).aggregate(v=Sum("amount_stars"))["v"]
        or Decimal("0")
    )
    invitee_earned = (
        ReferralReward.objects.filter(
            beneficiary=user,
            kind=ReferralReward.KIND_INVITEE_STAGE,
        ).aggregate(v=Sum("amount_stars"))["v"]
        or Decimal("0")
    )
    stages_completed = min(
        3,
        ReferralReward.objects.filter(
            source_user_id=user.id,
            kind=ReferralReward.KIND_INVITEE_STAGE,
        ).count(),
    )
    invitee_percents = [
        str(_clamp_percent(cfg.referral_invitee_percent_1, Decimal("0")).normalize()),
        str(_clamp_percent(cfg.referral_invitee_percent_2, Decimal("0")).normalize()),
        str(_clamp_percent(cfg.referral_invitee_percent_3, Decimal("0")).normalize()),
    ]
    bal = get_or_create_reward_balance(user)
    pct = _clamp_percent(cfg.referral_referrer_percent, Decimal("5"))
    return {
        "code": link.code,
        "deep_link": deep_link,
        "referral_enabled": bool(cfg.referral_enabled),
        "referrer_percent": str(pct.normalize()),
        "invitee_count": invitee_count,
        "lifetime_referrer_earned_stars": str(earned),
        "reward_stars_available": str(bal.available),
        "invitee_bonus": {
            "is_invitee": user.referred_by_id is not None,
            "stages_total": 3,
            "stages_completed": stages_completed,
            "percents": invitee_percents,
            "earned_stars": str(invitee_earned),
        },
    }


def referral_invitees(*, user: User, page: int, page_size: int) -> dict[str, Any]:
    qs = User.objects.filter(referred_by=user).order_by("-id")
    total = qs.count()
    rows = list(qs[(page - 1) * page_size : page * page_size])
    user_ids = [u.id for u in rows]
    stats = {
        row["source_user_id"]: row
        for row in ReferralReward.objects.filter(
            beneficiary=user,
            kind=ReferralReward.KIND_REFERRER,
            source_user_id__in=user_ids,
        )
        .values("source_user_id")
        .annotate(orders=Count("id"), earned=Sum("amount_stars"))
    }
    items = []
    for invitee in rows:
        st = stats.get(invitee.id) or {}
        first_name = (invitee.telegram_first_name or invitee.first_name or "").strip()
        last_name = (invitee.telegram_last_name or invitee.last_name or "").strip()
        full_name = " ".join(part for part in (first_name, last_name) if part)
        uname = (invitee.telegram_username or "").strip()
        display = full_name or (f"@{uname}" if uname else "User")
        items.append(
            {
                "first_name": first_name,
                "last_name": last_name,
                "display_name": display[:301],
                "completed_orders": int(st.get("orders") or 0),
                "earned_stars": str(st.get("earned") or Decimal("0")),
            }
        )
    return {"page": page, "page_size": page_size, "total": total, "items": items}
