"""Fragment money safety: unreliable balances and ambiguous (no tx_hash) payouts."""

from __future__ import annotations

import asyncio
import os
from datetime import timedelta
from decimal import Decimal
from unittest import skipUnless
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from apps.core import fragment_broadcast, fragment_client, payout_verify, ton_chain
from apps.core.binance_topup import maybe_topup_fragment_usdt
from apps.core.exceptions import ClientError
from apps.core.models import Asset, BuyOrder, OnChainTransfer, User, Wallet
from apps.core.services import (
    FRAGMENT_FULFILL_MAX_DEFERS,
    _claim_safe_to_release_for_fragment_retry,
    _defer_safe_fragment_fulfill,
    _fragment_auto_retry_allowed,
    _fulfill_prepare,
    _mark_order_failed,
    _payout_claim_fragment_invoked,
    _release_empty_payout_claim_for_retry,
    abort_fragment_fulfill_retries,
    get_or_create_app_config,
)

try:
    from ton_core import begin_cell

    HAS_TON_CORE = True
except ImportError:  # pragma: no cover
    HAS_TON_CORE = False

WALLET_RAW = "0:" + "11" * 32
FRAGMENT_DEST_RAW = "0:" + "22" * 32

LOCMEM = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}


def _body_boc(text: str) -> bytes:
    return begin_cell().store_uint(0, 32).store_snake_string(text).end_cell().to_boc()


def _journal(*, minutes_ago: int, outcome: str, body_hash: str | None, amount: int = 5_000_000) -> dict:
    at = timezone.now() - timedelta(minutes=minutes_ago)
    return {
        "state": outcome,
        "wallet": WALLET_RAW,
        "first_at": at.isoformat(),
        "attempts": [
            {
                "at": at.isoformat(),
                "ended_at": (at + timedelta(minutes=2)).isoformat(),
                "outcome": outcome,
                "messages": [
                    {"dest": FRAGMENT_DEST_RAW, "amount": amount, "body_hash": body_hash, "comment": None}
                ],
            }
        ],
    }


def _chain_tx(tx_hash: str, *, body_boc: bytes | None, amount: int = 5_000_000, dest: str = FRAGMENT_DEST_RAW):
    return {
        "hash": tx_hash,
        "utime": int(timezone.now().timestamp()),
        "out_msgs": [
            {
                "destination": {"address": dest},
                "value": amount,
                "raw_body": body_boc.hex() if body_boc else None,
            }
        ],
    }


class _OrderMixin:
    def _make_order(self, *, number: int, status: str = BuyOrder.STATUS_FULFILLING) -> BuyOrder:
        user = User.objects.create_user(
            username=f"tg_safety_{number}",
            telegram_id=940000 + number,
            telegram_username=f"safety{number}",
        )
        asset = Asset.objects.filter(symbol="STARS").first() or Asset.objects.create(
            symbol="STARS",
            name="Stars",
            chain="telegram",
            is_enabled=True,
            metadata={"product_type": "stars", "provider": "fragment"},
        )
        return BuyOrder.objects.create(
            user=user,
            asset=asset,
            number=number,
            status=status,
            paid_at=timezone.now(),
            amount_crypto=Decimal("50"),
            recipient=f"safety{number}",
            destination_address=f"safety{number}",
            fiat_currency="UZS",
            amount_fiat=Decimal("15000"),
            amount_usdt_cost=Decimal("1"),
            amount_usdt_charged=Decimal("1.2"),
            margin_percent=3,
            idempotency_key=f"safety-{number}",
            metadata={"product_type": "stars"},
        )

    def _make_claim(self, order: BuyOrder, *, metadata: dict, status: str = OnChainTransfer.STATUS_SUBMITTED):
        OnChainTransfer.objects.create(
            order=order,
            kind=OnChainTransfer.KIND_SWAP,
            status=status,
            asset_symbol="USDT",
            amount=order.amount_usdt_cost,
            from_address="fragment:wallet",
            to_address="stars:@x",
            tx_hash="",
            idempotency_key=f"swap:{order.id}",
            metadata={"claim": True},
        )
        return OnChainTransfer.objects.create(
            order=order,
            kind=OnChainTransfer.KIND_PAYOUT,
            status=status,
            asset_symbol="STARS",
            amount=order.amount_crypto,
            from_address="fragment:wallet",
            to_address=order.recipient,
            tx_hash="",
            idempotency_key=f"payout:{order.id}",
            metadata={"claim": True, **metadata},
        )


