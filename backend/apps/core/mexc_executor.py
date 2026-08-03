"""Order fulfillment via MEXC Spot: market buy GRAMUSDT, then withdraw GRAM.

Money-safety mirrors the previous on-chain executor:
- the trade id / withdraw id are persisted immediately after submission via
  callbacks (own DB transaction), so a crash never re-buys or re-withdraws;
- before submitting we always re-check MEXC (client order id / withdrawOrderId)
  so even a crash *between* submit and persist cannot double-spend;
- the order is never completed until withdraw history reports SUCCESS.
"""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any, Callable

from .exceptions import ClientError
from . import mexc

logger = logging.getLogger(__name__)

ORDER_FILL_TIMEOUT_SECONDS = 90.0
WITHDRAW_TIMEOUT_SECONDS = 240.0


def trade_client_order_id(order_id_hex: str) -> str:
    return f"bitz{order_id_hex}"


def _preflight(*, plan: dict[str, Any], need_usdt: Decimal) -> None:
    withdraw_config = mexc.get_gram_withdraw_config()
    if not withdraw_config.enabled:
        raise ClientError("MEXC_WITHDRAW_FAILED", "GRAM withdrawals are disabled on MEXC", 503)
    withdraw_amount = Decimal(plan["withdraw_amount"])
    if withdraw_config.min_amount > 0 and withdraw_amount < withdraw_config.min_amount:
        raise ClientError(
            "MEXC_WITHDRAW_FAILED",
            f"Withdrawal below MEXC minimum of {withdraw_config.min_amount.normalize()} GRAM",
            503,
        )
    free_usdt = mexc.get_free_balance("USDT")
    if free_usdt < need_usdt:
        raise ClientError(
            "TREASURY_NOT_FUNDED",
            "Insufficient USDT balance on MEXC spot account",
            503,
        )


def execute_buy_and_withdraw(
    *,
    order: Any,
    plan: dict[str, Any],
    need_usdt: Decimal,
    existing_trade_id: str = "",
    existing_withdraw_id: str = "",
    on_trade_submitted: Callable[[str], None] | None = None,
    on_withdraw_submitted: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Run (or resume) the MEXC buy+withdraw for one order. Idempotent."""
    symbol = str(plan.get("symbol") or mexc.GRAM_SYMBOL)
    network = str(plan.get("network") or "")
    order_hex = order.id.hex
    client_id = trade_client_order_id(order_hex)

    trade_id = (existing_trade_id or "").strip()
    withdraw_id = (existing_withdraw_id or "").strip()
    trade: dict[str, Any] = {}

    if not withdraw_id:
        # ------------------------------------------------------------------
        # Step 1: market buy (skipped entirely if withdraw already exists).
        # ------------------------------------------------------------------
        if not trade_id:
            # Crash-after-submit guard: the order may already exist on MEXC.
            found = mexc.query_order(symbol=symbol, client_order_id=client_id)
            if found:
                trade_id = str(found.get("orderId") or "")
                logger.info("mexc_trade_adopted order=%s trade_id=%s", order.id, trade_id)
        if not trade_id:
            _preflight(plan=plan, need_usdt=need_usdt)
            placed = mexc.market_buy(
                symbol=symbol,
                quantity=Decimal(plan["buy_qty"]),
                client_order_id=client_id,
            )
            trade_id = str(placed.get("orderId") or "")
            logger.info(
                "mexc_trade_submitted order=%s trade_id=%s qty=%s",
                order.id,
                trade_id,
                plan["buy_qty"],
            )
        if on_trade_submitted and trade_id:
            on_trade_submitted(trade_id)

        trade = mexc.wait_order_filled(
            symbol=symbol, order_id=trade_id, timeout_seconds=ORDER_FILL_TIMEOUT_SECONDS
        )

        # ------------------------------------------------------------------
        # Step 2: withdraw GRAM to the user. withdrawOrderId = our order id, so
        # a re-run can always find a previously submitted withdrawal.
        # ------------------------------------------------------------------
        existing = mexc.find_withdraw(withdraw_order_id=order_hex)
        if existing:
            withdraw_id = str(existing.get("id") or "")
            logger.info("mexc_withdraw_adopted order=%s withdraw_id=%s", order.id, withdraw_id)
        else:
            withdraw_id = mexc.withdraw(
                coin=str(plan.get("coin") or mexc.GRAM_COIN),
                network=network,
                address=order.destination_address,
                amount=Decimal(plan["withdraw_amount"]),
                withdraw_order_id=order_hex,
            )
            logger.info(
                "mexc_withdraw_submitted order=%s withdraw_id=%s amount=%s",
                order.id,
                withdraw_id,
                plan["withdraw_amount"],
            )
    if on_withdraw_submitted and withdraw_id:
        on_withdraw_submitted(withdraw_id)

    done = mexc.wait_withdraw_done(
        withdraw_id=withdraw_id,
        withdraw_order_id=order_hex,
        timeout_seconds=WITHDRAW_TIMEOUT_SECONDS,
    )

    spent_usdt = str(trade.get("cummulativeQuoteQty") or trade.get("cumulativeQuoteQty") or "")
    return {
        "swap_tx_hash": trade_id,
        "payout_tx_hash": withdraw_id,
        "provider": "mexc",
        "trade_order_id": trade_id,
        "withdraw_id": withdraw_id,
        "onchain_tx_id": str(done.get("txId") or ""),
        "spent_usdt": spent_usdt,
        "executed_qty": str(trade.get("executedQty") or ""),
    }
