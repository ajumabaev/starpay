"""inPAY checkout reuse, health probe gating, webhook signature."""

from __future__ import annotations

import hashlib
import hmac
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.core.checkout import start_checkout
from apps.core.models import Asset, BuyOrder, Payment, PaymentCard, SubscriptionOrder, SubscriptionPlan, User
from apps.core.payment_methods import METHOD_CLICK, list_payment_methods
from apps.core.providers import inpay
from apps.core.services import get_or_create_app_config


@override_settings(
    DEBUG=True,
    INPAY_MERCHANT_ID="1353",
    INPAY_MERCHANT_TOKEN="token",
    INPAY_WEBHOOK_SECRET="whsec_test",
    PUBLIC_ORIGIN="https://starpay.example",
)
class InpayCheckoutReuseTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            username="tg_900001",
            telegram_id=900001,
            telegram_username="inpayuser",
        )
        self.asset = Asset.objects.create(
            symbol="STARS",
            name="Stars",
            chain="telegram",
            is_enabled=True,
            metadata={"product_type": "stars", "provider": "fragment"},
        )
        PaymentCard.objects.create(number="8600123412341111", first_name="A", last_name="B")
        cfg = get_or_create_app_config()
        cfg.pay_click_enabled = True
        cfg.pay_payme_enabled = True
        cfg.usd_uzs_rate = Decimal("12500")
        cfg.usd_rub_rate = Decimal("90")
        cfg.save()
        self.order = BuyOrder.objects.create(
            user=self.user,
            asset=self.asset,
            number=88001,
            status=BuyOrder.STATUS_PENDING_PAYMENT,
            amount_crypto=Decimal("50"),
            recipient="inpayuser",
            destination_address="inpayuser",
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_usdt_cost=Decimal("1"),
            amount_usdt_charged=Decimal("1.2"),
            margin_percent=3,
            idempotency_key="inpay-order-1",
        )

    def test_reuses_active_pending_click_invoice(self):
        # Pending invoice already includes 5% fee on 15000 book → 15750
        existing = Payment.objects.create(
            order=self.order,
            provider=Payment.PROVIDER_INPAY_CLICK,
            status=Payment.STATUS_PENDING,
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_to_pay=Decimal("15750"),
            checkout_url="https://inpay.uz/pay/abc",
            provider_ref="inpayord1",
            expires_at=timezone.now() + timedelta(minutes=20),
            idempotency_key="reuse-1",
            metadata={"fee_percent": "5.00", "book_amount_uzs": "15000"},
        )
        with patch("apps.core.checkout._recover_remote_paid_inpay", return_value=None):
            with patch("apps.core.providers.inpay.invoice_still_payable", return_value=True):
                with patch("apps.core.providers.inpay.create_payment") as create:
                    result = start_checkout(user=self.user, method="click", order_id=str(self.order.id))
        create.assert_not_called()
        self.assertEqual(result["pay_url"], "https://inpay.uz/pay/abc")
        self.assertEqual(result["payment_id"], str(existing.id))
        existing.refresh_from_db()
        self.assertEqual(existing.status, Payment.STATUS_PENDING)

    def test_creates_new_when_previous_inactive(self):
        Payment.objects.create(
            order=self.order,
            provider=Payment.PROVIDER_INPAY_CLICK,
            status=Payment.STATUS_PENDING,
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_to_pay=Decimal("15000"),
            checkout_url="https://inpay.uz/pay/old",
            provider_ref="deadref",
            expires_at=timezone.now() - timedelta(minutes=1),
            idempotency_key="reuse-old",
        )
        with patch("apps.core.checkout._recover_remote_paid_inpay", return_value=None):
            with patch(
                "apps.core.providers.inpay.create_payment",
                return_value={
                    "pay_url": "https://inpay.uz/pay/new",
                    "provider_ref": "newref",
                    "raw": {},
                    "ttl_seconds": 1500,
                },
            ) as create:
                result = start_checkout(user=self.user, method="click", order_id=str(self.order.id))
        create.assert_called_once()
        # 15000 book + 5% Click fee → ceil(15750) = 15750
        self.assertEqual(create.call_args.kwargs["amount_uzs"], 15750)
        self.assertEqual(result["pay_url"], "https://inpay.uz/pay/new")
        payment = Payment.objects.get(id=result["payment_id"])
        self.assertEqual(payment.provider_ref, "newref")
        self.assertEqual(payment.amount_fiat, Decimal("15000"))
        self.assertEqual(payment.amount_to_pay, Decimal("15750"))
        self.assertTrue(payment.expires_at)


