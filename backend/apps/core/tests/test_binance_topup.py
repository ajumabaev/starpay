"""Binance USDT (TON) auto top-up for the Fragment treasury wallet."""

from __future__ import annotations

from decimal import ROUND_UP, Decimal
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings

from apps.core.binance_client import align_withdraw_amount, gross_withdraw_for_net, quantize_usdt
from apps.core.binance_topup import maybe_topup_fragment_usdt, validate_topup_amounts
from apps.core.exceptions import ClientError
from apps.core.models import Wallet


def _net(**overrides):
    data = {
        "free": Decimal("1000"),
        "balances": {"USDT": Decimal("1000"), "TON": Decimal("0"), "UZS": Decimal("0")},
        "withdraw_enable": True,
        "withdraw_min": Decimal("10"),
        "withdraw_fee": Decimal("0.3"),
        "withdraw_integer_multiple": Decimal("0.000001"),
        "network": "TON",
    }
    data.update(overrides)
    return data


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
    DEBUG=True,
    BINANCE_API_KEY="test-key",
    BINANCE_API_SECRET="test-secret",
)
class BinanceTopupTests(TestCase):
    def setUp(self):
        cache.clear()
        wallet = Wallet.objects.order_by("id").first()
        if wallet is None:
            wallet = Wallet()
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
        self.wallet = wallet

    def test_validate_amount_must_exceed_threshold(self):
        with self.assertRaises(ClientError) as ctx:
            validate_topup_amounts(threshold=Decimal("50"), amount=Decimal("50"))
        self.assertEqual(ctx.exception.code, "BINANCE_CONFIG")
        # No hardcoded 10 USDT floor — Binance withdrawMin is applied at withdraw time.
        validate_topup_amounts(threshold=Decimal("3"), amount=Decimal("5"))
        validate_topup_amounts(threshold=Decimal("20"), amount=Decimal("50"))

    def test_gross_bumps_to_binance_withdraw_min(self):
        # Net 5 + fee 0.3 → need 5.3, but Binance min 10 → gross becomes 10.
        self.assertEqual(
            gross_withdraw_for_net(
                net=Decimal("5"),
                fee=Decimal("0.3"),
                integer_multiple=Decimal("0.000001"),
                withdraw_min=Decimal("10"),
            ),
            Decimal("10"),
        )

    def test_align_and_gross_includes_fee(self):
        self.assertEqual(quantize_usdt(Decimal("50.1234567")), Decimal("50.123456"))
        self.assertEqual(
            align_withdraw_amount(Decimal("50.19"), integer_multiple=Decimal("0.1")),
            Decimal("50.1"),
        )
        self.assertEqual(
            align_withdraw_amount(
                Decimal("50.19"),
                integer_multiple=Decimal("0.1"),
                rounding=ROUND_UP,
            ),
            Decimal("50.2"),
        )
        self.assertEqual(
            gross_withdraw_for_net(
                net=Decimal("50"),
                fee=Decimal("0.3"),
                integer_multiple=Decimal("0.000001"),
                withdraw_min=Decimal("10"),
            ),
            Decimal("50.300000"),
        )

    def test_skip_when_disabled(self):
        self.wallet.binance_topup_enabled = False
        self.wallet.save(update_fields=["binance_topup_enabled"])
        result = maybe_topup_fragment_usdt()
        self.assertEqual(result["reason"], "disabled")

    def test_skip_when_funded(self):
        with (
            patch("apps.core.binance_topup._fragment_usdt", return_value=Decimal("80")),
            patch("apps.core.binance_client.withdraw_usdt_ton") as withdraw,
        ):
            result = maybe_topup_fragment_usdt()
        self.assertEqual(result["reason"], "funded")
        withdraw.assert_not_called()

    def test_submits_gross_so_net_arrives(self):
        funded = {
            "ok": True,
            "usdt": Decimal("1000"),
            "need": Decimal("50.3"),
            "balances": {"USDT": Decimal("1000")},
            "steps": [],
        }
        with (
            patch("apps.core.binance_topup._fragment_usdt", return_value=Decimal("5")),
            patch("apps.core.binance_client.travel_rule_required", return_value=False),
            patch("apps.core.binance_client.get_usdt_ton_network", return_value=_net()),
            patch("apps.core.binance_client.ensure_spot_usdt", return_value=funded),
            patch(
                "apps.core.binance_client.withdraw_usdt_ton",
                return_value={"id": "wd1"},
            ) as withdraw,
            patch("apps.core.binance_topup._alert"),
        ):
            result = maybe_topup_fragment_usdt()
        self.assertTrue(result["ok"])
        self.assertEqual(result["reason"], "submitted")
        self.assertEqual(Decimal(result["amount"]), Decimal("50"))
        self.assertEqual(Decimal(result["gross"]), Decimal("50.3"))
        withdraw.assert_called_once()
        kwargs = withdraw.call_args.kwargs
        self.assertEqual(kwargs["address"], self.wallet.address)
        self.assertEqual(kwargs["amount"], Decimal("50.300000"))
        self.wallet.refresh_from_db()
        self.assertTrue(self.wallet.binance_pending_withdraw_id)
        self.assertEqual(self.wallet.binance_pending_amount, Decimal("50"))

    def test_order_shortfall_tops_up_even_above_admin_threshold(self):
        """Fragment has some USDT but not enough for the stuck order — still withdraw."""
        from apps.core.binance_topup import NEED_USDT_KEY

        # Admin threshold 20, Fragment has 25 (above threshold) but order needs 50.
        cache.set(NEED_USDT_KEY, "50", timeout=600)
        funded = {
            "ok": True,
            "usdt": Decimal("1000"),
            "need": Decimal("45.3"),
            "balances": {"USDT": Decimal("1000")},
            "steps": [],
        }
        with (
            patch("apps.core.binance_topup._fragment_usdt", return_value=Decimal("25")),
            patch("apps.core.binance_client.travel_rule_required", return_value=False),
            patch("apps.core.binance_client.get_usdt_ton_network", return_value=_net()),
            patch("apps.core.binance_client.ensure_spot_usdt", return_value=funded) as ensure,
            patch(
                "apps.core.binance_client.withdraw_usdt_ton",
                return_value={"id": "wd-short"},
            ) as withdraw,
            patch("apps.core.binance_topup._alert"),
        ):
            result = maybe_topup_fragment_usdt()
        self.assertEqual(result["reason"], "submitted")
        # shortfall 25 + buffer max(threshold 20, 25% of 50) → net 45.
        self.assertEqual(Decimal(result["amount"]), Decimal("45"))
        ensure.assert_called_once()
        withdraw.assert_called_once()

    def test_shrinks_oversized_buffer_to_fit_spot(self):
        """Regression: Spot ~13.2 must still top up shortfall ~3.4 (was failing on +10 buffer)."""
        from apps.core.binance_topup import NEED_USDT_KEY

        cache.set(NEED_USDT_KEY, "5.775", timeout=600)
        # First ensure call fails for buffered gross; second succeeds after shrink.
        ensure_calls = {
            "n": 0,
            "asks": [],
        }

        def ensure_side_effect(gross):
            ensure_calls["n"] += 1
            ensure_calls["asks"].append(Decimal(gross))
            spot = Decimal("13.20982066")
            if Decimal(gross) > spot:
                return {
                    "ok": False,
                    "usdt": spot,
                    "need": Decimal(gross),
                    "balances": {"USDT": spot, "TON": Decimal("0"), "UZS": Decimal("0")},
                    "steps": [],
                }
            return {
                "ok": True,
                "usdt": spot,
                "need": Decimal(gross),
                "balances": {"USDT": spot},
                "steps": [],
            }

        with (
            patch("apps.core.binance_topup._fragment_usdt", return_value=Decimal("2.3372")),
            patch("apps.core.binance_client.travel_rule_required", return_value=False),
            patch(
                "apps.core.binance_client.get_usdt_ton_network",
                return_value=_net(free=Decimal("13.20982066"), withdraw_min=Decimal("10")),
            ),
            patch("apps.core.binance_client.ensure_spot_usdt", side_effect=ensure_side_effect),
            patch(
                "apps.core.binance_client.withdraw_usdt_ton",
                return_value={"id": "wd-fit"},
            ) as withdraw,
            patch("apps.core.binance_topup._alert"),
        ):
            # Lower admin threshold so buffer isn't huge from threshold alone.
            self.wallet.binance_usdt_min_threshold = Decimal("2")
            self.wallet.binance_usdt_topup_amount = Decimal("50")
            self.wallet.save(
                update_fields=["binance_usdt_min_threshold", "binance_usdt_topup_amount"]
            )
            result = maybe_topup_fragment_usdt()
        self.assertEqual(result["reason"], "submitted", result)
        withdraw.assert_called_once()
        # Gross must fit Spot (withdraw min 10 is fine).
        self.assertLessEqual(Decimal(withdraw.call_args.kwargs["amount"]), Decimal("13.20982066"))

    def test_order_need_raises_effective_threshold(self):
        from apps.core.binance_topup import NEED_USDT_KEY

        cache.set(NEED_USDT_KEY, "80", timeout=600)
        with (
            patch("apps.core.binance_topup._fragment_usdt", return_value=Decimal("50")),
            patch("apps.core.binance_client.travel_rule_required", return_value=False),
            patch("apps.core.binance_client.get_usdt_ton_network", return_value=_net()),
            patch(
                "apps.core.binance_client.ensure_spot_usdt",
                return_value={
                    "ok": True,
                    "usdt": Decimal("1000"),
                    "need": Decimal("50.3"),
                    "balances": {"USDT": Decimal("1000")},
                    "steps": [],
                },
            ),
            patch(
                "apps.core.binance_client.withdraw_usdt_ton",
                return_value={"id": "wd-need"},
            ) as withdraw,
            patch("apps.core.binance_topup._alert"),
        ):
            result = maybe_topup_fragment_usdt()
        # 50 USDT is above admin threshold 20 but below order need 80 — must top up.
        self.assertEqual(result["reason"], "submitted")
        withdraw.assert_called_once()

    def test_converts_when_spot_usdt_short(self):
        funded = {
            "ok": True,
            "usdt": Decimal("50.3"),
            "need": Decimal("50.3"),
            "balances": {"USDT": Decimal("50.3"), "TON": Decimal("0")},
            "steps": [{"ok": True, "asset": "TON", "got": Decimal("47.3")}],
        }
        with (
            patch("apps.core.binance_topup._fragment_usdt", return_value=Decimal("1")),
            patch("apps.core.binance_client.travel_rule_required", return_value=False),
            patch(
                "apps.core.binance_client.get_usdt_ton_network",
                return_value=_net(free=Decimal("3"), balances={"USDT": Decimal("3"), "TON": Decimal("20")}),
            ),
            patch("apps.core.binance_client.ensure_spot_usdt", return_value=funded) as ensure,
            patch(
                "apps.core.binance_client.withdraw_usdt_ton",
                return_value={"id": "wd2"},
            ) as withdraw,
            patch("apps.core.binance_topup._alert"),
        ):
            result = maybe_topup_fragment_usdt()
        self.assertEqual(result["reason"], "submitted")
        ensure.assert_called_once()
        self.assertEqual(ensure.call_args.args[0], Decimal("50.300000"))
        withdraw.assert_called_once()

    def test_skips_while_pending(self):
        self.wallet.binance_pending_withdraw_id = "sppending1"
        self.wallet.save(update_fields=["binance_pending_withdraw_id"])
        with (
            patch(
                "apps.core.binance_client.get_withdraw_by_order_id",
                return_value={"status": 4, "withdrawOrderId": "sppending1"},
            ),
            patch("apps.core.binance_client.withdraw_usdt_ton") as withdraw,
        ):
            result = maybe_topup_fragment_usdt()
        self.assertEqual(result["reason"], "pending")
        withdraw.assert_not_called()

    def test_underfunded_binance_does_not_withdraw(self):
        funded = {
            "ok": False,
            "usdt": Decimal("3"),
            "need": Decimal("50.3"),
            "balances": {"USDT": Decimal("3"), "TON": Decimal("0"), "UZS": Decimal("0")},
            "steps": [],
        }
        with (
            patch("apps.core.binance_topup._fragment_usdt", return_value=Decimal("1")),
            patch("apps.core.binance_client.travel_rule_required", return_value=False),
            patch("apps.core.binance_client.get_usdt_ton_network", return_value=_net(free=Decimal("3"))),
            patch("apps.core.binance_client.ensure_spot_usdt", return_value=funded),
            patch("apps.core.binance_client.withdraw_usdt_ton") as withdraw,
            patch("apps.core.binance_topup._alert_throttled") as alert,
        ):
            result = maybe_topup_fragment_usdt()
        self.assertEqual(result["reason"], "binance_underfunded")
        withdraw.assert_not_called()
        alert.assert_called()
        self.assertEqual(alert.call_args.args[0], "binance_underfunded")

    @override_settings(BINANCE_API_KEY="", BINANCE_API_SECRET="")
    def test_missing_env_keys(self):
        result = maybe_topup_fragment_usdt()
        self.assertEqual(result["reason"], "no_keys")
        self.assertFalse(result["ok"])

    def test_force_still_requires_enabled(self):
        self.wallet.binance_topup_enabled = False
        self.wallet.save(update_fields=["binance_topup_enabled"])
        result = maybe_topup_fragment_usdt(force=True)
        self.assertEqual(result["reason"], "disabled")
        self.assertFalse(result["ok"])

    def test_enqueue_coalesces_burst(self):
        from apps.core.binance_topup import enqueue_binance_usdt_topup

        with patch("apps.core.tasks.maybe_binance_usdt_topup_task.delay") as delay:
            self.assertTrue(enqueue_binance_usdt_topup())
            self.assertFalse(enqueue_binance_usdt_topup())
            self.assertFalse(enqueue_binance_usdt_topup())
        delay.assert_called_once()

    def test_healthy_skip_avoids_network(self):
        from apps.core.binance_topup import HEALTHY_KEY

        cache.set(HEALTHY_KEY, "1", timeout=60)
        with (
            patch("apps.core.binance_topup._fragment_usdt") as frag,
            patch("apps.core.binance_client.withdraw_usdt_ton") as withdraw,
        ):
            result = maybe_topup_fragment_usdt()
        self.assertEqual(result["reason"], "healthy_skip")
        frag.assert_not_called()
        withdraw.assert_not_called()

    def test_spent_enqueue_bypasses_healthy(self):
        from apps.core.binance_topup import HEALTHY_KEY, enqueue_binance_usdt_topup

        cache.set(HEALTHY_KEY, "1", timeout=60)
        with patch("apps.core.tasks.maybe_binance_usdt_topup_task.delay") as delay:
            self.assertTrue(enqueue_binance_usdt_topup(spent=True))
        delay.assert_called_once()
        self.assertIsNone(cache.get(HEALTHY_KEY))

    def test_pending_only_idle_skips_network(self):
        with (
            patch("apps.core.binance_topup._fragment_usdt") as frag,
            patch("apps.core.binance_client.get_withdraw_by_order_id") as hist,
        ):
            result = maybe_topup_fragment_usdt(pending_only=True)
        self.assertEqual(result["reason"], "idle")
        frag.assert_not_called()
        hist.assert_not_called()

    def test_funded_sets_healthy_skip(self):
        from apps.core.binance_topup import HEALTHY_KEY

        with (
            patch("apps.core.binance_topup._fragment_usdt", return_value=Decimal("80")),
            patch("apps.core.binance_client.withdraw_usdt_ton") as withdraw,
        ):
            result = maybe_topup_fragment_usdt()
        self.assertEqual(result["reason"], "funded")
        self.assertTrue(cache.get(HEALTHY_KEY))
        withdraw.assert_not_called()

    def test_partner_context_never_withdraws(self):
        from apps.core import partner_signer

        token = partner_signer._SIGNER.set(object())
        try:
            with patch("apps.core.binance_client.withdraw_usdt_ton") as withdraw:
                result = maybe_topup_fragment_usdt(force=True)
        finally:
            partner_signer._SIGNER.reset(token)
        self.assertEqual(result["reason"], "partner_wallet")
        withdraw.assert_not_called()

    def test_partner_address_is_never_the_binance_destination(self):
        from apps.core.models import Partner

        address = "0:" + "ab" * 32
        self.wallet.address = address
        self.wallet.save(update_fields=["address"])
        partner = Partner.objects.create(external_id="binance-guard")
        partner.wallets.create(address=address)
        with patch("apps.core.binance_client.withdraw_usdt_ton") as withdraw:
            result = maybe_topup_fragment_usdt(force=True)
        self.assertEqual(result["reason"], "partner_wallet")
        withdraw.assert_not_called()
