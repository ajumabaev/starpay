"""SSE stream of domain events for an authenticated user."""

from __future__ import annotations

import json
import logging
import secrets
import time
from collections.abc import Callable, Iterator

from django.conf import settings

from .event_bus import get_redis, leaderboard_events_channel, ops_events_channel, user_events_channel

logger = logging.getLogger(__name__)

HEARTBEAT_SECONDS = 15
LISTEN_TIMEOUT_SECONDS = 1.0
# Native EventSource retry. Kept long on purpose: the browser would replay the
# same (single-use lifetime) ticket URL, so the client reconnects itself with a
# freshly signed ticket well before this fires.
CLIENT_RETRY_MS = 30_000


def sse_max_duration() -> float:
    return float(getattr(settings, "SSE_MAX_DURATION_SECONDS", 55))


def iter_user_event_stream(user_id: int, *, heartbeat_seconds: float = HEARTBEAT_SECONDS) -> Iterator[str]:
    """Yield SSE frames until disconnect, error, or max duration.

    Presence is refreshed on connect + SSE heartbeats (TTL expiry handles leave).
    Do not mark_offline here — streams reconnect every ~max_duration and would flicker.
    """
    from .presence import touch_presence

    user_channel = user_events_channel(user_id)
    lb_channel = leaderboard_events_channel()
    limit = sse_max_duration()
    started = time.monotonic()
    touch_presence(user_id, source="sse")
    yield f"retry: {CLIENT_RETRY_MS}\n\n"
    yield _sse_event("connected", {"ok": True, "retry_ms": CLIENT_RETRY_MS})

    pubsub = None
    try:
        client = get_redis()
        pubsub = client.pubsub(ignore_subscribe_messages=True)
        pubsub.subscribe(user_channel, lb_channel)
        last_beat = time.monotonic()

        while True:
            if time.monotonic() - started >= limit:
                yield _sse_event("reconnect", {"ok": True, "reason": "max_duration"})
                break

            message = pubsub.get_message(timeout=LISTEN_TIMEOUT_SECONDS)
            if message and message.get("type") == "message":
                raw = message.get("data")
                if isinstance(raw, bytes):
                    raw = raw.decode("utf-8", errors="replace")
                if raw:
                    yield f"data: {raw}\n\n"
                    last_beat = time.monotonic()
                    continue

            now = time.monotonic()
            if now - last_beat >= heartbeat_seconds:
                touch_presence(user_id, source="sse")
                yield ": heartbeat\n\n"
                last_beat = now
    except GeneratorExit:
        raise
    except Exception:
        logger.debug("user_event_stream_ended", extra={"user_id": user_id}, exc_info=True)
        yield _sse_event("error", {"ok": False})
    finally:
        if pubsub is not None:
            try:
                pubsub.unsubscribe(user_channel, lb_channel)
                pubsub.close()
            except Exception:
                pass


OPS_SSE_SLOT_KEY = "starpay:ops:sse"
OPS_SSE_MAX_STREAMS = 2
OPS_SSE_LEASE_TTL_SECONDS = 60

_RELEASE_LEASE_LUA = """
if redis.call("get", KEYS[1]) == ARGV[1] then
    return redis.call("del", KEYS[1])
end
return 0
"""

_REFRESH_LEASE_LUA = """
if redis.call("get", KEYS[1]) == ARGV[1] then
    return redis.call("expire", KEYS[1], ARGV[2])
end
return 0
"""


def _ops_sse_slot_key(index: int) -> str:
    return f"{OPS_SSE_SLOT_KEY}:slot:{index}"


def _parse_ops_sse_lease(lease: object) -> tuple[str, str] | None:
    if not isinstance(lease, str) or "|" not in lease:
        return None
    key, token = lease.rsplit("|", 1)
    if not key.startswith(f"{OPS_SSE_SLOT_KEY}:slot:") or not token:
        return None
    return key, token


def acquire_ops_sse_slot() -> str | bool:
    """Reserve one of OPS_SSE_MAX_STREAMS lease slots. Never extends dead slots."""
    token = secrets.token_hex(8)
    try:
        client = get_redis()
        for idx in range(OPS_SSE_MAX_STREAMS):
            key = _ops_sse_slot_key(idx)
            if client.set(key, token, nx=True, ex=OPS_SSE_LEASE_TTL_SECONDS):
                return f"{key}|{token}"
        return False
    except Exception:
        logger.debug("ops_sse_slot_acquire_failed", exc_info=True)
        return False


def refresh_ops_sse_slot(lease: object) -> None:
    """Extend TTL for an active lease we still own. Never raises."""
    parsed = _parse_ops_sse_lease(lease)
    if parsed is None:
        return
    key, token = parsed
    try:
        client = get_redis()
        client.eval(_REFRESH_LEASE_LUA, 1, key, token, OPS_SSE_LEASE_TTL_SECONDS)
    except Exception:
        logger.debug("ops_sse_slot_refresh_failed", exc_info=True)


def release_ops_sse_slot(lease: object = None) -> None:
    """Release an ops SSE lease slot if we still own it. Never raises."""
    parsed = _parse_ops_sse_lease(lease)
    if parsed is None:
        return
    key, token = parsed
    try:
        client = get_redis()
        client.eval(_RELEASE_LEASE_LUA, 1, key, token)
    except Exception:
        logger.debug("ops_sse_slot_release_failed", exc_info=True)


def iter_ops_event_stream(
    *,
    heartbeat_seconds: float = HEARTBEAT_SECONDS,
    on_heartbeat: Callable[[], None] | None = None,
) -> Iterator[str]:
    """Yield ops SSE frames until disconnect, error, or max duration.

    Subscribes only to starpay:events:ops. Does not touch Mini App presence.
    """
    channel = ops_events_channel()
    limit = sse_max_duration()
    started = time.monotonic()
    yield f"retry: {CLIENT_RETRY_MS}\n\n"
    yield _sse_event("connected", {"ok": True, "retry_ms": CLIENT_RETRY_MS})

    pubsub = None
    try:
        client = get_redis()
        pubsub = client.pubsub(ignore_subscribe_messages=True)
        pubsub.subscribe(channel)
        last_beat = time.monotonic()

        while True:
            if time.monotonic() - started >= limit:
                yield _sse_event("reconnect", {"ok": True, "reason": "max_duration"})
                break

            message = pubsub.get_message(timeout=LISTEN_TIMEOUT_SECONDS)
            if message and message.get("type") == "message":
                raw = message.get("data")
                if isinstance(raw, bytes):
                    raw = raw.decode("utf-8", errors="replace")
                if raw:
                    yield f"data: {raw}\n\n"
                    now = time.monotonic()
                    if on_heartbeat and now - last_beat >= heartbeat_seconds:
                        on_heartbeat()
                        last_beat = now
                    continue

            now = time.monotonic()
            if now - last_beat >= heartbeat_seconds:
                if on_heartbeat:
                    on_heartbeat()
                yield ": heartbeat\n\n"
                last_beat = now
    except GeneratorExit:
        raise
    except Exception:
        logger.debug("ops_event_stream_ended", exc_info=True)
        yield _sse_event("error", {"ok": False})
    finally:
        if pubsub is not None:
            try:
                pubsub.unsubscribe(channel)
                pubsub.close()
            except Exception:
                pass


def _sse_event(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"