@override_settings(
    DEBUG=True,
    INPAY_MERCHANT_ID="1353",
    INPAY_MERCHANT_TOKEN="token",
    WHOP_API_KEY="whop-key",
    WHOP_COMPANY_ID="biz_1",
)
class InpayProbeAvailabilityTests(TestCase):
    def setUp(self):
        cache.clear()
        PaymentCard.objects.create(number="8600123412342222", first_name="A", last_name="B")
        cfg = get_or_create_app_config()
        cfg.pay_click_enabled = True
        cfg.pay_payme_enabled = True
        cfg.pay_whop_enabled = False
        cfg.pay_prime_enabled = False
        cfg.save()

    def test_probe_down_marks_click_payme_degraded(self):
        inpay.mark_probe_down(reason="auth_failed")
        methods = {m["id"]: m for m in list_payment_methods()}
        self.assertTrue(methods[METHOD_CLICK]["available"])
        self.assertTrue(methods[METHOD_CLICK]["degraded"])
        self.assertTrue(methods["payme"]["available"])
        self.assertTrue(methods["payme"]["degraded"])
        self.assertTrue(methods["p2p_uz"]["available"])
        self.assertFalse(methods["p2p_uz"]["degraded"])

    def test_probe_ok_respects_method_flags(self):
        inpay.set_probe(inpay.default_probe(ok=True, click=True, payme=False, reason="ok"))
        methods = {m["id"]: m for m in list_payment_methods()}
        self.assertTrue(methods[METHOD_CLICK]["available"])
        self.assertFalse(methods[METHOD_CLICK]["degraded"])
        self.assertTrue(methods["payme"]["available"])
        self.assertTrue(methods["payme"]["degraded"])


class InpayWebhookSignatureTests(TestCase):
    @override_settings(INPAY_WEBHOOK_SECRET="secret123")
    def test_accepts_sha256_prefix(self):
        body = '{"event":"payment.success","status":"success","amount":1000}'
        digest = hmac.new(b"secret123", body.encode(), hashlib.sha256).hexdigest()
        self.assertTrue(inpay.verify_webhook_signature(body, digest))
        self.assertTrue(inpay.verify_webhook_signature(body, f"sha256={digest}"))
        self.assertFalse(inpay.verify_webhook_signature(body, "deadbeef"))

    @override_settings(INPAY_WEBHOOK_SECRET="salt_from_cabinet")
    def test_accepts_cabinet_salt_body_signature(self):
        order_id = "9f3a8c2b1d4e5f60"
        amount = 15000
        status = "success"
        sig = hashlib.sha256(f"{order_id}{amount}{status}salt_from_cabinet".encode()).hexdigest()
        payload = {
            "order_id": order_id,
            "amount": amount,
            "status": status,
            "signature": sig,
        }
        self.assertTrue(inpay.verify_cabinet_salt_signature(payload, secret="salt_from_cabinet"))
        self.assertTrue(inpay.verify_webhook_signature("{}", "", payload=payload))
        self.assertFalse(
            inpay.verify_cabinet_salt_signature({**payload, "signature": "dead"}, secret="salt_from_cabinet")
        )


