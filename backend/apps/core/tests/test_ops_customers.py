"""Ops customer location fallback, session_start snapshots, and online flag."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from apps.core.jwt_auth import ACCESS_COOKIE, REFRESH_COOKIE, create_access_token, create_refresh_token
from apps.core.models import ActionSnapshot, AnalyticsEvent, User
from apps.core.ops_internal import get_customer, list_customers


def _stamp_event(event: AnalyticsEvent, when) -> None:
    AnalyticsEvent.objects.filter(pk=event.pk).update(created_at=when)
    event.created_at = when


def _stamp_snap(snap: ActionSnapshot, when) -> None:
    ActionSnapshot.objects.filter(pk=snap.pk).update(captured_at=when)
    snap.captured_at = when


@override_settings(OPS_INTERNAL_TOKEN="ops-secret")
class OpsCustomerTraceTests(TestCase):
    def setUp(self):
        # The console hides clients by default; these tests cover the query logic behind it.
        visible = patch("apps.core.ops_internal.CONSOLE_HIDE_CLIENTS", False)
        visible.start()
        self.addCleanup(visible.stop)
        self.user = User.objects.create_user(
            username="tg_ops_cust",
            telegram_id=940001,
            telegram_username="opscust",
        )

    def _session(self, session_id: str, when) -> None:
        event = AnalyticsEvent.objects.create(
            user=self.user,
            event_type="session_start",
            session_id=session_id,
            path="/",
        )
        _stamp_event(event, when)

    def test_header_location_falls_back_to_previous_session(self):
        now = timezone.now()
        self._session("sess-old", now - timedelta(hours=2))
        self._session("sess-new", now - timedelta(minutes=5))
        old = ActionSnapshot.objects.create(
            user=self.user,
            kind=ActionSnapshot.KIND_LOGIN,
            session_id="sess-old",
            tg_platform="ios",
            raw={"location": "Samarkand, UZ"},
        )
        _stamp_snap(old, now - timedelta(hours=2))
        empty = ActionSnapshot.objects.create(
            user=self.user,
            kind=ActionSnapshot.KIND_SESSION_START,
            session_id="sess-new",
            tg_platform="ios",
            raw={},
        )
        _stamp_snap(empty, now - timedelta(minutes=5))

        payload = get_customer(self.user.id)
        self.assertEqual(payload["sessions"][0]["client_session_id"], "sess-new")
        self.assertEqual(payload["sessions"][0]["location"], "")
        self.assertEqual(payload["sessions"][1]["location"], "Samarkand, UZ")
        self.assertEqual(payload["location"], "Samarkand, UZ")

    def test_session_location_uses_nearest_login_snapshot_in_window(self):
        now = timezone.now()
        self._session("sess-window", now - timedelta(minutes=8))
        nearby = ActionSnapshot.objects.create(
            user=self.user,
            kind=ActionSnapshot.KIND_LOGIN,
            session_id="other-sid",
            tg_platform="ios",
            raw={"location": "Nukus, UZ"},
        )
        _stamp_snap(nearby, now - timedelta(minutes=7))
        far = ActionSnapshot.objects.create(
            user=self.user,
            kind=ActionSnapshot.KIND_LOGIN,
            session_id="too-old",
            raw={"location": "Far City, XX"},
        )
        _stamp_snap(far, now - timedelta(days=3))

        payload = get_customer(self.user.id)
        self.assertEqual(payload["sessions"][0]["client_session_id"], "sess-window")
        self.assertEqual(payload["sessions"][0]["location"], "Nukus, UZ")
        self.assertEqual(payload["location"], "Nukus, UZ")

    def test_header_location_ignores_payment_snapshot_geo(self):
        now = timezone.now()
        self._session("sess-pay", now - timedelta(minutes=3))
        login = ActionSnapshot.objects.create(
            user=self.user,
            kind=ActionSnapshot.KIND_LOGIN,
            session_id="sess-pay",
            tg_platform="android",
            raw={"location": "Bukhara, UZ"},
        )
        _stamp_snap(login, now - timedelta(minutes=4))
        checkout = ActionSnapshot.objects.create(
            user=self.user,
            kind=ActionSnapshot.KIND_CHECKOUT,
            session_id="sess-pay",
            tg_platform="android",
            raw={"location": "Payment City, XX"},
        )
        _stamp_snap(checkout, now - timedelta(minutes=1))
        settle = ActionSnapshot.objects.create(
            user=self.user,
            kind=ActionSnapshot.KIND_SETTLE_PAYMENT,
            session_id="sess-pay",
            raw={"location": "Settle City, XX"},
        )
        _stamp_snap(settle, now)

        payload = get_customer(self.user.id)
        self.assertEqual(payload["sessions"][0]["location"], "Bukhara, UZ")
        self.assertEqual(payload["location"], "Bukhara, UZ")

    def test_list_and_detail_include_online_flag(self):
        with patch("apps.core.presence.online_map", return_value={self.user.id: True}):
            listed = list_customers(limit=20, offset=0, q="")
        self.assertTrue(listed["items"])
        row = next(item for item in listed["items"] if item["id"] == self.user.id)
        self.assertIs(row["online"], True)
        self.assertIn("last_seen_at", row)

        with patch("apps.core.presence.is_online", return_value=False):
            detail = get_customer(self.user.id)
        self.assertIs(detail["online"], False)

        response = self.client.get(
            "/api/internal/ops/customers",
            HTTP_X_INTERNAL_TOKEN="ops-secret",
        )
        self.assertEqual(response.status_code, 200)
        body = response.json()
        item = next(entry for entry in body["items"] if entry["id"] == self.user.id)
        self.assertIn("online", item)
        self.assertIsInstance(item["online"], bool)

        detail_resp = self.client.get(
            f"/api/internal/ops/customers/{self.user.id}",
            HTTP_X_INTERNAL_TOKEN="ops-secret",
        )
        self.assertEqual(detail_resp.status_code, 200)
        self.assertIn("online", detail_resp.json())
        self.assertIsInstance(detail_resp.json()["online"], bool)


@override_settings(OPS_INTERNAL_TOKEN="ops-secret")
class SessionStartSnapshotTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="tg_sess_snap",
            telegram_id=940002,
            telegram_username="sesssnap",
        )
        token = create_access_token(user_id=self.user.id, telegram_id=self.user.telegram_id)
        self.auth = {"HTTP_AUTHORIZATION": f"Bearer {token}"}

    def _post_events(self, events, *, session_id: str = "", auth: bool = True):
        headers = dict(self.auth) if auth else {}
        if session_id:
            headers["HTTP_X_SESSION_ID"] = session_id
        return self.client.post(
            "/api/analytics/events",
            data={"events": events},
            content_type="application/json",
            **headers,
        )

    def test_authed_session_start_writes_snapshot(self):
        response = self._post_events(
            [{"event_type": "session_start", "session_id": "live-sid", "path": "/"}],
            session_id="live-sid",
        )
        self.assertEqual(response.status_code, 200)
        snaps = list(ActionSnapshot.objects.filter(user=self.user, session_id="live-sid"))
        self.assertEqual(len(snaps), 1)
        self.assertEqual(snaps[0].kind, ActionSnapshot.KIND_SESSION_START)

    def test_anonymous_session_start_does_not_snapshot(self):
        response = self._post_events(
            [{"event_type": "session_start", "session_id": "anon-sid", "path": "/"}],
            session_id="anon-sid",
            auth=False,
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(ActionSnapshot.objects.filter(session_id="anon-sid").exists())

    def test_login_snapshot_same_session_is_not_duplicated(self):
        ActionSnapshot.objects.create(
            user=self.user,
            kind=ActionSnapshot.KIND_LOGIN,
            session_id="login-sid",
            raw={"location": "Tashkent, UZ"},
        )
        response = self._post_events(
            [{"event_type": "session_start", "session_id": "login-sid", "path": "/"}],
            session_id="login-sid",
        )
        self.assertEqual(response.status_code, 200)
        kinds = list(
            ActionSnapshot.objects.filter(user=self.user, session_id="login-sid").values_list("kind", flat=True)
        )
        self.assertEqual(kinds, [ActionSnapshot.KIND_LOGIN])

    def test_empty_event_session_id_uses_header(self):
        response = self._post_events(
            [{"event_type": "session_start", "session_id": "", "path": "/"}],
            session_id="header-sid",
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(
            ActionSnapshot.objects.filter(
                user=self.user,
                session_id="header-sid",
                kind=ActionSnapshot.KIND_SESSION_START,
            ).exists()
        )

    def test_mismatched_session_id_skips_snapshot(self):
        response = self._post_events(
            [{"event_type": "session_start", "session_id": "event-sid", "path": "/"}],
            session_id="header-sid",
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(ActionSnapshot.objects.filter(user=self.user).exists())

    def test_get_me_does_not_snapshot(self):
        response = self.client.get("/api/me", HTTP_X_SESSION_ID="me-sid", **self.auth)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(ActionSnapshot.objects.filter(user=self.user, session_id="me-sid").exists())


class LogoutPresenceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="tg_logout",
            telegram_id=940003,
            telegram_username="logoutuser",
        )

    def test_logout_marks_offline_from_access_cookie(self):
        token = create_access_token(user_id=self.user.id, telegram_id=self.user.telegram_id)
        self.client.cookies[ACCESS_COOKIE] = token
        with patch("apps.core.presence.mark_offline") as offline:
            response = self.client.post("/api/auth/logout")
        self.assertEqual(response.status_code, 200)
        offline.assert_called_once_with(self.user.id)

    def test_logout_marks_offline_from_refresh_cookie(self):
        token = create_refresh_token(user_id=self.user.id)
        self.client.cookies[REFRESH_COOKIE] = token
        with patch("apps.core.presence.mark_offline") as offline:
            response = self.client.post("/api/auth/logout")
        self.assertEqual(response.status_code, 200)
        offline.assert_called_once_with(self.user.id)

    def test_logout_expired_cookies_still_clears(self):
        self.client.cookies[ACCESS_COOKIE] = "not-a-token"
        self.client.cookies[REFRESH_COOKIE] = "also-bad"
        with patch("apps.core.presence.mark_offline") as offline:
            response = self.client.post("/api/auth/logout")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["client_message"], "Logged out")
        offline.assert_not_called()
