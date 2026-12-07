"""SSE stream of domain events for an authenticated user."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Iterator

from django.conf import settings

from .event_bus import get_redis, leaderboard_events_channel, user_events_channel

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


def _sse_event(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"