class InpayCreateErrorMappingTests(TestCase):
    def test_maps_callback_not_whitelisted(self):
        from apps.core.exceptions import ClientError

        resp = type(
            "R",
            (),
            {
                "status_code": 403,
                "text": '{"error_code":"CALLBACK_NOT_WHITELISTED"}',
                "content": b'{"error_code":"CALLBACK_NOT_WHITELISTED","details":{"callback_domain":"x.com"}}',
                "json": lambda self=None: {
                    "error_code": "CALLBACK_NOT_WHITELISTED",
                    "details": {"callback_domain": "x.com", "add_url": "https://inpay.uz/merchant/whitelist/"},
                },
            },
        )()
        with patch("apps.core.providers.inpay._alert_inpay") as alert:
            with self.assertRaises(ClientError) as ctx:
                inpay._raise_create_error(resp)
        self.assertEqual(ctx.exception.code, "PAYMENT_CALLBACK_BLOCKED")
        self.assertEqual(ctx.exception.status_code, 503)
        alert.assert_called()
        self.assertEqual(alert.call_args.kwargs["kind"], "callback_not_whitelisted")

    def test_maps_amount_too_low(self):
        from apps.core.exceptions import ClientError

        resp = type(
            "R",
            (),
            {
                "status_code": 400,
                "text": '{"error_code":"AMOUNT_TOO_LOW","message":"min 1000"}',
                "content": b'{"error_code":"AMOUNT_TOO_LOW","message":"min 1000"}',
                "json": lambda self=None: {"error_code": "AMOUNT_TOO_LOW", "message": "min 1000"},
            },
        )()
        with patch("apps.core.providers.inpay._alert_inpay") as alert:
            with self.assertRaises(ClientError) as ctx:
                inpay._raise_create_error(resp)
        self.assertEqual(ctx.exception.code, "AMOUNT_TOO_LOW")
        self.assertEqual(ctx.exception.status_code, 400)
        alert.assert_not_called()

    @override_settings(PUBLIC_ORIGIN="")
    def test_create_rejects_invalid_callback_url(self):
        from apps.core.exceptions import ClientError

        with patch("apps.core.providers.inpay._alert_inpay") as alert:
            with self.assertRaises(ClientError) as ctx:
                inpay.create_payment(
                    amount_uzs=5000,
                    payment_method="click",
                    callback_url="",
                    description="test",
                    order_id="x",
                )
        self.assertEqual(ctx.exception.code, "PAYMENT_UNAVAILABLE")
        alert.assert_called()
        self.assertEqual(alert.call_args.kwargs["kind"], "callback_url_invalid")


@override_settings(
    DEBUG=True,
    INPAY_MERCHANT_ID="1353",
    INPAY_MERCHANT_TOKEN="token",
    INPAY_WEBHOOK_SECRET="whsec_test",
)
class InpayWebhookOpsAlertTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            username="tg_900002",
            telegram_id=900002,
            telegram_username="inpayhook",
        )
        self.asset = Asset.objects.create(
            symbol="STARS",
            name="Stars",
            chain="telegram",
            is_enabled=True,
            metadata={"product_type": "stars", "provider": "fragment"},
        )
        self.order = BuyOrder.objects.create(
            user=self.user,
            asset=self.asset,
            number=88002,
            status=BuyOrder.STATUS_PENDING_PAYMENT,
            amount_crypto=Decimal("50"),
            recipient="inpayhook",
            destination_address="inpayhook",
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_usdt_cost=Decimal("1"),
            amount_usdt_charged=Decimal("1.2"),
            margin_percent=3,
            idempotency_key="inpay-hook-1",
        )

    def _signed(self, body: str) -> dict:
        digest = hmac.new(b"whsec_test", body.encode(), hashlib.sha256).hexdigest()
        return {"HTTP_X_INPAY_SIGNATURE": digest, "CONTENT_TYPE": "application/json"}

    @patch("apps.core.ops_alerts.enqueue_ops_loss_alert")
    def test_unmatched_paid_webhook_alerts(self, alert):
        body = (
            '{"status":"success","order_id":"00000000-0000-0000-0000-000000000099",'
            '"id":"tx-missing","amount":15750,"payment_method":"click"}'
        )
        resp = self.client.post("/api/webhooks/inpay/", data=body, content_type="application/json", **self._signed(body))
        self.assertEqual(resp.status_code, 404)
        alert.assert_called()
        kind = alert.call_args.kwargs.get("kind") or ""
        self.assertTrue(kind.startswith("inpay:webhook_unmatched:"))

    @patch("apps.core.ops_alerts.enqueue_ops_loss_alert")
    def test_bad_signature_alerts(self, alert):
        body = '{"status":"success","amount":1000}'
        resp = self.client.post(
            "/api/webhooks/inpay/",
            data=body,
            content_type="application/json",
            HTTP_X_INPAY_SIGNATURE="deadbeef",
        )
        self.assertEqual(resp.status_code, 401)
        alert.assert_called()
        self.assertEqual(alert.call_args.kwargs["kind"], "inpay:webhook_bad_signature")

    @patch("apps.core.tasks.fulfill_buy_order.delay")
    @patch("apps.core.ops_alerts.enqueue_ops_loss_alert")
    @patch("apps.core.providers.inpay.get_transaction")
    def test_inpay_hex_order_id_matches_provider_ref(self, get_tx, alert, fulfill):
        """Cabinet webhooks send inPAY's 16-hex order_id — must not UUID-crash."""
        payment = Payment.objects.create(
            order=self.order,
            provider=Payment.PROVIDER_INPAY_CLICK,
            status=Payment.STATUS_PENDING,
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_to_pay=Decimal("15750"),
            checkout_url="https://inpay.uz/pay/hex",
            provider_ref="5af055422db486c3",
            idempotency_key="hook-hex-ref",
        )
        get_tx.return_value = {
            "id": "5af055422db486c3",
            "status": "success",
            "amount": 15750,
            "is_paid": True,
        }
        body = (
            '{"status":"success","order_id":"5af055422db486c3",'
            '"amount":15750,"payment_method":"click"}'
        )
        resp = self.client.post(
            "/api/webhooks/inpay/",
            data=body,
            content_type="application/json",
            **self._signed(body),
        )
        self.assertEqual(resp.status_code, 200)
        payment.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(payment.status, Payment.STATUS_SUCCEEDED)
        self.assertEqual(self.order.status, BuyOrder.STATUS_PAID)
        fulfill.assert_called_once()

    @patch("apps.core.checkout.confirm_provider_payment")
    @patch("apps.core.ops_alerts.enqueue_ops_loss_alert")
    def test_succeeded_idempotent_no_unmatched_alert(self, alert, confirm):
        payment = Payment.objects.create(
            order=self.order,
            provider=Payment.PROVIDER_INPAY_CLICK,
            status=Payment.STATUS_SUCCEEDED,
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_to_pay=Decimal("15750"),
            provider_ref="tx-done",
            idempotency_key="hook-done",
        )
        body = (
            f'{{"status":"success","order_id":"{payment.id}",'
            f'"id":"tx-done","amount":15750,"payment_method":"click"}}'
        )
        resp = self.client.post("/api/webhooks/inpay/", data=body, content_type="application/json", **self._signed(body))
        self.assertEqual(resp.status_code, 200)
        # Already succeeded — no re-confirm; remote poll skipped.
        confirm.assert_not_called()
        alert.assert_not_called()