@override_settings(CACHES=LOCMEM)
class UnreliableBalanceTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_tonapi_zero_without_confirmation_is_unknown(self):
        with (
            patch.object(ton_chain, "tonapi_usdt_balance", return_value=Decimal("0")),
            patch.object(ton_chain, "toncenter_usdt_balance", side_effect=ton_chain.ChainUnavailable("429")),
        ):
            self.assertEqual(fragment_client._read_usdt_onchain(WALLET_RAW), (None, "unavailable"))

    def test_toncenter_contradicts_tonapi_zero(self):
        with (
            patch.object(ton_chain, "tonapi_usdt_balance", return_value=Decimal("0")),
            patch.object(ton_chain, "toncenter_usdt_balance", return_value=Decimal("42.5")),
        ):
            self.assertEqual(fragment_client._read_usdt_onchain(WALLET_RAW), (Decimal("42.5"), "toncenter"))

    def test_zero_confirmed_by_both_sources(self):
        with (
            patch.object(ton_chain, "tonapi_usdt_balance", return_value=Decimal("0")),
            patch.object(ton_chain, "toncenter_usdt_balance", return_value=Decimal("0")),
        ):
            self.assertEqual(
                fragment_client._read_usdt_onchain(WALLET_RAW), (Decimal("0"), "tonapi+toncenter")
            )

    def _balances(self, *, tonapi, toncenter):
        cache.delete(fragment_client.WALLET_BALANCE_CACHE_KEY)
        with (
            patch.object(
                fragment_client,
                "_run_with_client",
                return_value={"balance_ton": Decimal("3"), "address": WALLET_RAW},
            ),
            patch.object(ton_chain, "tonapi_usdt_balance", **tonapi),
            patch.object(ton_chain, "toncenter_usdt_balance", **toncenter),
        ):
            return fragment_client.get_wallet_balances()

    def test_unreadable_balance_falls_back_to_last_good(self):
        good = self._balances(tonapi={"return_value": Decimal("80")}, toncenter={"return_value": Decimal("80")})
        self.assertTrue(good["usdt_reliable"])
        down = ton_chain.ChainUnavailable("down")
        bad = self._balances(tonapi={"side_effect": down}, toncenter={"side_effect": down})
        self.assertFalse(bad["usdt_reliable"])
        self.assertEqual(bad["usdt_source"], "last_good")
        self.assertEqual(bad["balance_usdt"], Decimal("80"))

    def test_unknown_balance_never_reports_underfunded(self):
        bal = {
            "balance_usdt": Decimal("0"),
            "balance_ton": Decimal("0.1"),
            "usdt_reliable": False,
            "usdt_source": "unavailable",
        }
        with self.assertRaises(ClientError) as ctx:
            fragment_client.payment_methods_to_try(need_usdt=Decimal("5"), need_ton=Decimal("2"), balances=bal)
        self.assertEqual(ctx.exception.code, "TREASURY_BALANCE_UNKNOWN")

    def test_unknown_usdt_still_pays_with_ton_when_it_covers(self):
        bal = {
            "balance_usdt": Decimal("0"),
            "balance_ton": Decimal("10"),
            "usdt_reliable": False,
            "usdt_source": "unavailable",
        }
        methods = fragment_client.payment_methods_to_try(
            need_usdt=Decimal("5"), need_ton=Decimal("2"), balances=bal
        )
        self.assertEqual(methods, [fragment_client.FRAGMENT_PAYMENT_TON])

    def test_fresh_last_good_usdt_with_margin_is_used(self):
        bal = {
            "balance_usdt": Decimal("100"),
            "balance_ton": Decimal("1"),
            "usdt_reliable": False,
            "usdt_source": "last_good",
            "usdt_age_sec": 120,
        }
        methods = fragment_client.payment_methods_to_try(
            need_usdt=Decimal("5"), need_ton=Decimal("0"), balances=bal
        )
        self.assertEqual(methods, [fragment_client.FRAGMENT_PAYMENT_USDT])

    def test_wallet_read_failure_is_unknown_not_underfunded(self):
        with patch.object(
            fragment_client,
            "get_wallet_balances",
            side_effect=ClientError("FRAGMENT_BLOCKED", "proxy down", 503),
        ):
            with self.assertRaises(ClientError) as ctx:
                fragment_client.payment_methods_to_try(need_usdt=Decimal("5"))
        self.assertEqual(ctx.exception.code, "TREASURY_BALANCE_UNKNOWN")


