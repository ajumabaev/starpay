"""Tests for presence, session rollup, and analytics heartbeat allowlist."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase
from django.utils import timezone


class AnalyticsAllowlistTests(SimpleTestCase):
    def test_heartbeat_allowed(self):
        from apps.core.analytics import is_allowed_event_type

        self.assertTrue(is_allowed_event_type("heartbeat"))
        self.assertTrue(is_allowed_event_type("session_start"))
        self.assertTrue(is_allowed_event_type("page_leave"))
        self.assertFalse(is_allowed_event_type("reward.claimed"))


class PresenceTests(SimpleTestCase):
    def test_touch_list_offline(self):
        store: dict = {}
        zset: dict = {}

        class FakePipe:
            def __init__(self):
                self.ops = []

            def setex(self, key, ttl, value):
                self.ops.append(("setex", key, ttl, value))
                return self

            def zadd(self, key, mapping):
                self.ops.append(("zadd", key, mapping))
                return self

            def zremrangebyscore(self, key, lo, hi):
                self.ops.append(("zremrangebyscore", key, lo, hi))
                return self

            def delete(self, key):
                self.ops.append(("delete", key))
                return self

            def zrem(self, key, member):
                self.ops.append(("zrem", key, member))
                return self

            def exists(self, key):
                self.ops.append(("exists", key))
                return self

            def execute(self):
                results = []
                for op in self.ops:
                    if op[0] == "setex":
                        store[op[1]] = op[3]
                    elif op[0] == "zadd":
                        zset.update(op[2])
                    elif op[0] == "delete":
                        store.pop(op[1], None)
                    elif op[0] == "zrem":
                        zset.pop(str(op[2]), None)
                    elif op[0] == "exists":
                        results.append(1 if op[1] in store else 0)
                self.ops.clear()
                return results

        class FakeRedis:
            def pipeline(self):
                return FakePipe()

            def exists(self, key):
                return 1 if key in store else 0

            def get(self, key):
                return store.get(key)

            def zremrangebyscore(self, key, lo, hi):
                for m, s in list(zset.items()):
                    if float(s) < float(lo):
                        zset.pop(m, None)
                return 0

            def zrevrangebyscore(self, key, max_s, min_s, start=0, num=10, withscores=False):
                items = sorted(
                    ((m, float(s)) for m, s in zset.items() if float(min_s) <= float(s) <= float(max_s)),
                    key=lambda x: x[1],
                    reverse=True,
                )
                items = items[start : start + num]
                return items if withscores else [m for m, _ in items]

        fake = FakeRedis()
        with patch("apps.core.presence.get_redis", return_value=fake):
            from apps.core.presence import (
                apply_analytics_presence,
                is_online,
                list_online,
                mark_offline,
                touch_presence,
            )

            touch_presence(42, source="sse")
            self.assertTrue(is_online(42))
            online = list_online(limit=10)
            self.assertEqual(online[0]["user_id"], 42)
            self.assertEqual(online[0]["source"], "sse")

            apply_analytics_presence(42, ["page_leave"])
            self.assertFalse(is_online(42))

            touch_presence(7, source="analytics")
            apply_analytics_presence(7, ["heartbeat", "page_view"])
            self.assertTrue(is_online(7))
            mark_offline(7)
            self.assertFalse(is_online(7))

    def test_online_map_pipeline_and_redis_failure(self):
        store: dict = {"starpay:presence:user:1": "1"}

        class FakePipe:
            def __init__(self):
                self.keys = []

            def exists(self, key):
                self.keys.append(key)
                return self

            def execute(self):
                return [1 if key in store else 0 for key in self.keys]

        class FakeRedis:
            def pipeline(self):
                return FakePipe()

        with patch("apps.core.presence.get_redis", return_value=FakeRedis()):
            from apps.core.presence import online_map

            flags = online_map([1, 2, 1, 0, "x"])
            self.assertEqual(flags, {1: True, 2: False})

        with patch("apps.core.presence.get_redis", side_effect=RuntimeError("redis down")):
            from apps.core.presence import online_map

            self.assertEqual(online_map([1, 2]), {1: False, 2: False})


class UserSessionRollupTests(SimpleTestCase):
    def test_rollup_and_stats(self):
        from apps.core.user_sessions import compute_session_stats, rollup_user_sessions

        now = timezone.now()
        events = [
            SimpleNamespace(
                session_id="abc123",
                event_type="session_start",
                created_at=now - timedelta(minutes=10),
            ),
            SimpleNamespace(
                session_id="abc123",
                event_type="page_view",
                created_at=now - timedelta(minutes=9),
            ),
            SimpleNamespace(
                session_id="abc123",
                event_type="heartbeat",
                created_at=now - timedelta(minutes=5),
            ),
            SimpleNamespace(
                session_id="abc123",
                event_type="page_leave",
                created_at=now - timedelta(minutes=4),
            ),
            SimpleNamespace(
                session_id="def456",
                event_type="session_start",
                created_at=now - timedelta(days=2),
            ),
            SimpleNamespace(
                session_id="def456",
                event_type="page_view",
                created_at=now - timedelta(days=2) + timedelta(minutes=1),
            ),
        ]

        fake_qs = MagicMock()
        fake_qs.filter.return_value = fake_qs
        fake_qs.exclude.return_value = fake_qs
        fake_qs.order_by.return_value = fake_qs
        fake_qs.only.return_value = fake_qs
        fake_qs.iterator.return_value = iter(events)

        with patch("apps.core.models.AnalyticsEvent.objects.filter", return_value=fake_qs):
            # Re-bind iterator for second call (stats → rollup again).
            def _filter(*args, **kwargs):
                fake_qs.iterator.return_value = iter(events)
                return fake_qs

            with patch("apps.core.models.AnalyticsEvent.objects.filter", side_effect=_filter):
                sessions = rollup_user_sessions(1, limit=10)
                self.assertEqual(len(sessions), 2)
                latest = next(s for s in sessions if s.session_id == "abc123")
                self.assertFalse(latest.ended_inferred)
                self.assertEqual(latest.page_views, 1)
                self.assertEqual(latest.heartbeats, 1)

                stats = compute_session_stats(1)
                self.assertEqual(stats.total_sessions, 2)
                self.assertGreaterEqual(stats.sessions_30d, 2)
                self.assertGreater(stats.return_rate_30d, 0)