class InpayWebhookPaidGateTests(TestCase):
    """Success detection must not treat unsuccessful / stringy false as paid."""

    @override_settings(INPAY_WEBHOOK_SECRET="whsec_test")
    @patch("apps.core.ops_alerts.enqueue_ops_loss_alert")
    @patch("apps.core.checkout.confirm_provider_payment")
    def test_unsuccessful_event_ignored(self, confirm, alert):
        body = '{"event":"payment.unsuccessful","status":"failed","amount":1000,"is_paid":false}'
        digest = hmac.new(b"whsec_test", body.encode(), hashlib.sha256).hexdigest()
        resp = self.client.post(
            "/api/webhooks/inpay/",
            data=body,
            content_type="application/json",
            HTTP_X_INPAY_SIGNATURE=digest,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json().get("ok"), True)
        confirm.assert_not_called()

    @override_settings(INPAY_WEBHOOK_SECRET="whsec_test")
    @patch("apps.core.ops_alerts.enqueue_ops_loss_alert")
    @patch("apps.core.checkout.confirm_provider_payment")
    def test_string_false_is_paid_ignored(self, confirm, alert):
        body = '{"status":"failed","is_paid":"false","amount":1000}'
        digest = hmac.new(b"whsec_test", body.encode(), hashlib.sha256).hexdigest()
        resp = self.client.post(
            "/api/webhooks/inpay/",
            data=body,
            content_type="application/json",
            HTTP_X_INPAY_SIGNATURE=digest,
        )
        self.assertEqual(resp.status_code, 200)
        confirm.assert_not_called()


