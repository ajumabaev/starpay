"""Ops reliability: order numbers, fulfill preflight, API error shape."""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import patch

from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.core.exceptions import ClientError
from apps.core.models import Asset, BuyOrder, OnChainTransfer, User
from apps.core.numbering import LOCK_BUY_ORDER, create_with_unique_number, next_number_for
from apps.core.services import _fulfill_prepare, get_or_create_app_config, retry_safe_treasury_frozen_orders
from apps.core.risk.freeze import FREEZE_SOURCE_SYSTEM


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)
class NumberingRetryTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="tg_num",
            telegram_id=930001,
            telegram_username="numuser",
        )
        self.asset = Asset.objects.create(
            symbol="STARS",
            name="Stars",
            chain="telegram",
            is_enabled=True,
            metadata={"product_type": "stars", "provider": "fragment"},
        )

    def test_create_with_unique_number_retries_integrity_error(self):
        attempts = {"n": 0}

        def allocate() -> int:
            return next_number_for(BuyOrder, lock_key=LOCK_BUY_ORDER)

        def create(number: int) -> BuyOrder:
            attempts["n"] += 1
            if attempts["n"] == 1:
                raise IntegrityError("duplicate key value violates unique constraint")
            return BuyOrder.objects.create(
                user=self.user,
                asset=self.asset,
                number=number,
                status=BuyOrder.STATUS_PENDING_PAYMENT,
                amount_crypto=Decimal("50"),
                recipient="numuser",
                destination_address="numuser",
                fiat_currency="UZS",
                amount_fiat=Decimal("15000"),
                amount_usdt_cost=Decimal("1"),
                amount_usdt_charged=Decimal("1.2"),
                margin_percent=3,
                idempotency_key=f"num-retry-{attempts['n']}",
            )

        order = create_with_unique_number(
            lock_key=LOCK_BUY_ORDER,
            allocate=allocate,
            create=create,
            label="buy_order",
        )
        self.assertEqual(attempts["n"], 2)
        self.assertGreaterEqual(order.number, 1)


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)
class FulfillPreflightTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="tg_pf",
            telegram_id=930002,
            telegram_username="pfuser",
        )
        self.asset = Asset.objects.create(
            symbol="STARS",
            name="Stars",
            chain="telegram",
            is_enabled=True,
            metadata={"product_type": "stars", "provider": "fragment"},
        )
        get_or_create_app_config()
        self.order = BuyOrder.objects.create(
            user=self.user,
            asset=self.asset,
            number=99101,
            status=BuyOrder.STATUS_PAID,
            paid_at=timezone.now(),
            amount_crypto=Decimal("50"),
            recipient="pfuser",
            destination_address="pfuser",
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_usdt_cost=Decimal("5"),
            amount_usdt_charged=Decimal("5.5"),
            margin_percent=3,
            idempotency_key="pf-order-1",
            metadata={"product_type": "stars"},
        )

    @patch("apps.core.services.fragment_client.is_configured", return_value=True)
    @patch("apps.core.services.execution_enabled", return_value=True)
    @patch("apps.core.binance_topup.enqueue_binance_usdt_topup")
    @patch(
        "apps.core.services.fragment_client.payment_methods_to_try",
        side_effect=ClientError("TREASURY_NOT_FUNDED", "underfunded", 503),
    )
    @patch(
        "apps.core.services.fragment_client.get_wallet_balances",
        return_value={"balance_usdt": Decimal("0"), "balance_ton": Decimal("0")},
    )
    def test_underfunded_preflight_no_stuck_claim(self, _bal, _methods, enqueue, _exec, _frag):
        out = _fulfill_prepare(str(self.order.id))
        self.assertFalse(out.get("ok"))
        self.assertEqual(out.get("error"), "TREASURY_NOT_FUNDED")
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, BuyOrder.STATUS_FROZEN)
        self.assertFalse(
            OnChainTransfer.objects.filter(
                order=self.order,
                kind=OnChainTransfer.KIND_PAYOUT,
                status=OnChainTransfer.STATUS_SUBMITTED,
                tx_hash="",
            ).exists()
        )
        enqueue.assert_called()
        kwargs = enqueue.call_args.kwargs
        self.assertTrue(kwargs.get("urgent"))
        self.assertEqual(kwargs.get("need_usdt"), Decimal("5"))

    @patch("apps.core.services.fragment_client.is_configured", return_value=True)
    @patch("apps.core.services.execution_enabled", return_value=True)
    @patch(
        "apps.core.services.fragment_client.payment_methods_to_try",
        return_value=["usdt_ton"],
    )
    @patch(
        "apps.core.services.fragment_client.get_wallet_balances",
        return_value={"balance_usdt": Decimal("20"), "balance_ton": Decimal("1")},
    )
    def test_uninvoked_empty_claim_allows_prepare_retry(self, _bal, _methods, _exec, _frag):
        OnChainTransfer.objects.create(
            order=self.order,
            kind=OnChainTransfer.KIND_PAYOUT,
            status=OnChainTransfer.STATUS_SUBMITTED,
            asset_symbol="STARS",
            amount=self.order.amount_crypto,
            from_address="fragment:wallet",
            to_address="pfuser",
            tx_hash="",
            idempotency_key=f"payout:{self.order.id}",
            metadata={"claim": True},
        )
        OnChainTransfer.objects.create(
            order=self.order,
            kind=OnChainTransfer.KIND_SWAP,
            status=OnChainTransfer.STATUS_SUBMITTED,
            asset_symbol="USDT",
            amount=self.order.amount_usdt_cost,
            from_address="fragment:wallet",
            to_address="stars:@pfuser",
            tx_hash="",
            idempotency_key=f"swap:{self.order.id}",
            metadata={"claim": True},
        )
        out = _fulfill_prepare(str(self.order.id))
        self.assertTrue(out.get("ok"))
        self.assertFalse(out.get("done"))
        claim = OnChainTransfer.objects.get(idempotency_key=f"payout:{self.order.id}")
        self.assertEqual(claim.status, OnChainTransfer.STATUS_SUBMITTED)
        self.assertFalse((claim.metadata or {}).get("fragment_invoke_started"))
        self.assertTrue((claim.metadata or {}).get("retried_after_fail"))
        # Preflight must run again after releasing the uninvoked claim.
        _methods.assert_called()

    @patch("apps.core.services.fragment_client.is_configured", return_value=True)
    @patch("apps.core.services.execution_enabled", return_value=True)
    @patch(
        "apps.core.services.fragment_client.payment_methods_to_try",
        return_value=["usdt_ton"],
    )
    @patch(
        "apps.core.services.fragment_client.get_wallet_balances",
        return_value={"balance_usdt": Decimal("20"), "balance_ton": Decimal("1")},
    )
    def test_funded_preflight_creates_claim(self, _bal, _methods, _exec, _frag):
        out = _fulfill_prepare(str(self.order.id))
        self.assertTrue(out.get("ok"))
        self.assertFalse(out.get("done"))
        claim = OnChainTransfer.objects.get(
            order=self.order,
            kind=OnChainTransfer.KIND_PAYOUT,
            idempotency_key=f"payout:{self.order.id}",
        )
        self.assertEqual(claim.status, OnChainTransfer.STATUS_SUBMITTED)
        self.assertEqual(claim.tx_hash, "")


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
)
class RetrySafeTreasuryFrozenTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="tg_retry",
            telegram_id=930003,
            telegram_username="retryuser",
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
            number=99102,
            status=BuyOrder.STATUS_FROZEN,
            freeze_code="TREASURY_NOT_FUNDED",
            freeze_source=FREEZE_SOURCE_SYSTEM,
            amount_crypto=Decimal("50"),
            recipient="retryuser",
            destination_address="retryuser",
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_usdt_cost=Decimal("5"),
            amount_usdt_charged=Decimal("5.5"),
            margin_percent=3,
            idempotency_key="retry-order-1",
        )

    @patch("apps.core.tasks.fulfill_buy_order.delay")
    def test_retries_safe_frozen_skips_ambiguous_claim(self, delay):
        ambiguous = BuyOrder.objects.create(
            user=self.user,
            asset=self.asset,
            number=99103,
            status=BuyOrder.STATUS_FROZEN,
            freeze_code="TREASURY_NOT_FUNDED",
            freeze_source=FREEZE_SOURCE_SYSTEM,
            amount_crypto=Decimal("50"),
            recipient="retryuser",
            destination_address="retryuser",
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_usdt_cost=Decimal("5"),
            amount_usdt_charged=Decimal("5.5"),
            margin_percent=3,
            idempotency_key="retry-order-2",
        )
        OnChainTransfer.objects.create(
            order=ambiguous,
            kind=OnChainTransfer.KIND_PAYOUT,
            status=OnChainTransfer.STATUS_SUBMITTED,
            asset_symbol="STARS",
            amount=ambiguous.amount_crypto,
            from_address="fragment:wallet",
            to_address="retryuser",
            tx_hash="",
            idempotency_key=f"payout:{ambiguous.id}",
            metadata={"claim": True, "fragment_invoke_started": True},
        )
        out = retry_safe_treasury_frozen_orders()
        self.assertEqual(out["queued"], 1)
        delay.assert_called_once_with(str(self.order.id))
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, BuyOrder.STATUS_PAID)
        ambiguous.refresh_from_db()
        self.assertEqual(ambiguous.status, BuyOrder.STATUS_FROZEN)


class ApiErrorHandlerShapeTests(TestCase):
    def test_handler500_shape_matches_ninja(self):
        from config.handlers import handler500
        from django.test import RequestFactory

        request = RequestFactory().get("/api/orders")
        response = handler500(request)
        self.assertEqual(response.status_code, 500)
        import json

        body = json.loads(response.content)
        self.assertEqual(body["code"], "INTERNAL_ERROR")
        self.assertNotIn("traceback", body)
        self.assertNotIn("detail", body)