@override_settings(
    CACHES=LOCMEM,
    DEBUG=True,
    BINANCE_API_KEY="test-key",
    BINANCE_API_SECRET="test-secret",
)
class TopupSkipsUnknownBalanceTests(TestCase):
    def setUp(self):
        cache.clear()
        wallet = Wallet.objects.order_by("id").first() or Wallet()
        wallet.address = "UQDtR1lZ1lZ1lZ1lZ1lZ1lZ1lZ1lZ1lZ1lZ1lZ1lZ1lZ1lZ"
        wallet.swap_execution_enabled = True
        wallet.binance_topup_enabled = True
        wallet.binance_usdt_min_threshold = Decimal("20")
        wallet.binance_usdt_topup_amount = Decimal("50")
        wallet.binance_pending_withdraw_id = ""
        wallet.binance_pending_amount = Decimal("0")
        wallet.binance_awaiting_credit_until = None
        wallet.binance_topup_status = ""
        wallet.save()

    def test_false_zero_does_not_withdraw(self):
        bal = {
            "balance_usdt": Decimal("0"),
            "balance_ton": Decimal("1"),
            "usdt_reliable": False,
            "usdt_source": "unavailable",
        }
        with (
            patch("apps.core.fragment_client.get_wallet_balances", return_value=bal),
            patch("apps.core.binance_client.withdraw_usdt_ton") as withdraw,
        ):
            result = maybe_topup_fragment_usdt(force=True)
        withdraw.assert_not_called()
        self.assertEqual(result.get("reason"), "balance_unknown")


class FragmentErrorMappingTests(TestCase):
    def test_confirmation_timeout_is_unconfirmed_not_blocked(self):
        class ConfirmationTimeout(Exception):
            pass

        err = fragment_client._map_fragment_error(
            ConfirmationTimeout("Transaction confirmation timed out. TON may have been sent")
        )
        self.assertEqual(err.code, "FRAGMENT_TX_UNCONFIRMED")

    def test_wrapped_client_error_is_unwrapped(self):
        inner = ClientError("FRAGMENT_TX_ALREADY_BROADCAST", "dup", 409)
        try:
            try:
                raise inner
            except ClientError as exc:
                raise RuntimeError("UnexpectedError") from exc
        except RuntimeError as outer:
            self.assertIs(fragment_client._map_fragment_error(outer), inner)

    def test_unexpected_error_unwraps_transient_cause(self):
        class UnexpectedError(Exception):
            pass

        try:
            try:
                raise TimeoutError("connection timed out")
            except TimeoutError as inner:
                raise UnexpectedError("Unexpected error during operation: connection timed out") from inner
        except UnexpectedError as outer:
            err = fragment_client._map_fragment_error(outer)
        self.assertEqual(err.code, "FRAGMENT_BLOCKED")

    def test_unconfirmed_broadcast_never_falls_back_to_other_method(self):
        calls: list[str] = []

        def once(**kwargs):
            calls.append(kwargs["payment_method"])
            raise ClientError("FRAGMENT_TX_UNCONFIRMED", "timeout", 502)

        with (
            patch.object(
                fragment_client,
                "get_stars_price_quote",
                return_value={"usd": Decimal("1"), "ton": Decimal("0.3")},
            ),
            patch.object(
                fragment_client,
                "payment_methods_to_try",
                return_value=[fragment_client.FRAGMENT_PAYMENT_USDT, fragment_client.FRAGMENT_PAYMENT_TON],
            ),
            patch.object(fragment_client, "fragment_show_sender", return_value=False),
            patch.object(fragment_client, "_purchase_stars_once", side_effect=once),
        ):
            with self.assertRaises(ClientError) as ctx:
                fragment_client.purchase_stars(username="someone", quantity=50)
        self.assertEqual(ctx.exception.code, "FRAGMENT_TX_UNCONFIRMED")
        self.assertEqual(calls, [fragment_client.FRAGMENT_PAYMENT_USDT])