class InpayLatePayRecoverTests(TestCase):
    """Cancelled Click/Payme can still settle when order awaits pay — no refund code."""

    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            username="tg_900003",
            telegram_id=900003,
            telegram_username="latepay",
        )
        self.asset = Asset.objects.create(
            symbol="STARS",
            name="Stars",
            chain="telegram",
            is_enabled=True,
            metadata={"product_type": "stars", "provider": "fragment"},
        )
        self.order = BuyOrder.objects.create(
            user=self.user,
            asset=self.asset,
            number=88003,
            status=BuyOrder.STATUS_PENDING_PAYMENT,
            amount_crypto=Decimal("50"),
            recipient="latepay",
            destination_address="latepay",
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_usdt_cost=Decimal("1"),
            amount_usdt_charged=Decimal("1.2"),
            margin_percent=3,
            idempotency_key="inpay-late-1",
        )

    @patch("apps.core.tasks.fulfill_buy_order.delay")
    @patch("apps.core.ops_alerts.enqueue_ops_loss_alert")
    def test_recovers_cancelled_click_payment(self, alert, fulfill):
        from apps.core.checkout import confirm_provider_payment

        cancelled = Payment.objects.create(
            order=self.order,
            provider=Payment.PROVIDER_INPAY_CLICK,
            status=Payment.STATUS_CANCELLED,
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_to_pay=Decimal("15750"),
            checkout_url="https://inpay.uz/pay/old-click",
            provider_ref="old-click-ref",
            idempotency_key="late-click",
            metadata={"locally_superseded": True},
        )
        sibling = Payment.objects.create(
            order=self.order,
            provider=Payment.PROVIDER_INPAY_PAYME,
            status=Payment.STATUS_PENDING,
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_to_pay=Decimal("15750"),
            checkout_url="https://inpay.uz/pay/new-payme",
            provider_ref="new-payme-ref",
            idempotency_key="late-payme",
        )
        confirm_provider_payment(
            payment=cancelled,
            provider_ref="old-click-ref",
            expected_amount=15750,
            expected_currency="UZS",
            allowed_providers={Payment.PROVIDER_INPAY_CLICK, Payment.PROVIDER_INPAY_PAYME},
        )
        cancelled.refresh_from_db()
        sibling.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(cancelled.status, Payment.STATUS_SUCCEEDED)
        self.assertTrue((cancelled.metadata or {}).get("late_pay_recovered"))
        self.assertEqual(sibling.status, Payment.STATUS_CANCELLED)
        self.assertEqual(self.order.status, BuyOrder.STATUS_PAID)
        fulfill.assert_called_once()
        kinds = [c.kwargs.get("kind", "") for c in alert.call_args_list]
        self.assertTrue(any(str(k).startswith("inpay:late_pay_recovered:") for k in kinds))

    @patch("apps.core.ops_alerts.enqueue_ops_loss_alert")
    def test_does_not_recover_when_order_already_paid(self, alert):
        from apps.core.checkout import confirm_provider_payment
        from apps.core.exceptions import ClientError

        self.order.status = BuyOrder.STATUS_PAID
        self.order.save(update_fields=["status"])
        cancelled = Payment.objects.create(
            order=self.order,
            provider=Payment.PROVIDER_INPAY_CLICK,
            status=Payment.STATUS_CANCELLED,
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_to_pay=Decimal("15750"),
            provider_ref="paid-order-ref",
            idempotency_key="late-paid-order",
        )
        with self.assertRaises(ClientError) as ctx:
            confirm_provider_payment(
                payment=cancelled,
                provider_ref="paid-order-ref",
                expected_amount=15750,
                expected_currency="UZS",
                allowed_providers={Payment.PROVIDER_INPAY_CLICK, Payment.PROVIDER_INPAY_PAYME},
            )
        self.assertEqual(ctx.exception.code, "PAYMENT_NOT_PAYABLE")
        cancelled.refresh_from_db()
        self.assertEqual(cancelled.status, Payment.STATUS_CANCELLED)

    @patch("apps.core.tasks.fulfill_buy_order.delay")
    @patch("apps.core.ops_alerts.enqueue_ops_loss_alert")
    def test_admin_process_uses_pending_not_cancelled_click(self, alert, fulfill):
        from apps.core.exceptions import ClientError
        from apps.core.services import admin_process_order

        Payment.objects.create(
            order=self.order,
            provider=Payment.PROVIDER_INPAY_CLICK,
            status=Payment.STATUS_CANCELLED,
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_to_pay=Decimal("15750"),
            checkout_url="https://inpay.uz/pay/old",
            provider_ref="admin-old-click",
            idempotency_key="admin-old",
        )
        pending = Payment.objects.create(
            order=self.order,
            provider=Payment.PROVIDER_CARD_TG,
            status=Payment.STATUS_PENDING,
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_to_pay=Decimal("15000"),
            idempotency_key="admin-p2p",
        )
        # Newest row is cancelled click — process must still pick pending P2P.
        Payment.objects.filter(id=pending.id).update(
            created_at=timezone.now() - timedelta(minutes=5)
        )
        admin_process_order(order_id=str(self.order.id))
        pending.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(pending.status, Payment.STATUS_SUCCEEDED)
        self.assertEqual(self.order.status, BuyOrder.STATUS_PAID)
        fulfill.assert_called_once()

    @patch("apps.core.tasks.fulfill_buy_order.delay")
    def test_admin_process_fails_without_pending_payment(self, fulfill):
        from apps.core.exceptions import ClientError
        from apps.core.services import admin_process_order

        Payment.objects.create(
            order=self.order,
            provider=Payment.PROVIDER_INPAY_CLICK,
            status=Payment.STATUS_CANCELLED,
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_to_pay=Decimal("15750"),
            checkout_url="https://inpay.uz/pay/only-cancelled",
            provider_ref="only-cancelled",
            idempotency_key="admin-only-cancelled",
        )
        with self.assertRaises(ClientError) as ctx:
            admin_process_order(order_id=str(self.order.id))
        self.assertEqual(ctx.exception.code, "PAYMENT_NOT_FOUND")
        fulfill.assert_not_called()


