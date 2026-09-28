"""Risk history: freezes, holds, releases and admin flag toggles are recorded."""

from __future__ import annotations

from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.core.models import Asset, BuyOrder, RiskEvent, User
from apps.core.risk.events import record_user_flag_changes, risk_event_actor
from apps.core.risk.freeze import (
    FREEZE_SOURCE_RISK,
    activate_account_risk_hold,
    admin_unfreeze_order,
    clear_account_risk_hold,
    mark_order_frozen,
)


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)
class RiskEventHistoryTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="tg_evt", telegram_id=950001, telegram_username="evt")
        self.admin = User.objects.create_user(username="ops", is_staff=True)
        self.asset = Asset.objects.create(
            symbol="STARS",
            name="Stars",
            chain="telegram",
            is_enabled=True,
            metadata={"product_type": "stars", "provider": "fragment"},
        )

    def _order(self, number=95001):
        return BuyOrder.objects.create(
            user=self.user,
            asset=self.asset,
            number=number,
            status=BuyOrder.STATUS_PAID,
            amount_crypto=Decimal("50"),
            recipient="evt",
            destination_address="evt",
            fiat_currency="UZS",
            amount_fiat=Decimal("600000"),
            amount_usdt_cost=Decimal("1"),
            amount_usdt_charged=Decimal("1.2"),
            margin_percent=3,
            idempotency_key=f"evt-{number}",
        )

    def _types(self):
        return list(RiskEvent.objects.filter(user=self.user).order_by("created_at", "id").values_list("event_type", flat=True))

    @patch("apps.core.ops_alerts.enqueue_risk_review_alert")
    def test_hold_then_clear_keeps_original_reason(self, _alert):
        activate_account_risk_hold(self.user, code="MULTI_HIGH", reason="Multiple high-risk modules")
        with risk_event_actor(self.admin):
            clear_account_risk_hold(self.user, reason="Cleared by admin")

        armed, cleared = RiskEvent.objects.filter(user=self.user).order_by("created_at", "id")
        self.assertEqual(armed.event_type, RiskEvent.TYPE_ACCOUNT_HOLD_ARMED)
        self.assertEqual(armed.code, "MULTI_HIGH")
        self.assertEqual(armed.source, FREEZE_SOURCE_RISK)
        self.assertEqual(armed.metadata["limit_penalty_bp"], 5000)
        self.assertEqual(cleared.event_type, RiskEvent.TYPE_ACCOUNT_HOLD_CLEARED)
        self.assertEqual(cleared.code, "MULTI_HIGH")
        self.assertEqual(cleared.metadata["hold_reason"], "Multiple high-risk modules")
        self.assertEqual(cleared.actor_id, self.admin.pk)

    @patch("apps.core.ops_alerts.enqueue_order_frozen_alert")
    def test_order_freeze_only_and_unfreeze(self, _alert):
        order = self._order()
        mark_order_frozen(
            order,
            code="LEVEL_NO_AUTOFULFILL",
            reason="Risk level HIGH requires review",
            source=FREEZE_SOURCE_RISK,
            arm_account_hold=False,
        )
        with risk_event_actor(self.admin):
            admin_unfreeze_order(order_id=str(order.id))

        self.assertEqual(self._types(), [RiskEvent.TYPE_ORDER_FROZEN, RiskEvent.TYPE_ORDER_UNFROZEN])
        frozen, released = RiskEvent.objects.filter(user=self.user).order_by("created_at", "id")
        self.assertEqual(frozen.code, "LEVEL_NO_AUTOFULFILL")
        self.assertEqual(frozen.order_id, order.id)
        self.assertFalse(frozen.metadata["arm_account_hold"])
        self.assertEqual(released.code, "LEVEL_NO_AUTOFULFILL")
        self.assertEqual(released.metadata["freeze_source"], FREEZE_SOURCE_RISK)
        self.assertEqual(released.actor_id, self.admin.pk)

    @patch("apps.core.ops_alerts.enqueue_order_frozen_alert")
    def test_refreeze_of_frozen_order_not_duplicated(self, _alert):
        order = self._order(95002)
        for _ in range(2):
            mark_order_frozen(order, code="X", reason="r", source=FREEZE_SOURCE_RISK, arm_account_hold=False)
        self.assertEqual(self._types(), [RiskEvent.TYPE_ORDER_FROZEN])

    def test_user_flag_toggles(self):
        before = {"is_blocked": False, "money_ops_frozen": False, "reward_balance_frozen": True}
        self.user.is_blocked = True
        self.user.reward_balance_frozen = False
        with risk_event_actor(self.admin):
            self.assertEqual(record_user_flag_changes(self.user, before), 2)
        types = set(self._types())
        self.assertEqual(types, {RiskEvent.TYPE_USER_BLOCKED, RiskEvent.TYPE_REWARD_BALANCE_UNFROZEN})
        self.assertTrue(RiskEvent.objects.filter(user=self.user, source="admin", actor=self.admin).exists())

    @patch("apps.core.ops_alerts.enqueue_risk_review_alert")
    def test_admin_pages_render(self, _alert):
        activate_account_risk_hold(self.user, code="MULTI_HIGH", reason="fraud")
        event = RiskEvent.objects.get(user=self.user)
        su = User.objects.create_superuser(username="root", password="pw12345!", email="r@x.io")
        self.client.force_login(su)
        for url in (
            reverse("admin:core_riskevent_changelist"),
            reverse("admin:core_riskevent_changelist") + "?category=restrictions",
            reverse("admin:core_riskevent_change", args=[event.pk]),
            reverse("admin:core_user_change", args=[self.user.pk]),
        ):
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, url)
            self.assertContains(resp, "MULTI_HIGH")

    def _api_post(self, path, payload):
        from apps.core.jwt_auth import create_access_token

        token = create_access_token(user_id=self.user.id, telegram_id=self.user.telegram_id)
        return self.client.post(
            path,
            data=payload,
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {token}",
        )

    @patch(
        "apps.core.balance_topup.quote_balance_topup",
        return_value={"quantity": 100, "amount_fiat": "25000"},
    )
    @patch("apps.core.access.is_maintenance_active", return_value=False)
    def test_blocked_topup_attempt_recorded_and_deduped(self, _maint, _quote):
        self.user.money_ops_frozen = True
        self.user.save(update_fields=["money_ops_frozen"])
        for _ in range(3):
            resp = self._api_post("/api/balance/topup", {"quantity": 100, "idempotency_key": "evt-topup"})
            self.assertEqual(resp.status_code, 409, resp.content)
            self.assertEqual(resp.json()["code"], "ACCOUNT_FROZEN")

        event = RiskEvent.objects.get(user=self.user, event_type=RiskEvent.TYPE_ATTEMPT_BLOCKED)
        self.assertEqual(event.code, "ACCOUNT_FROZEN")
        self.assertEqual(event.metadata["operation"], "topup")
        self.assertEqual(event.metadata["attempts"], 3)

    def test_blocked_user_reads_not_recorded(self):
        self.user.is_blocked = True
        self.user.save(update_fields=["is_blocked"])
        from apps.core.jwt_auth import create_access_token

        token = create_access_token(user_id=self.user.id, telegram_id=self.user.telegram_id)
        resp = self.client.get("/api/me", HTTP_AUTHORIZATION=f"Bearer {token}")
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(RiskEvent.objects.filter(event_type=RiskEvent.TYPE_ATTEMPT_BLOCKED).exists())

        resp = self._api_post("/api/orders", {"idempotency_key": "evt-order", "quantity": 50})
        self.assertEqual(resp.status_code, 403)
        event = RiskEvent.objects.get(event_type=RiskEvent.TYPE_ATTEMPT_BLOCKED)
        self.assertEqual((event.code, event.metadata["operation"]), ("USER_BLOCKED", "order"))

    def test_operation_for_path(self):
        from apps.core.risk.events import operation_for_path

        self.assertEqual(operation_for_path("/api/orders/abc/checkout"), "order_checkout")
        self.assertEqual(operation_for_path("/api/balance/topup"), "topup")
        self.assertEqual(operation_for_path("/api/inventory/foo-1/withdraw"), "nft_withdraw")
        self.assertEqual(operation_for_path("/api/spend-gifts/claim"), "spend_gift_claim")
        self.assertEqual(operation_for_path("/api/me"), "other")

    @patch("apps.core.ops_alerts.enqueue_risk_review_alert")
    def test_risk_report_command(self, _alert):
        activate_account_risk_hold(self.user, code="MULTI_HIGH", reason="fraud")
        out = StringIO()
        call_command("risk_report", telegram_id=950001, stdout=out)
        self.assertIn("account_hold_armed", out.getvalue())
        out = StringIO()
        call_command("risk_report", auto=True, stdout=out)
        self.assertIn("tg=950001", out.getvalue())