async def _inline_to_thread(func, /, *args, **kwargs):
    return func(*args, **kwargs)


@override_settings(CACHES=LOCMEM)
class FragmentFulfillDeferTests(_OrderMixin, TransactionTestCase):
    def test_defer_fragment_error_keeps_order_live_and_schedules_retry(self):
        order = self._make_order(number=901)
        self._make_claim(order, metadata={})
        with patch("apps.core.tasks.fulfill_buy_order.apply_async") as apply_async:
            out = _defer_safe_fragment_fulfill(
                order,
                exc=ClientError(
                    "FRAGMENT_ERROR",
                    "Unexpected error during operation: proxy glitch",
                    502,
                ),
            )
        self.assertTrue(out and out.get("deferred"))
        order.refresh_from_db()
        self.assertEqual(order.status, BuyOrder.STATUS_FULFILLING)
        self.assertFalse(order.freeze_code)
        self.assertEqual(order.metadata.get("fragment_fulfill_defers"), 1)
        apply_async.assert_called_once()

    def test_defer_budget_exhausted_returns_none(self):
        order = self._make_order(number=902)
        order.metadata = {"fragment_fulfill_defers": FRAGMENT_FULFILL_MAX_DEFERS}
        order.save(update_fields=["metadata"])
        out = _defer_safe_fragment_fulfill(
            order,
            exc=ClientError("FRAGMENT_ERROR", "still failing", 502),
        )
        self.assertIsNone(out)

    def test_defer_refused_when_broadcast_journal_uncertain(self):
        order = self._make_order(number=903)
        self._make_claim(
            order,
            metadata={
                "fragment_tx_tracking": True,
                "fragment_tx": {"state": "uncertain", "attempts": [{"outcome": "uncertain"}]},
            },
        )
        self.assertFalse(_claim_safe_to_release_for_fragment_retry(
            OnChainTransfer.objects.filter(order=order).first()
        ))
        out = _defer_safe_fragment_fulfill(
            order,
            exc=ClientError("FRAGMENT_ERROR", "timeout after send", 502),
        )
        self.assertIsNone(out)

    def test_release_refused_when_journal_uncertain(self):
        order = self._make_order(number=904)
        self._make_claim(
            order,
            metadata={
                "fragment_tx_tracking": True,
                "fragment_tx": {"state": "uncertain", "attempts": []},
            },
        )
        self.assertFalse(_release_empty_payout_claim_for_retry(order, reason="test"))
        self.claim = OnChainTransfer.objects.filter(order=order, kind=OnChainTransfer.KIND_PAYOUT).first()
        self.assertEqual(self.claim.status, OnChainTransfer.STATUS_SUBMITTED)

    def test_defer_skipped_after_abort(self):
        order = self._make_order(number=905)
        self._make_claim(order, metadata={})
        abort_fragment_fulfill_retries(order, reason="admin_freeze")
        order.refresh_from_db()
        self.assertFalse(_fragment_auto_retry_allowed(order))
        out = _defer_safe_fragment_fulfill(
            order,
            exc=ClientError("FRAGMENT_ERROR", "x", 502),
        )
        self.assertIsNone(out)

    def test_defer_skipped_when_manual_fulfill_only(self):
        order = self._make_order(number=906)
        order.manual_fulfill_only = True
        order.save(update_fields=["manual_fulfill_only", "updated_at"])
        self.assertFalse(_fragment_auto_retry_allowed(order))