class CheckoutFeeMathTests(TestCase):
    def test_apply_checkout_fee_on_top(self):
        from apps.core.payment_methods import apply_checkout_fee

        charge, fee = apply_checkout_fee(Decimal("10000"), Decimal("5"))
        self.assertEqual(charge, Decimal("10500"))
        self.assertEqual(fee, Decimal("500"))
        charge0, fee0 = apply_checkout_fee(Decimal("10000"), Decimal("0"))
        self.assertEqual(charge0, Decimal("10000"))
        self.assertEqual(fee0, Decimal("0.00"))

    @override_settings(INPAY_MERCHANT_ID="1", INPAY_MERCHANT_TOKEN="t")
    def test_list_methods_include_default_fees(self):
        cache.clear()
        PaymentCard.objects.create(number="8600123412343333", first_name="A", last_name="B")
        cfg = get_or_create_app_config()
        cfg.pay_click_enabled = True
        cfg.pay_payme_enabled = True
        cfg.save()
        methods = {m["id"]: m for m in list_payment_methods()}
        self.assertEqual(methods["p2p_uz"]["fee_percent"], "0.00")
        self.assertEqual(methods["click"]["fee_percent"], "5.00")
        self.assertEqual(methods["payme"]["fee_percent"], "5.00")


@override_settings(
    DEBUG=True,
    INPAY_MERCHANT_ID="1353",
    INPAY_MERCHANT_TOKEN="token",
    INPAY_WEBHOOK_SECRET="",
)
class InpayWebhookApiConfirmTests(TestCase):
    """Without SALT: webhook is a hint; settle only after merchant API says paid."""

    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            username="tg_900010",
            telegram_id=900010,
            telegram_username="apihint",
        )
        self.asset = Asset.objects.create(
            symbol="STARS",
            name="Stars",
            chain="telegram",
            is_enabled=True,
            metadata={"product_type": "stars", "provider": "fragment"},
        )
        self.order = BuyOrder.objects.create(
            user=self.user,
            asset=self.asset,
            number=88010,
            status=BuyOrder.STATUS_PENDING_PAYMENT,
            amount_crypto=Decimal("50"),
            recipient="apihint",
            destination_address="apihint",
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_usdt_cost=Decimal("1"),
            amount_usdt_charged=Decimal("1.2"),
            margin_percent=3,
            idempotency_key="inpay-api-hint-1",
        )

    @patch("apps.core.tasks.fulfill_buy_order.delay")
    @patch("apps.core.ops_alerts.enqueue_ops_loss_alert")
    @patch("apps.core.providers.inpay.get_transaction")
    def test_settles_without_secret_when_api_paid(self, get_tx, alert, fulfill):
        payment = Payment.objects.create(
            order=self.order,
            provider=Payment.PROVIDER_INPAY_CLICK,
            status=Payment.STATUS_PENDING,
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_to_pay=Decimal("15750"),
            checkout_url="https://inpay.uz/pay/x",
            provider_ref="remote-paid-1",
            idempotency_key="api-hint-pay",
        )
        get_tx.return_value = {
            "id": "remote-paid-1",
            "status": "success",
            "amount": 15750,
            "is_paid": True,
        }
        body = (
            f'{{"status":"success","order_id":"{payment.id}",'
            f'"id":"remote-paid-1","amount":15750,"payment_method":"click"}}'
        )
        resp = self.client.post("/api/webhooks/inpay/", data=body, content_type="application/json")
        self.assertEqual(resp.status_code, 200)
        payment.refresh_from_db()
        self.order.refresh_from_db()
        self.assertEqual(payment.status, Payment.STATUS_SUCCEEDED)
        self.assertEqual(self.order.status, BuyOrder.STATUS_PAID)
        fulfill.assert_called_once()
        kinds = [c.kwargs.get("kind", "") for c in alert.call_args_list]
        self.assertIn("inpay:webhook_secret_missing", kinds)

    @patch("apps.core.checkout.confirm_provider_payment")
    @patch("apps.core.ops_alerts.enqueue_ops_loss_alert")
    @patch("apps.core.providers.inpay.get_transaction")
    def test_forged_webhook_without_remote_paid_does_not_settle(self, get_tx, alert, confirm):
        payment = Payment.objects.create(
            order=self.order,
            provider=Payment.PROVIDER_INPAY_CLICK,
            status=Payment.STATUS_PENDING,
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_to_pay=Decimal("15750"),
            checkout_url="https://inpay.uz/pay/x",
            provider_ref="still-pending",
            idempotency_key="forge-pay",
        )
        get_tx.return_value = {"id": "still-pending", "status": "pending", "amount": 15750}
        body = (
            f'{{"status":"success","order_id":"{payment.id}",'
            f'"id":"still-pending","amount":15750,"payment_method":"click"}}'
        )
        resp = self.client.post("/api/webhooks/inpay/", data=body, content_type="application/json")
        self.assertEqual(resp.status_code, 503)
        confirm.assert_not_called()
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.STATUS_PENDING)


