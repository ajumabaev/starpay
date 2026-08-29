"""Client gate vs full readiness (Celery only on ops path)."""

from __future__ import annotations

from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from apps.core.readiness import (
    CLIENT_GATE_CACHE_KEY,
    CACHE_KEY,
    evaluate_client_gate,
    evaluate_readiness,
    invalidate_readiness_cache,
)


@override_settings(
    CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "client-gate-tests",
        }
    }
)
class ClientGateTests(SimpleTestCase):
    def setUp(self):
        invalidate_readiness_cache()
        cache.clear()

    def test_client_gate_skips_celery(self):
        checkers_seen: list[str] = []

        def _capture(checkers):
            checkers_seen.extend(checkers.keys())
            return {name: {"ok": True, "detail": ""} for name in checkers}

        with patch("config.env.is_production", return_value=True):
            with patch("apps.core.readiness._run_checkers", side_effect=_capture):
                report = evaluate_client_gate(force=True)
        self.assertTrue(report["ready"])
        self.assertNotIn("celery", checkers_seen)
        self.assertIn("database", checkers_seen)
        self.assertIn("fragment", checkers_seen)

    def test_full_readiness_includes_celery(self):
        checkers_seen: list[str] = []

        def _capture(checkers):
            checkers_seen.extend(checkers.keys())
            return {name: {"ok": True, "detail": ""} for name in checkers}

        with patch("apps.core.readiness._run_checkers", side_effect=_capture):
            report = evaluate_readiness(force=True)
        self.assertTrue(report["ready"])
        self.assertIn("celery", checkers_seen)

    def test_client_gate_cache_hit(self):
        cache.set(
            CLIENT_GATE_CACHE_KEY,
            {"ready": True, "checks": {}, "checked_at": 1, "duration_ms": 1},
            timeout=60,
        )
        with patch("apps.core.readiness._run_checkers") as run:
            report = evaluate_client_gate(force=False)
        self.assertTrue(report["ready"])
        run.assert_not_called()
        # Ops cache must stay independent.
        self.assertIsNone(cache.get(CACHE_KEY))

    def test_dev_client_gate_skips_ops_checkers(self):
        checkers_seen: list[str] = []

        def _capture(checkers):
            checkers_seen.extend(checkers.keys())
            return {name: {"ok": True, "detail": ""} for name in checkers}

        with patch("config.env.is_production", return_value=False):
            with patch("apps.core.readiness._run_checkers", side_effect=_capture):
                report = evaluate_client_gate(force=True)
        self.assertTrue(report["ready"])
        self.assertEqual(checkers_seen, ["database", "redis", "env", "asset"])
        self.assertNotIn("fragment", checkers_seen)
        self.assertNotIn("payment_card", checkers_seen)