@override_settings(CACHES=LOCMEM)
class BroadcastGuardTests(_OrderMixin, TestCase):
    def setUp(self):
        cache.clear()
        self.order = self._make_order(number=99501)
        self.claim = self._make_claim(self.order, metadata={"fragment_invoke_started": True})
        self.patches = [
            patch.object(fragment_broadcast, "close_old_connections", lambda: None),
            patch.object(fragment_broadcast.asyncio, "to_thread", _inline_to_thread),
            patch.object(fragment_broadcast, "_fragment_wallet_address", return_value=WALLET_RAW),
            patch.dict(os.environ, {"DJANGO_ALLOW_ASYNC_UNSAFE": "true"}),
        ]
        for p in self.patches:
            p.start()
        self.addCleanup(lambda: [p.stop() for p in self.patches])

    def _tx_data(self):
        return {"transaction": {"messages": [{"address": FRAGMENT_DEST_RAW, "amount": "5000000", "payload": ""}]}}

    def test_second_broadcast_refused_while_first_may_have_landed(self):
        guard = fragment_broadcast.BroadcastGuard(str(self.order.id))
        guard.before_broadcast(fragment_broadcast.snapshot_messages(self._tx_data()))
        self.claim.refresh_from_db()
        self.assertTrue(_payout_claim_fragment_invoked(self.claim))
        with self.assertRaises(ClientError) as ctx:
            guard.before_broadcast([])
        self.assertEqual(ctx.exception.code, "FRAGMENT_TX_ALREADY_BROADCAST")

    def _run_wrapped(self, error: Exception):
        """Run the execute_transaction wrapper; journal writes are recorded, then replayed sync."""
        calls: list[tuple[str, dict]] = []

        async def original(client, data):
            raise error

        with fragment_broadcast.guard_order(str(self.order.id)) as guard:
            with (
                patch.object(guard, "before_broadcast", side_effect=lambda m: calls.append(("before", {"m": m}))),
                patch.object(guard, "after_broadcast", side_effect=lambda **kw: calls.append(("after", kw))),
            ):
                try:
                    asyncio.run(fragment_broadcast._wrap(original)(None, self._tx_data()))
                except BaseException as exc:  # noqa: BLE001
                    raised = exc
            started = fragment_broadcast.broadcast_started()
        real = fragment_broadcast.BroadcastGuard(str(self.order.id))
        for name, kwargs in calls:
            if name == "before":
                real.before_broadcast(kwargs["m"])
            else:
                real.after_broadcast(**kwargs)
        self.claim.refresh_from_db()
        return raised, started

    def test_pre_send_failure_is_not_sent_and_retryable(self):
        raised, started = self._run_wrapped(RuntimeError("Insufficient balance: 0.1 < 0.3"))
        self.assertIsInstance(raised, RuntimeError)
        self.assertFalse(started)
        self.assertEqual(fragment_broadcast.journal_state(self.claim.metadata), "not_sent")
        self.assertFalse(_payout_claim_fragment_invoked(self.claim))

    def test_timeout_after_send_is_uncertain(self):
        raised, started = self._run_wrapped(
            RuntimeError("Transaction confirmation timed out. TON may have been sent")
        )
        self.assertIsInstance(raised, ClientError)
        self.assertEqual(raised.code, "FRAGMENT_TX_UNCONFIRMED")
        self.assertTrue(started)
        self.assertEqual(fragment_broadcast.journal_state(self.claim.metadata), "uncertain")
        self.assertTrue(_payout_claim_fragment_invoked(self.claim))

    def test_freeze_keeps_maybe_sent_claim_submitted(self):
        guard = fragment_broadcast.BroadcastGuard(str(self.order.id))
        guard.before_broadcast([])
        guard.after_broadcast(outcome="uncertain", error="timeout")
        with (
            patch("apps.core.services._enqueue_payout_verify") as verify,
            patch("apps.core.binance_topup.enqueue_binance_usdt_topup"),
            patch("apps.core.ops_alerts.enqueue_order_frozen_alert"),
        ):
            _mark_order_failed(self.order, code="FRAGMENT_TX_UNCONFIRMED", reason="timeout")
        self.claim.refresh_from_db()
        self.assertEqual(self.claim.status, OnChainTransfer.STATUS_SUBMITTED)
        verify.assert_called_once()