@override_settings(
    DEBUG=True,
    INPAY_MERCHANT_ID="1353",
    INPAY_MERCHANT_TOKEN="token",
    INPAY_WEBHOOK_SECRET="cabinet_salt",
)
class InpaySubscriptionClickSettleTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            username="tg_900011",
            telegram_id=900011,
            telegram_username="subclick",
        )
        self.plan = SubscriptionPlan.objects.create(
            code="basic_test",
            title="Basic",
            description="t",
            discount_percent=Decimal("5"),
            price_uzs=Decimal("50000"),
            duration_days=30,
            is_enabled=True,
            sort_order=0,
        )
        self.sub = SubscriptionOrder.objects.create(
            user=self.user,
            plan=self.plan,
            number=99001,
            status=SubscriptionOrder.STATUS_PENDING_PAYMENT,
            fiat_currency="UZS",
            amount_fiat=Decimal("50000"),
            discount_percent=Decimal("5"),
            duration_days=30,
            idempotency_key="sub-inpay-1",
        )

    @patch("apps.core.ops_alerts.enqueue_ops_loss_alert")
    @patch("apps.core.providers.inpay.get_transaction")
    def test_webhook_settles_subscription_after_api_confirm(self, get_tx, alert):
        payment = Payment.objects.create(
            subscription_order=self.sub,
            provider=Payment.PROVIDER_INPAY_PAYME,
            status=Payment.STATUS_PENDING,
            fiat_currency="UZS",
            amount_fiat=Decimal("50000"),
            amount_to_pay=Decimal("52500"),
            checkout_url="https://inpay.uz/pay/sub",
            provider_ref="sub-ref-1",
            idempotency_key="sub-payme-1",
        )
        get_tx.return_value = {
            "id": "sub-ref-1",
            "status": "success",
            "amount": 52500,
            "is_paid": True,
        }
        body = (
            f'{{"status":"success","order_id":"{payment.id}",'
            f'"id":"sub-ref-1","amount":52500,"payment_method":"payme"}}'
        )
        digest = hmac.new(b"cabinet_salt", body.encode(), hashlib.sha256).hexdigest()
        resp = self.client.post(
            "/api/webhooks/inpay/",
            data=body,
            content_type="application/json",
            HTTP_X_INPAY_SIGNATURE=digest,
        )
        self.assertEqual(resp.status_code, 200)
        payment.refresh_from_db()
        self.sub.refresh_from_db()
        self.assertEqual(payment.status, Payment.STATUS_SUCCEEDED)
        self.assertEqual(self.sub.status, SubscriptionOrder.STATUS_PAID)

    @override_settings(INPAY_MERCHANT_ID="1353", INPAY_MERCHANT_TOKEN="token")
    def test_click_payme_listed_for_subscriptions(self):
        PaymentCard.objects.create(number="8600123412344444", first_name="A", last_name="B")
        cfg = get_or_create_app_config()
        cfg.pay_click_enabled = True
        cfg.pay_payme_enabled = True
        cfg.save()
        methods = {m["id"]: m for m in list_payment_methods()}
        self.assertTrue(methods["click"]["available"])
        self.assertTrue(methods["payme"]["available"])

    @patch("apps.core.providers.inpay.create_payment")
    @patch("apps.core.checkout._recover_remote_paid_inpay", return_value=None)
    @patch("apps.core.checkout._peek_inpay_reuse_candidate", return_value=None)
    def test_subscription_checkout_creates_click_invoice(self, _peek, _recover, create_pay):
        cfg = get_or_create_app_config()
        cfg.pay_click_enabled = True
        cfg.save()
        create_pay.return_value = {
            "pay_url": "https://inpay.uz/checkout/abc",
            "provider_ref": "abc",
            "raw": {},
            "ttl_seconds": 1500,
        }
        result = start_checkout(
            user=self.user,
            method=METHOD_CLICK,
            subscription_order_id=str(self.sub.id),
        )
        self.assertTrue(result.get("pay_url"))
        create_pay.assert_called_once()
        self.assertEqual(create_pay.call_args.kwargs.get("payment_method"), "click")
        payment = Payment.objects.filter(subscription_order=self.sub).order_by("-created_at").first()
        self.assertIsNotNone(payment)
        self.assertEqual(payment.provider, Payment.PROVIDER_INPAY_CLICK)


