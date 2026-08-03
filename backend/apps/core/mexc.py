"""MEXC Spot REST client for JIT fulfill.

Model: platform USDT lives on MEXC spot. On a paid order we market-buy
GRAMUSDT and withdraw GRAM to the user's address. All fees/limits are read
live from the API (never hardcoded): taker fee is env-configured, withdraw
fee/min come from ``capital/config/getall`` (cached briefly).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import time
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from urllib.parse import urlencode

import httpx
from django.conf import settings
from django.core.cache import cache

from .exceptions import ClientError

logger = logging.getLogger(__name__)

GRAM_SYMBOL = "GRAMUSDT"
GRAM_COIN = "GRAM"
DEFAULT_TIMEOUT = 15.0
RECV_WINDOW_MS = 10_000

_WITHDRAW_CONFIG_CACHE_KEY = "core:mexc:gram_withdraw_config:v1"
_WITHDRAW_CONFIG_TTL = 60
_SYMBOL_INFO_CACHE_PREFIX = "core:mexc:symbol_info:v1:"
_SYMBOL_INFO_TTL = 600

# MEXC api error codes meaning "not enough balance" (spot trade / withdraw).
_INSUFFICIENT_BALANCE_CODES = {"30004", "30005", "10101"}

# Key/permission problems: invalid key, bad signature, IP not whitelisted,
# endpoint permission not granted on the key. Fix is always on the MEXC side.
_API_KEY_PROBLEM_CODES = {"700002", "700006", "700007", "10072", "10073"}

# capital/withdraw/history status values.
_WITHDRAW_SUCCESS_STATUSES = {7, "7", "SUCCESS"}
_WITHDRAW_FAILED_STATUSES = {8, 9, 10, "8", "9", "10", "FAILED", "CANCEL", "MANUAL"}


def is_configured() -> bool:
    return bool(
        (getattr(settings, "MEXC_API_KEY", "") or "").strip()
        and (getattr(settings, "MEXC_API_SECRET", "") or "").strip()
    )


def taker_fee_rate() -> Decimal:
    """Spot taker fee (JIT always crosses the book). Env-configured, e.g. 0.0005."""
    raw = (getattr(settings, "MEXC_TAKER_FEE", "") or "0.0005").strip()
    try:
        value = Decimal(raw)
    except Exception:  # noqa: BLE001
        value = Decimal("0.0005")
    if value < 0 or value > Decimal("0.01"):
        value = Decimal("0.0005")
    return value


def _base_url() -> str:
    return (getattr(settings, "MEXC_BASE_URL", "") or "https://api.mexc.com").rstrip("/")


def _raise_api_error(payload: Any, status_code: int, *, fallback_code: str) -> None:
    code = ""
    msg = ""
    if isinstance(payload, dict):
        code = str(payload.get("code") or "")
        msg = str(payload.get("msg") or payload.get("message") or "")
    logger.warning("mexc_api_error status=%s code=%s msg=%s", status_code, code, msg[:200])
    if code in _INSUFFICIENT_BALANCE_CODES or "insufficient" in msg.lower():
        raise ClientError("TREASURY_NOT_FUNDED", "Insufficient balance on MEXC", 503)
    if code in _API_KEY_PROBLEM_CODES:
        raise ClientError(
            "MEXC_NOT_CONFIGURED",
            "MEXC API key rejected (permissions / IP whitelist / signature)",
            503,
        )
    raise ClientError(fallback_code, "Exchange temporarily unavailable", 503)


def _request(
    method: str,
    path: str,
    params: dict[str, Any] | None = None,
    *,
    signed: bool = False,
    error_code: str = "MEXC_UNAVAILABLE",
) -> Any:
    query: dict[str, str] = {k: str(v) for k, v in (params or {}).items() if v is not None}
    headers = {"Content-Type": "application/json"}
    if signed:
        if not is_configured():
            raise ClientError("MEXC_NOT_CONFIGURED", "MEXC API keys are not configured", 503)
        query["timestamp"] = str(int(time.time() * 1000))
        query["recvWindow"] = str(RECV_WINDOW_MS)
        payload = urlencode(query)
        signature = hmac.new(
            settings.MEXC_API_SECRET.encode(), payload.encode(), hashlib.sha256
        ).hexdigest()
        query["signature"] = signature
        headers["X-MEXC-APIKEY"] = settings.MEXC_API_KEY

    url = f"{_base_url()}{path}?{urlencode(query)}"
    try:
        with httpx.Client(timeout=DEFAULT_TIMEOUT) as client:
            response = client.request(method, url, headers=headers)
    except httpx.HTTPError as exc:
        logger.warning("mexc_http_error path=%s err=%s", path, exc)
        raise ClientError("MEXC_UNAVAILABLE", "Exchange temporarily unavailable", 503) from exc

    try:
        data = response.json()
    except ValueError:
        data = None
    if response.status_code >= 400:
        _raise_api_error(data, response.status_code, fallback_code=error_code)
    return data


# ---------------------------------------------------------------------------
# Market data / account
# ---------------------------------------------------------------------------


def get_book_ticker(symbol: str = GRAM_SYMBOL) -> tuple[Decimal, Decimal]:
    """Return (bid, ask) for symbol."""
    data = _request("GET", "/api/v3/ticker/bookTicker", {"symbol": symbol})
    if isinstance(data, list):
        data = data[0] if data else {}
    try:
        bid = Decimal(str(data.get("bidPrice") or "0"))
        ask = Decimal(str(data.get("askPrice") or "0"))
    except Exception as exc:  # noqa: BLE001
        raise ClientError("QUOTE_UNAVAILABLE", "Exchange quote temporarily unavailable", 503) from exc
    if bid <= 0 or ask <= 0:
        raise ClientError("QUOTE_UNAVAILABLE", "Exchange quote temporarily unavailable", 503)
    return bid, ask


def get_symbol_info(symbol: str = GRAM_SYMBOL) -> dict[str, Any]:
    """exchangeInfo entry (cached): base qty step + tradability."""
    cache_key = f"{_SYMBOL_INFO_CACHE_PREFIX}{symbol}"
    cached = cache.get(cache_key)
    if isinstance(cached, dict):
        return cached

    data = _request("GET", "/api/v3/exchangeInfo", {"symbol": symbol})
    entry: dict[str, Any] = {}
    for row in (data or {}).get("symbols") or []:
        if str(row.get("symbol") or "").upper() == symbol.upper():
            entry = row
            break
    if not entry:
        raise ClientError("QUOTE_UNAVAILABLE", f"Symbol {symbol} is not available on MEXC", 503)

    step = Decimal("0.000000001")
    raw_step = str(entry.get("baseSizePrecision") or "").strip()
    if raw_step:
        try:
            parsed = Decimal(raw_step)
            if parsed > 0:
                step = parsed
        except Exception:  # noqa: BLE001
            pass
    else:
        try:
            digits = int(entry.get("baseAssetPrecision"))
            step = Decimal(1) / (Decimal(10) ** digits)
        except (TypeError, ValueError):
            pass

    info = {
        "symbol": symbol.upper(),
        "base_step": str(step),
        "status": str(entry.get("status") or ""),
        "spot_trading_allowed": bool(entry.get("isSpotTradingAllowed", True)),
    }
    cache.set(cache_key, info, timeout=_SYMBOL_INFO_TTL)
    return info


def get_balances() -> dict[str, Decimal]:
    """Free spot balances by asset symbol (source of truth for crypto treasury)."""
    data = _request("GET", "/api/v3/account", signed=True)
    balances: dict[str, Decimal] = {}
    for row in (data or {}).get("balances") or []:
        asset = str(row.get("asset") or "").upper()
        try:
            free = Decimal(str(row.get("free") or "0"))
        except Exception:  # noqa: BLE001
            continue
        if asset:
            balances[asset] = free
    return balances


def get_free_balance(asset: str = "USDT") -> Decimal:
    return get_balances().get(asset.upper(), Decimal("0"))


# ---------------------------------------------------------------------------
# Withdraw config
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class WithdrawConfig:
    coin: str
    network: str
    enabled: bool
    fee: Decimal
    min_amount: Decimal
    max_amount: Decimal


def get_gram_withdraw_config(*, force: bool = False) -> WithdrawConfig:
    """Live GRAM withdraw fee/min/enable from capital/config/getall (cached ~60s)."""
    if not force:
        cached = cache.get(_WITHDRAW_CONFIG_CACHE_KEY)
        if isinstance(cached, dict):
            return WithdrawConfig(
                coin=cached["coin"],
                network=cached["network"],
                enabled=bool(cached["enabled"]),
                fee=Decimal(cached["fee"]),
                min_amount=Decimal(cached["min_amount"]),
                max_amount=Decimal(cached["max_amount"]),
            )

    data = _request("GET", "/api/v3/capital/config/getall", signed=True)
    coin_row: dict[str, Any] = {}
    for row in data or []:
        if str(row.get("coin") or "").upper() == GRAM_COIN:
            coin_row = row
            break
    networks = coin_row.get("networkList") or coin_row.get("netWorkList") or []
    if not networks:
        raise ClientError("MEXC_UNAVAILABLE", "GRAM withdraw network is not available on MEXC", 503)

    def _net_name(net: dict[str, Any]) -> str:
        return str(net.get("netWork") or net.get("network") or "")

    chosen: dict[str, Any] | None = None
    for net in networks:
        # GRAM lives on the TON blockchain — MEXC may label the network either way.
        name = _net_name(net).upper()
        if "TON" in name or "GRAM" in name:
            chosen = net
            if net.get("withdrawEnable"):
                break
    if chosen is None:
        chosen = networks[0]

    config = WithdrawConfig(
        coin=GRAM_COIN,
        network=_net_name(chosen),
        enabled=bool(chosen.get("withdrawEnable")),
        fee=Decimal(str(chosen.get("withdrawFee") or "0")),
        min_amount=Decimal(str(chosen.get("withdrawMin") or "0")),
        max_amount=Decimal(str(chosen.get("withdrawMax") or "0")),
    )
    cache.set(
        _WITHDRAW_CONFIG_CACHE_KEY,
        {
            "coin": config.coin,
            "network": config.network,
            "enabled": config.enabled,
            "fee": str(config.fee),
            "min_amount": str(config.min_amount),
            "max_amount": str(config.max_amount),
        },
        timeout=_WITHDRAW_CONFIG_TTL,
    )
    return config


# ---------------------------------------------------------------------------
# Spot orders
# ---------------------------------------------------------------------------


def market_buy(
    *,
    symbol: str = GRAM_SYMBOL,
    quantity: Decimal,
    client_order_id: str,
) -> dict[str, Any]:
    """Place a MARKET BUY for a base-asset quantity. Returns the order payload."""
    data = _request(
        "POST",
        "/api/v3/order",
        {
            "symbol": symbol,
            "side": "BUY",
            "type": "MARKET",
            "quantity": f"{quantity.normalize():f}",
            "newClientOrderId": client_order_id,
        },
        signed=True,
        error_code="MEXC_TRADE_FAILED",
    )
    if not isinstance(data, dict) or not data.get("orderId"):
        raise ClientError("MEXC_TRADE_FAILED", "Exchange rejected the market order", 503)
    return data


def query_order(
    *,
    symbol: str = GRAM_SYMBOL,
    order_id: str | None = None,
    client_order_id: str | None = None,
) -> dict[str, Any] | None:
    params: dict[str, Any] = {"symbol": symbol}
    if order_id:
        params["orderId"] = order_id
    elif client_order_id:
        params["origClientOrderId"] = client_order_id
    else:
        return None
    try:
        data = _request("GET", "/api/v3/order", params, signed=True, error_code="MEXC_TRADE_FAILED")
    except ClientError:
        return None
    return data if isinstance(data, dict) and data.get("orderId") else None


def wait_order_filled(
    *,
    symbol: str = GRAM_SYMBOL,
    order_id: str,
    timeout_seconds: float = 90.0,
    poll_interval: float = 1.0,
) -> dict[str, Any]:
    """Poll until the spot order is FILLED. Market orders normally fill instantly."""
    deadline = time.monotonic() + timeout_seconds
    last: dict[str, Any] | None = None
    while time.monotonic() < deadline:
        last = query_order(symbol=symbol, order_id=order_id)
        status = str((last or {}).get("status") or "").upper()
        if status == "FILLED":
            return last or {}
        if status in {"CANCELED", "PARTIALLY_CANCELED", "EXPIRED", "REJECTED"}:
            raise ClientError("MEXC_TRADE_FAILED", f"Market order {status.lower()} on MEXC", 503)
        time.sleep(poll_interval)
    logger.warning("mexc_order_fill_timeout symbol=%s order_id=%s last=%s", symbol, order_id, last)
    raise ClientError("CONFIRM_TIMEOUT", "Exchange order confirmation timed out", 504)


# ---------------------------------------------------------------------------
# Withdrawals
# ---------------------------------------------------------------------------


def withdraw(
    *,
    coin: str,
    network: str,
    address: str,
    amount: Decimal,
    withdraw_order_id: str,
) -> str:
    """Submit a withdrawal; returns the MEXC withdraw id."""
    data = _request(
        "POST",
        "/api/v3/capital/withdraw",
        {
            "coin": coin,
            "netWork": network,
            "address": address,
            "amount": f"{amount.normalize():f}",
            "withdrawOrderId": withdraw_order_id,
        },
        signed=True,
        error_code="MEXC_WITHDRAW_FAILED",
    )
    withdraw_id = str((data or {}).get("id") or "")
    if not withdraw_id:
        raise ClientError("MEXC_WITHDRAW_FAILED", "Exchange rejected the withdrawal", 503)
    return withdraw_id


def find_withdraw(
    *, withdraw_order_id: str = "", withdraw_id: str = "", coin: str = GRAM_COIN
) -> dict[str, Any] | None:
    """Look up a withdrawal in history by our idempotent order id or MEXC id."""
    data = _request(
        "GET",
        "/api/v3/capital/withdraw/history",
        {"coin": coin, "limit": 200},
        signed=True,
        error_code="MEXC_WITHDRAW_FAILED",
    )
    for row in data or []:
        if withdraw_id and str(row.get("id") or "") == withdraw_id:
            return row
        if withdraw_order_id and str(row.get("withdrawOrderId") or "") == withdraw_order_id:
            return row
    return None


def wait_withdraw_done(
    *,
    withdraw_id: str,
    withdraw_order_id: str = "",
    timeout_seconds: float = 240.0,
    poll_interval: float = 5.0,
) -> dict[str, Any]:
    """Poll withdraw history until SUCCESS; never complete an order on anything less."""
    deadline = time.monotonic() + timeout_seconds
    last: dict[str, Any] | None = None
    while time.monotonic() < deadline:
        last = find_withdraw(withdraw_id=withdraw_id, withdraw_order_id=withdraw_order_id)
        status = (last or {}).get("status")
        if status in _WITHDRAW_SUCCESS_STATUSES:
            return last or {}
        if status in _WITHDRAW_FAILED_STATUSES:
            raise ClientError("MEXC_WITHDRAW_FAILED", "Exchange withdrawal failed or was cancelled", 503)
        time.sleep(poll_interval)
    logger.warning("mexc_withdraw_timeout id=%s last=%s", withdraw_id, last)
    raise ClientError("CONFIRM_TIMEOUT", "Withdrawal confirmation timed out", 504)


def quantize_up(amount: Decimal, step: Decimal) -> Decimal:
    """Round amount UP to the exchange lot step (buy at least what we need)."""
    if step <= 0:
        return amount
    quotient = (amount / step).to_integral_value(rounding="ROUND_CEILING")
    return (quotient * step).normalize()


def quantize_down(amount: Decimal, step: Decimal) -> Decimal:
    if step <= 0:
        return amount
    quotient = (amount / step).to_integral_value(rounding="ROUND_FLOOR")
    return (quotient * step).normalize()