@override_settings(CACHES=LOCMEM)
class PrepareAmbiguousClaimTests(_OrderMixin, TestCase):
    def setUp(self):
        cache.clear()
        get_or_create_app_config()
        self.order = self._make_order(number=99601)

    @patch("apps.core.services.fragment_client.is_configured", return_value=True)
    @patch("apps.core.services.execution_enabled", return_value=True)
    @patch("apps.core.services._enqueue_payout_verify")
    def test_maybe_sent_claim_blocks_and_schedules_chain_check(self, verify, _exec, _frag):
        self._make_claim(
            self.order,
            metadata={
                "fragment_invoke_started": True,
                "fragment_tx_tracking": True,
                "fragment_tx": _journal(minutes_ago=1, outcome="uncertain", body_hash="ab"),
            },
        )
        with patch("apps.core.ops_alerts.enqueue_ops_loss_alert"):
            out = _fulfill_prepare(str(self.order.id))
        self.assertEqual(out.get("error"), "fulfill_claim_no_hash")
        verify.assert_called_once()

    @patch("apps.core.services.fragment_client.is_configured", return_value=True)
    @patch("apps.core.services.execution_enabled", return_value=True)
    @patch("apps.core.services.fragment_client.payment_methods_to_try", return_value=["usdt_ton"])
    @patch(
        "apps.core.services.fragment_client.get_wallet_balances",
        return_value={"balance_usdt": Decimal("20"), "balance_ton": Decimal("1")},
    )
    def test_verified_not_sent_claim_is_retried(self, _bal, _methods, _exec, _frag):
        self._make_claim(
            self.order,
            metadata={
                "fragment_invoke_started": True,
                "fragment_tx_tracking": True,
                "fragment_tx": _journal(minutes_ago=30, outcome="not_sent", body_hash="ab"),
            },
        )
        out = _fulfill_prepare(str(self.order.id))
        self.assertTrue(out.get("ok"))
        self.assertFalse(out.get("done"))

    @patch("apps.core.services.fragment_client.is_configured", return_value=True)
    @patch("apps.core.services.execution_enabled", return_value=True)
    @patch(
        "apps.core.services.fragment_client.payment_methods_to_try",
        side_effect=ClientError("TREASURY_BALANCE_UNKNOWN", "tonapi down", 503),
    )
    @patch(
        "apps.core.services.fragment_client.get_wallet_balances",
        return_value={"balance_usdt": Decimal("0"), "balance_ton": Decimal("0"), "usdt_reliable": False},
    )
    @patch("apps.core.tasks.fulfill_buy_order.apply_async")
    @patch("apps.core.binance_topup.enqueue_binance_usdt_topup")
    def test_unknown_balance_defers_instead_of_freezing(self, topup, apply_async, _bal, _methods, _exec, _frag):
        with self.captureOnCommitCallbacks(execute=True):
            out = _fulfill_prepare(str(self.order.id))
        self.assertTrue(out.get("deferred"))
        self.order.refresh_from_db()
        self.assertNotEqual(self.order.status, BuyOrder.STATUS_FROZEN)
        self.assertEqual(self.order.metadata.get("balance_unknown_defers"), 1)
        apply_async.assert_called_once()
        topup.assert_not_called()


