"""Redis sliding-window rate limits — shared across gunicorn workers."""

from __future__ import annotations

import time

from django.conf import settings

from .event_bus import get_redis


def allow_request(*, key: str, max_requests: int, window_seconds: int) -> bool:
    """Return True when the request is within limits."""
    if max_requests <= 0:
        return True
    now = time.time()
    bucket_key = f"starpay:rl:{key}"
    try:
        client = get_redis()
        pipe = client.pipeline()
        pipe.zremrangebyscore(bucket_key, 0, now - window_seconds)
        member = f"{now:.6f}"
        pipe.zadd(bucket_key, {member: now})
        pipe.zcard(bucket_key)
        pipe.expire(bucket_key, window_seconds + 5)
        _, _, count, _ = pipe.execute()
        return int(count) <= max_requests
    except Exception:
        # Fail open — never block legit users because Redis blipped.
        return True
