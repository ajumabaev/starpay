"""Race-safe public sequential numbers (BuyOrder / SubscriptionOrder / CryptoOperation / SpendGiftClaim)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TypeVar

from django.db import connection, transaction
from django.db.utils import IntegrityError

from .exceptions import ClientError

logger = logging.getLogger(__name__)

T = TypeVar("T")

# Stable Postgres advisory lock keys (must stay constant across deploys).
LOCK_BUY_ORDER = 7_201_001
LOCK_SUBSCRIPTION_ORDER = 7_201_002
LOCK_CRYPTO_OPERATION = 7_201_003
LOCK_SPEND_GIFT_CLAIM = 7_201_004
LOCK_INVENTORY_HISTORY_EVENT = 7_201_005

_MAX_NUMBER_ATTEMPTS = 8


def advisory_xact_lock(lock_key: int) -> None:
    """Transaction-scoped advisory lock (no-op on backends without pg_advisory_xact_lock)."""
    vendor = connection.vendor
    if vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [int(lock_key)])


def next_number_for(model, *, lock_key: int) -> int:
    """Allocate max(number)+1 under an advisory lock (call inside an atomic block)."""
    advisory_xact_lock(lock_key)
    last = (
        model.objects.select_for_update()
        .order_by("-number")
        .values_list("number", flat=True)
        .first()
    )
    return int(last or 0) + 1


def create_with_unique_number(
    *,
    lock_key: int,
    allocate: Callable[[], int],
    create: Callable[[int], T],
    label: str = "record",
) -> T:
    """Create a row with a unique sequential number; retry on UniqueViolation.

    Uses nested savepoints so an IntegrityError does not abort an outer atomic block.
    ``allocate`` must take the advisory lock (e.g. via ``next_number_for``).
    """
    last_error: Exception | None = None
    for attempt in range(1, _MAX_NUMBER_ATTEMPTS + 1):
        try:
            with transaction.atomic():
                number = allocate()
                return create(number)
        except IntegrityError as exc:
            last_error = exc
            logger.warning(
                "number_collision retry label=%s attempt=%s err=%s",
                label,
                attempt,
                str(exc)[:160],
            )
            continue
    raise ClientError(
        "OPERATION_BUSY",
        "Could not allocate a unique number — try again",
        503,
    ) from last_error
