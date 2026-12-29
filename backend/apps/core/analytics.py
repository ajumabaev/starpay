"""Product analytics — server domain events + batched Mini App telemetry."""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any

from django.contrib.auth import get_user_model

from .event_bus import get_redis

logger = logging.getLogger(__name__)

ANALYTICS_QUEUE = "starpay:analytics:queue"
MAX_BATCH = 25
MAX_EVENT_TYPE_LEN = 64
MAX_PATH_LEN = 255
MAX_SESSION_LEN = 64
MAX_METADATA_KEYS = 12
_BLOCKED_METADATA_KEYS = frozenset(
    {
        "init_data",
        "initdata",
        "token",
        "password",
        "secret",
        "authorization",
        "cookie",
        "hash",
        "bot_token",
    }
)
MAX_QUEUE_LEN = 10_000

_ALLOWED_EXACT = frozenset({"page_view", "page_leave", "click", "session_start", "heartbeat"})
_ALLOWED_PREFIXES = (
    "wallet.",
    "order.",
    "buy.",
    "asset.",
    "payment.",
)

User = get_user_model()


def normalize_event_type(value: str) -> str:
    return str(value or "").strip()[:MAX_EVENT_TYPE_LEN]


def is_allowed_event_type(event_type: str) -> bool:
    if not event_type:
        return False
    if event_type in _ALLOWED_EXACT:
        return True
    return any(event_type.startswith(prefix) for prefix in _ALLOWED_PREFIXES)


def sanitize_metadata(raw: dict | None) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    clean: dict[str, Any] = {}
    for index, (key, value) in enumerate(raw.items()):
        if index >= MAX_METADATA_KEYS:
            break
        key_str = str(key)[:64]
        if key_str.lower() in _BLOCKED_METADATA_KEYS:
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            clean[key_str] = value[:256] if isinstance(value, str) else value
    return clean


def maybe_snapshot_session_start(request, *, user, events: list[dict[str, Any]] | None) -> None:
    """Persist a session_start ActionSnapshot for an authenticated Mini App session.

    Anonymous batches, missing X-Session-Id, and sessions that already have a
    snapshot (login on /auth/telegram) are skipped. Never raises.
    """
    if user is None:
        return
    header_sid = str((getattr(request, "META", None) or {}).get("HTTP_X_SESSION_ID") or "").strip()[:MAX_SESSION_LEN]
    if not header_sid:
        return
    matched = False
    for item in events or []:
        if not isinstance(item, dict):
            continue
        event_type = normalize_event_type(item.get("event_type") or item.get("event") or "")
        if event_type != "session_start":
            continue
        event_sid = str(item.get("session_id") or "").strip()[:MAX_SESSION_LEN]
        if event_sid and event_sid != header_sid:
            continue
        matched = True
        break
    if not matched:
        return
    from .models import ActionSnapshot
    from .risk.fingerprint import KIND_SESSION_START, capture_from_request, persist_action_snapshot

    try:
        if ActionSnapshot.objects.filter(user_id=user.id, session_id=header_sid).exists():
            return
        snap = capture_from_request(request, user=user, kind=KIND_SESSION_START)
        persist_action_snapshot(user=user, kind=KIND_SESSION_START, snapshot=snap)
    except Exception:
        logger.exception(
            "session_start_snapshot_failed user=%s session=%s",
            getattr(user, "id", None),
            header_sid,
        )


def enqueue_analytics_events(*, user_id: int | None, events: list[dict[str, Any]]) -> int:
    """Push validated events onto the Redis queue. Returns accepted count."""
    if not events:
        return 0
    accepted: list[dict[str, Any]] = []
    for item in events[:MAX_BATCH]:
        event_type = normalize_event_type(item.get("event_type") or item.get("event") or "")
        if not is_allowed_event_type(event_type):
            continue
        accepted.append(
            {
                "user_id": user_id,
                "event_type": event_type,
                "path": str(item.get("path") or "")[:MAX_PATH_LEN],
                "session_id": str(item.get("session_id") or "")[:MAX_SESSION_LEN],
                "source": str(item.get("source") or "web")[:16],
                "metadata": sanitize_metadata(item.get("metadata") if isinstance(item.get("metadata"), dict) else {}),
            }
        )
    if not accepted:
        return 0
    try:
        client = get_redis()
        pipe = client.pipeline()
        for row in accepted:
            pipe.rpush(ANALYTICS_QUEUE, json.dumps(row, default=str))
        pipe.ltrim(ANALYTICS_QUEUE, -MAX_QUEUE_LEN, -1)
        pipe.execute()
    except Exception:
        logger.debug("analytics_enqueue_failed", exc_info=True)
        return 0
    try:
        from .presence import apply_analytics_presence

        apply_analytics_presence(user_id, [row["event_type"] for row in accepted])
    except Exception:
        logger.debug("analytics_presence_failed", exc_info=True)
    return len(accepted)


def track_server_event(user_id: int, event: str, *, data: dict | None = None, path: str = "") -> None:
    """Mirror domain SSE events into analytics queue (never raises)."""
    enqueue_analytics_events(
        user_id=user_id,
        events=[
            {
                "event_type": event,
                "path": path,
                "source": "server",
                "metadata": sanitize_metadata(data),
            }
        ],
    )


def flush_analytics_queue(*, batch_size: int = 200) -> int:
    """Drain queue into Postgres. Called from Celery beat/worker."""
    from .models import AnalyticsEvent

    client = get_redis()
    rows: list[AnalyticsEvent] = []
    for _ in range(batch_size):
        raw = client.lpop(ANALYTICS_QUEUE)
        if not raw:
            break
        try:
            item = json.loads(raw)
        except (TypeError, json.JSONDecodeError):
            continue
        user = None
        user_id = item.get("user_id")
        if user_id:
            user = User.objects.filter(pk=user_id).first()
        rows.append(
            AnalyticsEvent(
                user=user,
                event_type=item.get("event_type") or "unknown",
                path=item.get("path") or "",
                session_id=item.get("session_id") or "",
                source=item.get("source") or AnalyticsEvent.SOURCE_WEB,
                metadata=item.get("metadata") or {},
            )
        )
    if not rows:
        return 0
    AnalyticsEvent.objects.bulk_create(rows, batch_size=100)
    return len(rows)


def new_session_id() -> str:
    return uuid.uuid4().hex[:32]
