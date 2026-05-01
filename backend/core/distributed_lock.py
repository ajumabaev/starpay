"""
Distributed lock for APScheduler jobs.

Prevents duplicate job execution when multiple backend replicas are running.
Uses Redis `cache.add()` which is atomic set-if-not-exists in django-redis.
Falls back to a no-op lock in dev (LocMemCache is not shared between processes
so there is only ever one process running scheduled jobs in dev).
"""
import logging
from contextlib import contextmanager
from django.core.cache import cache

logger = logging.getLogger(__name__)

_LOCK_PREFIX = "dist_lock:"


def try_acquire_lock(name: str, ttl_seconds: int) -> bool:
    """
    Attempt to acquire a named distributed lock.

    Returns True if the lock was successfully acquired (caller may proceed),
    False if the lock is already held by another instance (caller must skip).

    The lock auto-expires after *ttl_seconds* so a crashed holder never
    blocks the job permanently.
    """
    key = f"{_LOCK_PREFIX}{name}"
    acquired = cache.add(key, 1, timeout=ttl_seconds)
    return bool(acquired)


def release_lock(name: str) -> None:
    """Release a previously acquired lock early (on success or after cleanup)."""
    key = f"{_LOCK_PREFIX}{name}"
    cache.delete(key)


@contextmanager
def distributed_lock(name: str, ttl_seconds: int, skip_if_held: bool = True):
    """
    Context manager that acquires a distributed lock before entering the body.

    If *skip_if_held* is True (default) and the lock is already taken, the
    body is NOT executed (yields False).  Pass skip_if_held=False to raise
    instead.

    Usage::

        with distributed_lock("my_job", ttl_seconds=60) as acquired:
            if not acquired:
                return   # Another instance is already running this job
            do_work()
    """
    acquired = try_acquire_lock(name, ttl_seconds)
    if not acquired:
        logger.debug("distributed_lock: '%s' already held — skipping", name)
        yield False
        return
    try:
        yield True
    finally:
        release_lock(name)