@override_settings(INPAY_MERCHANT_ID="1353", INPAY_MERCHANT_TOKEN="token")
class InpayReconcilePendingTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            username="tg_900012",
            telegram_id=900012,
            telegram_username="recon",
        )
        self.asset = Asset.objects.create(
            symbol="STARS",
            name="Stars",
            chain="telegram",
            is_enabled=True,
            metadata={"product_type": "stars", "provider": "fragment"},
        )
        self.order = BuyOrder.objects.create(
            user=self.user,
            asset=self.asset,
            number=88012,
            status=BuyOrder.STATUS_PENDING_PAYMENT,
            amount_crypto=Decimal("50"),
            recipient="recon",
            destination_address="recon",
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_usdt_cost=Decimal("1"),
            amount_usdt_charged=Decimal("1.2"),
            margin_percent=3,
            idempotency_key="inpay-recon-1",
        )

    @patch("apps.core.tasks.fulfill_buy_order.delay")
    @patch("apps.core.providers.inpay.get_transaction")
    def test_reconcile_settles_remote_paid(self, get_tx, fulfill):
        from apps.core.checkout import reconcile_pending_inpay_payments

        Payment.objects.create(
            order=self.order,
            provider=Payment.PROVIDER_INPAY_CLICK,
            status=Payment.STATUS_PENDING,
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_to_pay=Decimal("15750"),
            checkout_url="https://inpay.uz/pay/recon",
            provider_ref="recon-ref",
            idempotency_key="recon-pay",
        )
        get_tx.return_value = {"id": "recon-ref", "status": "success", "amount": 15750, "is_paid": True}
        out = reconcile_pending_inpay_payments(limit=10)
        self.assertEqual(out["settled"], 1)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, BuyOrder.STATUS_PAID)
        fulfill.assert_called_once()
