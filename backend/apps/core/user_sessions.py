"""Roll up AnalyticsEvent rows into per-user browse sessions for admin."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone as dt_timezone

from django.utils import timezone


@dataclass(frozen=True)
class SessionRow:
    session_id: str
    started_at: datetime
    last_seen_at: datetime
    ended_at: datetime
    ended_inferred: bool
    duration_seconds: int
    page_views: int
    heartbeats: int
    event_count: int


@dataclass(frozen=True)
class SessionStats:
    total_sessions: int
    sessions_7d: int
    sessions_30d: int
    avg_duration_seconds: float
    active_days_30d: int
    return_rate_30d: float
    first_session_at: datetime | None
    last_session_at: datetime | None


def _as_aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if timezone.is_naive(dt):
        return timezone.make_aware(dt, dt_timezone.utc)
    return dt


def rollup_user_sessions(
    user_id: int,
    *,
    limit: int = 30,
    lookback_days: int = 90,
) -> list[SessionRow]:
    from .models import AnalyticsEvent

    uid = int(user_id or 0)
    if uid <= 0:
        return []
    since = timezone.now() - timedelta(days=max(1, int(lookback_days)))
    qs = (
        AnalyticsEvent.objects.filter(user_id=uid, created_at__gte=since)
        .exclude(session_id="")
        .order_by("created_at")
        .only("session_id", "event_type", "created_at")
    )

    buckets: dict[str, list[AnalyticsEvent]] = defaultdict(list)
    for row in qs.iterator(chunk_size=500):
        sid = (row.session_id or "").strip()
        if sid:
            buckets[sid].append(row)

    sessions: list[SessionRow] = []
    for sid, events in buckets.items():
        if not events:
            continue
        started = _as_aware(events[0].created_at)
        last_seen = _as_aware(events[-1].created_at)
        if started is None or last_seen is None:
            continue
        leave_at = None
        page_views = 0
        heartbeats = 0
        for ev in events:
            et = (ev.event_type or "").strip()
            if et == "session_start" and _as_aware(ev.created_at):
                # Prefer earliest session_start if present.
                ts = _as_aware(ev.created_at)
                if ts and ts < started:
                    started = ts
            if et == "page_view":
                page_views += 1
            elif et == "heartbeat":
                heartbeats += 1
            elif et == "page_leave":
                leave_at = _as_aware(ev.created_at)
        ended_inferred = leave_at is None
        ended = leave_at or last_seen
        duration = max(0, int((ended - started).total_seconds()))
        sessions.append(
            SessionRow(
                session_id=sid,
                started_at=started,
                last_seen_at=last_seen,
                ended_at=ended,
                ended_inferred=ended_inferred,
                duration_seconds=duration,
                page_views=page_views,
                heartbeats=heartbeats,
                event_count=len(events),
            )
        )

    sessions.sort(key=lambda s: s.started_at, reverse=True)
    return sessions[: max(1, int(limit))]


def compute_session_stats(user_id: int, *, lookback_days: int = 90) -> SessionStats:
    sessions = rollup_user_sessions(user_id, limit=5000, lookback_days=lookback_days)
    now = timezone.now()
    d7 = now - timedelta(days=7)
    d30 = now - timedelta(days=30)

    total = len(sessions)
    s7 = sum(1 for s in sessions if s.started_at >= d7)
    s30 = sum(1 for s in sessions if s.started_at >= d30)
    durations = [s.duration_seconds for s in sessions if s.duration_seconds > 0]
    avg_dur = (sum(durations) / len(durations)) if durations else 0.0

    days_30: set[str] = set()
    for s in sessions:
        if s.started_at >= d30:
            days_30.add(s.started_at.date().isoformat())
    active_days = len(days_30)
    # Return rate: share of last 30 calendar days with ≥1 session (capped by membership).
    window_days = 30
    first_at = min((s.started_at for s in sessions), default=None)
    if first_at and first_at > d30:
        window_days = max(1, (now.date() - first_at.date()).days + 1)
        window_days = min(30, window_days)
    return_rate = (active_days / window_days) if window_days else 0.0

    return SessionStats(
        total_sessions=total,
        sessions_7d=s7,
        sessions_30d=s30,
        avg_duration_seconds=avg_dur,
        active_days_30d=active_days,
        return_rate_30d=return_rate,
        first_session_at=min((s.started_at for s in sessions), default=None),
        last_session_at=max((s.started_at for s in sessions), default=None),
    )


def format_duration(seconds: int | float) -> str:
    secs = max(0, int(seconds or 0))
    if secs < 60:
        return f"{secs}s"
    minutes, rem = divmod(secs, 60)
    if minutes < 60:
        return f"{minutes}m {rem}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes}m"