@skipUnless(HAS_TON_CORE, "ton-core not installed")
@override_settings(CACHES=LOCMEM)
class PayoutVerifyTests(_OrderMixin, TestCase):
    def setUp(self):
        cache.clear()
        self.body = _body_boc("Telegram Stars purchase. Ref#abc")
        self.body_hash = ton_chain.payload_hash_from_hex(self.body.hex())
        self.order = self._make_order(number=99701)
        patcher = patch.object(payout_verify, "_alert")
        patcher.start()
        self.addCleanup(patcher.stop)

    def _claim(self, *, minutes_ago: int, outcome: str = "uncertain"):
        return self._make_claim(
            self.order,
            metadata={
                "fragment_invoke_started": True,
                "fragment_invoke_started_at": (timezone.now() - timedelta(minutes=minutes_ago)).isoformat(),
                "fragment_tx_tracking": True,
                "fragment_tx": _journal(minutes_ago=minutes_ago, outcome=outcome, body_hash=self.body_hash),
            },
        )

    def test_matching_payment_completes_order(self):
        self._claim(minutes_ago=5)
        txs = [_chain_tx("other", body_boc=_body_boc("someone else")), _chain_tx("deadbeef", body_boc=self.body)]
        with (
            patch.object(ton_chain, "wallet_transactions", return_value=txs),
            patch.object(ton_chain, "trace_succeeded", return_value=True),
            patch("apps.core.rewards.schedule_referral_accrual"),
        ):
            out = payout_verify.resolve_ambiguous_payout(str(self.order.id), source="test")
        self.assertEqual(out["verdict"], "sent")
        self.assertTrue(out["applied"])
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, BuyOrder.STATUS_COMPLETED)
        self.assertEqual(self.order.payout_tx_hash, "deadbeef")
        claim = OnChainTransfer.objects.get(idempotency_key=f"payout:{self.order.id}")
        self.assertEqual(claim.status, OnChainTransfer.STATUS_CONFIRMED)

    def test_no_payment_after_window_releases_and_requeues(self):
        self._claim(minutes_ago=30)
        txs = [_chain_tx("other", body_boc=_body_boc("someone else"))]
        with (
            patch.object(ton_chain, "wallet_transactions", return_value=txs),
            patch("apps.core.tasks.fulfill_buy_order.delay") as delay,
        ):
            out = payout_verify.resolve_ambiguous_payout(str(self.order.id), source="test")
        self.assertEqual(out["verdict"], "not_sent")
        self.assertTrue(out["requeued"])
        delay.assert_called_once_with(str(self.order.id))
        claim = OnChainTransfer.objects.get(idempotency_key=f"payout:{self.order.id}")
        self.assertEqual(claim.status, OnChainTransfer.STATUS_FAILED)
        self.assertEqual(fragment_broadcast.journal_state(claim.metadata), "not_sent")
        self.assertFalse(_payout_claim_fragment_invoked(claim))

    def test_recent_attempt_is_pending(self):
        self._claim(minutes_ago=1)
        with patch.object(ton_chain, "wallet_transactions", return_value=[]):
            verdict = payout_verify.verify_payout_claim(
                OnChainTransfer.objects.get(idempotency_key=f"payout:{self.order.id}")
            )
        self.assertEqual(verdict.verdict, "pending")

    def test_chain_unavailable_is_unknown_and_not_applied(self):
        self._claim(minutes_ago=30)
        with patch.object(ton_chain, "wallet_transactions", side_effect=ton_chain.ChainUnavailable("429")):
            out = payout_verify.resolve_ambiguous_payout(str(self.order.id), source="test")
        self.assertEqual(out["verdict"], "unknown")
        self.assertFalse(out["applied"])
        claim = OnChainTransfer.objects.get(idempotency_key=f"payout:{self.order.id}")
        self.assertEqual(claim.status, OnChainTransfer.STATUS_SUBMITTED)

    def test_bounced_payment_is_not_completed(self):
        self._claim(minutes_ago=5)
        with (
            patch.object(ton_chain, "wallet_transactions", return_value=[_chain_tx("feed", body_boc=self.body)]),
            patch.object(ton_chain, "trace_succeeded", return_value=False),
        ):
            out = payout_verify.resolve_ambiguous_payout(str(self.order.id), source="test")
        self.assertEqual(out["verdict"], "bounced")
        self.order.refresh_from_db()
        self.assertNotEqual(self.order.status, BuyOrder.STATUS_COMPLETED)

    def test_legacy_claim_only_lists_candidates(self):
        self._make_claim(
            self.order,
            metadata={
                "fragment_invoke_started": True,
                "fragment_invoke_started_at": (timezone.now() - timedelta(minutes=10)).isoformat(),
            },
        )
        with (
            patch.object(fragment_broadcast, "_fragment_wallet_address", return_value=WALLET_RAW),
            patch.object(ton_chain, "wallet_transactions", return_value=[_chain_tx("cafe", body_boc=self.body)]),
        ):
            out = payout_verify.resolve_ambiguous_payout(str(self.order.id), source="test")
        self.assertEqual(out["verdict"], "unknown")
        self.assertFalse(out["applied"])
        self.assertEqual(out["candidates"][0]["tx_hash"], "cafe")
