"""Short-lived distributed locks on the shared Redis cache.

Used to make money-moving jobs single-flight: DB row locks only protect the
transactional parts, while broadcasts to MEXC / TON happen outside them.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import uuid4

from django.core.cache import cache

logger = logging.getLogger(__name__)

PREFIX = "core:lock:"


def _key(name: str) -> str:
    return f"{PREFIX}{name}"


@contextmanager
def try_named_lock(name: str, *, ttl_seconds: int = 900) -> Iterator[bool]:
    """Yield True when this process owns ``name``, False when someone else does.

    The TTL is a crash guard: it must outlive the longest run of the guarded
    job, otherwise a second worker could join a payout still in flight.
    """
    token = uuid4().hex
    key = _key(name)
    acquired = bool(cache.add(key, token, timeout=ttl_seconds))
    try:
        yield acquired
    finally:
        if acquired:
            try:
                if cache.get(key) == token:
                    cache.delete(key)
            except Exception:  # noqa: BLE001
                logger.warning("lock_release_failed name=%s", name)
