"""Client-facing ops alert throttling (no Telegram network)."""

from __future__ import annotations

from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase, override_settings


@override_settings(
    CACHES={
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "ops-client-alert-test",
        }
    }
)
class ClientOpsAlertTests(SimpleTestCase):
    def setUp(self):
        cache.clear()

    @patch("apps.core.ops_alerts.enqueue_ops_alert")
    def test_alerts_fragment_blocked_once_per_window(self, enqueue):
        from apps.core.ops_alerts import maybe_enqueue_client_ops_alert

        self.assertTrue(
            maybe_enqueue_client_ops_alert(
                code="FRAGMENT_BLOCKED",
                message="blocked",
                path="/api/orders/quote",
                status_code=502,
            )
        )
        self.assertFalse(
            maybe_enqueue_client_ops_alert(
                code="FRAGMENT_BLOCKED",
                message="blocked again",
                path="/api/orders/quote",
                status_code=502,
            )
        )
        enqueue.assert_called_once()
        text = enqueue.call_args[0][0]
        self.assertIn("FRAGMENT_BLOCKED", text)
        self.assertIn("/api/orders/quote", text)

    @patch("apps.core.ops_alerts.enqueue_ops_alert")
    def test_skips_auth_noise(self, enqueue):
        from apps.core.ops_alerts import maybe_enqueue_client_ops_alert

        self.assertFalse(
            maybe_enqueue_client_ops_alert(
                code="AUTH_REQUIRED",
                message="Authentication required",
                path="/api/me",
                status_code=401,
            )
        )
        self.assertFalse(
            maybe_enqueue_client_ops_alert(
                code="INVALID_AMOUNT",
                message="bad",
                path="/api/orders/quote",
                status_code=400,
            )
        )
        enqueue.assert_not_called()

    @patch("apps.core.ops_alerts.enqueue_ops_alert")
    def test_loss_alert_throttles_by_kind(self, enqueue):
        from apps.core.ops_alerts import enqueue_ops_loss_alert

        self.assertTrue(
            enqueue_ops_loss_alert(kind="payment_unmatched:100:1234", text="💸 test unmatched")
        )
        self.assertFalse(
            enqueue_ops_loss_alert(kind="payment_unmatched:100:1234", text="💸 test unmatched again")
        )
        enqueue.assert_called_once()

    @patch("apps.core.ops_alerts.enqueue_ops_alert")
    def test_payment_settle_codes_alert(self, enqueue):
        from apps.core.ops_alerts import maybe_enqueue_client_ops_alert

        self.assertTrue(
            maybe_enqueue_client_ops_alert(
                code="PAYMENT_AMOUNT_MISMATCH",
                message="Paid amount does not match",
                path="/api/webhooks/inpay",
                status_code=400,
            )
        )
        enqueue.assert_called_once()

    @patch("apps.core.ops_alerts.enqueue_ops_alert")
    def test_risk_review_alert_throttles_by_user_event(self, enqueue):
        from types import SimpleNamespace

        from apps.core.ops_alerts import enqueue_risk_review_alert

        user = SimpleNamespace(id=42, telegram_username="riskuser")
        self.assertTrue(
            enqueue_risk_review_alert(
                user=user,
                event="account_hold",
                code="RISK_HOLD",
                reason="over limit",
                headline="🛡️ Account risk hold armed",
            )
        )
        self.assertFalse(
            enqueue_risk_review_alert(
                user=user,
                event="account_hold",
                code="RISK_HOLD",
                reason="over limit again",
            )
        )
        self.assertTrue(
            enqueue_risk_review_alert(
                user=user,
                event="subscription_held:abc",
                code="RISK_HOLD",
                reason="sub stuck",
                headline="🛡️ Subscription activation held",
            )
        )
        self.assertEqual(enqueue.call_count, 2)
        first = enqueue.call_args_list[0].args[0]
        self.assertIn("Account risk hold armed", first)
        self.assertIn("@riskuser", first)
