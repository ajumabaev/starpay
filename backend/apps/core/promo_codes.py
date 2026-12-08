"""Promo code validation and reward-balance redemption."""

from __future__ import annotations

import logging
import re
import secrets
import string
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from .exceptions import ClientError
from .models import PromoCode, PromoCodeRedemption, RewardLedgerEntry
from .rate_limit import allow_request
from .rewards import REWARD_ASSET, apply_reward_ledger_entry, get_or_create_reward_balance

logger = logging.getLogger(__name__)

User = get_user_model()

PROMO_CODE_LENGTH = 5
PROMO_CODE_PATTERN = re.compile(rf"^[A-Z0-9]{{{PROMO_CODE_LENGTH}}}$")

# Burst protection — over limit returns outcome=throttled (no error toast on client).
REDEEM_RATE_LIMIT = 12
REDEEM_WINDOW_SECONDS = 60

OUTCOME_CREDITED = "credited"
OUTCOME_THROTTLED = "throttled"


_PROMO_CODE_ALPHABET = string.ascii_uppercase + string.digits


def normalize_promo_code(raw: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", (raw or "").upper())[:PROMO_CODE_LENGTH]


def generate_unique_promo_code(*, max_attempts: int = 48) -> str:
    """Allocate a random 5-char code not present in ``PromoCode``."""
    for _ in range(max_attempts):
        code = "".join(secrets.choice(_PROMO_CODE_ALPHABET) for _ in range(PROMO_CODE_LENGTH))
        if not PromoCode.objects.filter(code=code).exists():
            return code
    raise RuntimeError("promo_code_allocation_failed")


def _redeem_rate_limit_key(user_id: int) -> str:
    return f"promo_redeem:user:{user_id}"


def _is_redeem_rate_limited(user: User) -> bool:
    return not allow_request(
        key=_redeem_rate_limit_key(user.id),
        max_requests=REDEEM_RATE_LIMIT,
        window_seconds=REDEEM_WINDOW_SECONDS,
    )


def _throttled_response(user: User) -> dict[str, str]:
    bal = get_or_create_reward_balance(user)
    return {
        "outcome": OUTCOME_THROTTLED,
        "stars_credited": "0",
        "reward_stars_available": str(bal.available),
    }


def _promo_time_blocked_reason(promo: PromoCode, *, now) -> str | None:
    if promo.ended_at is not None:
        return "ended"
    if promo.expires_at is not None and now >= promo.expires_at:
        return "expired"
    return None


def _serialize_redeem_result(*, stars_credited: int, user: User) -> dict[str, str]:
    bal = get_or_create_reward_balance(user)
    return {
        "outcome": OUTCOME_CREDITED,
        "stars_credited": str(int(stars_credited)),
        "reward_stars_available": str(bal.available),
    }


def _raise_already_used() -> None:
    raise ClientError(
        "PROMO_CODE_ALREADY_USED",
        "You have already used this promo code",
        400,
    )


def _user_already_redeemed_code(*, user_id: int, code: str) -> bool:
    return PromoCodeRedemption.objects.filter(user_id=user_id, promo_code__code=code).exists()


def redeem_promo_code(*, user: User, code: str) -> dict[str, str]:
    """Credit Stars reward balance when a promo code is valid and unused by this user."""
    normalized = normalize_promo_code(code)
    if not PROMO_CODE_PATTERN.fullmatch(normalized):
        raise ClientError("PROMO_CODE_INVALID", "Invalid promo code", 400)

    if _is_redeem_rate_limited(user):
        return _throttled_response(user)

    if _user_already_redeemed_code(user_id=user.id, code=normalized):
        _raise_already_used()

    return _redeem_promo_code_locked(user=user, normalized=normalized)


@transaction.atomic
def _redeem_promo_code_locked(*, user: User, normalized: str) -> dict[str, str]:
    try:
        promo = PromoCode.objects.select_for_update().get(code=normalized)
    except PromoCode.DoesNotExist:
        raise ClientError("PROMO_CODE_NOT_FOUND", "Promo code not found", 404)

    if PromoCodeRedemption.objects.filter(promo_code_id=promo.id, user_id=user.id).exists():
        _raise_already_used()

    now = timezone.now()
    blocked = _promo_time_blocked_reason(promo, now=now)
    if blocked == "ended":
        raise ClientError("PROMO_CODE_ENDED", "This promo code is no longer active", 400)
    if blocked == "expired":
        raise ClientError("PROMO_CODE_EXPIRED", "This promo code has expired", 400)
    if promo.max_redemptions is not None:
        used = PromoCodeRedemption.objects.filter(promo_code_id=promo.id).count()
        if used >= int(promo.max_redemptions):
            raise ClientError(
                "PROMO_CODE_EXHAUSTED",
                "This promo code has reached its use limit",
                400,
            )

    stars_amount = int(promo.stars_amount or 0)
    if stars_amount <= 0:
        logger.error("promo_code_misconfigured id=%s code=%s", promo.id, promo.code)
        raise ClientError("PROMO_CODE_NOT_FOUND", "Promo code not found", 404)

    ledger_key = f"promo_redeem:{promo.id}:{user.id}"

    try:
        redemption = PromoCodeRedemption.objects.create(
            promo_code=promo,
            user=user,
            stars_amount=stars_amount,
        )
    except IntegrityError:
        if PromoCodeRedemption.objects.filter(promo_code_id=promo.id, user_id=user.id).exists():
            _raise_already_used()
        raise

    entry = apply_reward_ledger_entry(
        user=user,
        entry_type=RewardLedgerEntry.CREDIT,
        amount=Decimal(stars_amount),
        reason=RewardLedgerEntry.REASON_PROMO_CODE,
        idempotency_key=ledger_key,
        asset_symbol=REWARD_ASSET,
        metadata={
            "promo_code_id": str(promo.id),
            "code": normalized,
            "redemption_id": str(redemption.id),
        },
    )
    PromoCodeRedemption.objects.filter(pk=redemption.pk).update(reward_ledger_entry_id=entry.id)
    PromoCode.objects.filter(pk=promo.pk).update(redemption_count=F("redemption_count") + 1)

    return _serialize_redeem_result(stars_credited=stars_amount, user=user)


@transaction.atomic
def admin_end_promo_code(*, promo_id: str, admin_user: User) -> PromoCode:
    promo = PromoCode.objects.select_for_update().get(pk=promo_id)
    if promo.ended_at is not None:
        return promo
    now = timezone.now()
    promo.ended_at = now
    promo.ended_by = admin_user
    promo.save(update_fields=["ended_at", "ended_by", "updated_at"])
    return promo