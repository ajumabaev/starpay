"""Signed Binance Wallet REST helpers for USDT withdrawals on TON.

Keys come from ``BINANCE_API_KEY`` / ``BINANCE_API_SECRET`` in .env.
Convert covers Spot USDT shortfalls from TON (ex-GRAM) and fiat UZS so the
TON wallet receives the admin-configured net amount after the withdraw fee.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import time
from decimal import Decimal, InvalidOperation, ROUND_DOWN, ROUND_UP
from typing import Any
from urllib.parse import urlencode

from .exceptions import ClientError
from .outbound_proxy import direct_httpx_client

logger = logging.getLogger(__name__)

BINANCE_API_BASE = "https://api.binance.com"
USDT_TON_NETWORK = "TON"
USDT_COIN = "USDT"
TON_COIN = "TON"
GRAM_COIN = "GRAM"
UZS_COIN = "UZS"
BINANCE_BALANCE_CACHE_KEY = "binance:free_balances_v1"
BINANCE_BALANCE_CACHE_TTL = 120
CONVERT_SOURCES = (TON_COIN, GRAM_COIN, UZS_COIN)
SWEEP_ASSETS = (USDT_COIN, TON_COIN, GRAM_COIN, UZS_COIN)
USDT_QUANTIZE = Decimal("0.000001")
MARKET_SYMBOLS = {
    TON_COIN: "TONUSDT",
    GRAM_COIN: "GRAMUSDT",
    UZS_COIN: "USDTUZS",
}


def _as_decimal(value: Any) -> Decimal:
    try:
        return Decimal(str(value or "0"))
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("0")


def quantize_usdt(amount: Decimal) -> Decimal:
    value = Decimal(amount or 0)
    if value <= 0:
        return Decimal("0")
    return value.quantize(USDT_QUANTIZE, rounding=ROUND_DOWN)


def credentials_configured() -> bool:
    from django.conf import settings

    key = (getattr(settings, "BINANCE_API_KEY", "") or "").strip()
    secret = (getattr(settings, "BINANCE_API_SECRET", "") or "").strip()
    return bool(key and secret)


def api_credentials() -> tuple[str, str]:
    from django.conf import settings

    key = (getattr(settings, "BINANCE_API_KEY", "") or "").strip()
    secret = (getattr(settings, "BINANCE_API_SECRET", "") or "").strip()
    if not key or not secret:
        raise ClientError(
            "BINANCE_NOT_CONFIGURED",
            "Binance API key/secret missing — set BINANCE_API_KEY and BINANCE_API_SECRET in .env",
            503,
        )
    return key, secret


def _sign(secret: str, query: str) -> str:
    return hmac.new(secret.encode("utf-8"), query.encode("utf-8"), hashlib.sha256).hexdigest()


def _raise_binance_error(path: str, response: Any, body: Any) -> None:
    code = body.get("code") if isinstance(body, dict) else None
    msg = ""
    if isinstance(body, dict):
        msg = str(body.get("msg") or body.get("message") or "")[:200]
    if not msg:
        msg = f"Binance HTTP {getattr(response, 'status_code', '?')}"
    logger.warning(
        "binance_api_error path=%s status=%s code=%s msg=%s",
        path,
        getattr(response, "status_code", None),
        code,
        msg,
    )
    raise ClientError("BINANCE_API", msg or "Binance API error", 502)


def signed_request(
    *,
    method: str,
    path: str,
    params: dict[str, Any] | None = None,
    timeout: float = 20.0,
) -> Any:
    key, secret = api_credentials()
    payload = {k: v for k, v in (params or {}).items() if v is not None and v != ""}
    payload["timestamp"] = int(time.time() * 1000)
    payload["recvWindow"] = 60000
    query = urlencode(payload, doseq=True)
    signature = _sign(secret, query)
    url = f"{BINANCE_API_BASE}{path}?{query}&signature={signature}"
    headers = {"X-MBX-APIKEY": key, "Accept": "application/json"}

    try:
        with direct_httpx_client(timeout=timeout, headers=headers) as http:
            response = http.request(method.upper(), url)
    except ClientError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("binance_http_failed path=%s err=%s", path, str(exc)[:160])
        raise ClientError("BINANCE_HTTP", "Binance request failed", 502) from exc

    try:
        body = response.json()
    except Exception:  # noqa: BLE001
        body = {"msg": (response.text or "")[:240]}

    if response.status_code >= 400 or (isinstance(body, dict) and body.get("code") not in (None, 0, "0")):
        _raise_binance_error(path, response, body)
    return body


def public_request(*, method: str, path: str, params: dict[str, Any] | None = None, timeout: float = 15.0) -> Any:
    try:
        with direct_httpx_client(timeout=timeout) as http:
            response = http.request(method.upper(), f"{BINANCE_API_BASE}{path}", params=params or {})
    except Exception as exc:  # noqa: BLE001
        logger.warning("binance_public_http_failed path=%s err=%s", path, str(exc)[:160])
        raise ClientError("BINANCE_HTTP", "Binance request failed", 502) from exc
    try:
        body = response.json()
    except Exception:  # noqa: BLE001
        body = {"msg": (response.text or "")[:240]}
    if response.status_code >= 400 or (isinstance(body, dict) and body.get("code") not in (None, 0, "0")):
        _raise_binance_error(path, response, body)
    return body


def travel_rule_required() -> bool:
    """True when this Binance entity cannot use the plain withdraw endpoint."""
    try:
        data = signed_request(method="GET", path="/sapi/v1/localentity/questionnaire-requirements")
    except ClientError:
        logger.info("binance_travel_rule_probe_skipped")
        return False
    if data in (None, "", "NIL", "nil"):
        return False
    if isinstance(data, dict):
        req = data.get("questionnaire") or data.get("requirement") or data.get("data")
        if req in (None, "", "NIL", "nil", False):
            return False
        return True
    if isinstance(data, str) and data.strip().upper() in {"", "NIL", "NONE", "NULL"}:
        return False
    return bool(data)


def peek_free_balances() -> dict[str, Decimal] | None:
    """Cached Binance free balances — never hits the API (admin page load)."""
    from django.core.cache import cache

    try:
        cached = cache.get(BINANCE_BALANCE_CACHE_KEY)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(cached, dict):
        return None
    try:
        return {str(coin).upper(): _as_decimal(value) for coin, value in cached.items()}
    except Exception:  # noqa: BLE001
        return None


def _remember_free_balances(balances: dict[str, Decimal]) -> None:
    from django.core.cache import cache

    try:
        cache.set(
            BINANCE_BALANCE_CACHE_KEY,
            {str(coin): str(amount) for coin, amount in balances.items()},
            timeout=BINANCE_BALANCE_CACHE_TTL,
        )
    except Exception:  # noqa: BLE001
        logger.exception("binance_balance_cache_set_failed")


def list_free_balances() -> dict[str, Decimal]:
    coins = signed_request(method="GET", path="/sapi/v1/capital/config/getall")
    if not isinstance(coins, list):
        raise ClientError("BINANCE_API", "Binance coin list was invalid", 502)
    out: dict[str, Decimal] = {}
    for row in coins:
        if not isinstance(row, dict):
            continue
        coin = str(row.get("coin") or "").upper()
        if coin:
            out[coin] = _as_decimal(row.get("free"))
    _remember_free_balances(out)
    return out


def get_usdt_ton_network() -> dict[str, Any]:
    coins = signed_request(method="GET", path="/sapi/v1/capital/config/getall")
    if not isinstance(coins, list):
        raise ClientError("BINANCE_API", "Binance coin list was invalid", 502)
    by_coin = {str(row.get("coin") or "").upper(): row for row in coins if isinstance(row, dict)}
    usdt = by_coin.get(USDT_COIN)
    if not isinstance(usdt, dict):
        raise ClientError("BINANCE_API", "USDT is not available on this Binance account", 502)
    networks = usdt.get("networkList") or []
    ton = next(
        (row for row in networks if str(row.get("network") or "").upper() == USDT_TON_NETWORK),
        None,
    )
    if not isinstance(ton, dict):
        raise ClientError("BINANCE_API", "USDT on TON network is not available on Binance", 502)
    free = {coin: _as_decimal(row.get("free")) for coin, row in by_coin.items()}
    _remember_free_balances(free)
    return {
        "free": _as_decimal(usdt.get("free")),
        "balances": free,
        "withdraw_enable": bool(ton.get("withdrawEnable")),
        "withdraw_min": _as_decimal(ton.get("withdrawMin")),
        "withdraw_fee": _as_decimal(ton.get("withdrawFee")),
        "withdraw_integer_multiple": _as_decimal(ton.get("withdrawIntegerMultiple") or USDT_QUANTIZE),
        "network": str(ton.get("network") or USDT_TON_NETWORK),
    }


def align_withdraw_amount(
    amount: Decimal,
    *,
    integer_multiple: Decimal,
    rounding=ROUND_DOWN,
) -> Decimal:
    value = Decimal(amount or 0)
    if value <= 0:
        return Decimal("0")
    step = integer_multiple if integer_multiple and integer_multiple > 0 else USDT_QUANTIZE
    steps = (value / step).to_integral_value(rounding=rounding)
    aligned = (steps * step).quantize(USDT_QUANTIZE, rounding=rounding)
    return aligned if aligned > 0 else Decimal("0")


def gross_withdraw_for_net(
    *,
    net: Decimal,
    fee: Decimal,
    integer_multiple: Decimal,
    withdraw_min: Decimal,
) -> Decimal:
    """Binance `amount` so the TON wallet receives at least ``net`` after the network fee."""
    want = quantize_usdt(net)
    if want <= 0:
        raise ClientError("BINANCE_AMOUNT", "Top-up amount must be positive", 400)
    need = want + _as_decimal(fee)
    gross = align_withdraw_amount(need, integer_multiple=integer_multiple, rounding=ROUND_UP)
    minimum = align_withdraw_amount(withdraw_min, integer_multiple=integer_multiple, rounding=ROUND_UP)
    if gross < minimum:
        gross = minimum
    if gross <= 0:
        raise ClientError("BINANCE_AMOUNT", "Withdraw amount must be positive", 400)
    return gross


def sweep_funding_to_spot(assets: tuple[str, ...] = SWEEP_ASSETS) -> list[str]:
    """Move Funding wallet balances into Spot (Binance requires POST for this endpoint)."""
    notes: list[str] = []
    try:
        # Binance docs: POST /sapi/v1/asset/get-funding-asset (USER_DATA) — GET returns -1000.
        rows = signed_request(method="POST", path="/sapi/v1/asset/get-funding-asset")
    except ClientError as exc:
        logger.warning(
            "binance_funding_list_failed reason=%s — Funding→Spot sweep skipped",
            exc.client_message[:160],
        )
        return notes
    if not isinstance(rows, list):
        logger.warning("binance_funding_list_unexpected type=%s", type(rows).__name__)
        return notes
    wanted = {item.upper() for item in assets}
    for row in rows:
        if not isinstance(row, dict):
            continue
        asset = str(row.get("asset") or "").upper()
        if asset not in wanted:
            continue
        free = _as_decimal(row.get("free"))
        if free <= 0:
            continue
        try:
            signed_request(
                method="POST",
                path="/sapi/v1/asset/transfer",
                params={"type": "FUNDING_MAIN", "asset": asset, "amount": format(free, "f")},
            )
            notes.append(f"{asset} {free} funding→spot")
        except ClientError as exc:
            logger.warning("binance_funding_sweep_failed asset=%s err=%s", asset, exc.client_message[:160])
    return notes


def _accept_convert_quote(quote_id: str) -> dict[str, Any]:
    body = signed_request(
        method="POST",
        path="/sapi/v1/convert/acceptQuote",
        params={"quoteId": quote_id},
    )
    if not isinstance(body, dict):
        raise ClientError("BINANCE_CONVERT", "Binance convert accept returned an invalid payload", 502)
    order_id = str(body.get("orderId") or "").strip()
    status = str(body.get("orderStatus") or body.get("status") or "").upper()
    if status in {"SUCCESS", "ACCEPT_SUCCESS"}:
        return body
    if order_id:
        return _wait_convert_success(order_id)
    if status in {"FAIL", "FAILED", "CANCELED"}:
        raise ClientError("BINANCE_CONVERT", f"Convert {status}", 502)
    return body


def _wait_convert_success(order_id: str, *, timeout: float = 20.0) -> dict[str, Any]:
    deadline = time.time() + timeout
    last: dict[str, Any] = {}
    while time.time() < deadline:
        row = signed_request(
            method="GET",
            path="/sapi/v1/convert/orderStatus",
            params={"orderId": order_id},
        )
        if isinstance(row, dict):
            last = row
            status = str(row.get("orderStatus") or row.get("status") or "").upper()
            if status in {"SUCCESS", "ACCEPT_SUCCESS"}:
                return row
            if status in {"FAIL", "FAILED", "CANCELED"}:
                raise ClientError("BINANCE_CONVERT", f"Convert {status}", 502)
        time.sleep(0.4)
    raise ClientError("BINANCE_CONVERT", "Convert did not complete in time", 502)


def convert_to_usdt(*, from_asset: str, to_amount: Decimal, from_available: Decimal) -> dict[str, Any]:
    """Credit at least ``to_amount`` USDT by converting ``from_asset`` (Convert API)."""
    asset = (from_asset or "").strip().upper()
    want = (to_amount or Decimal("0")).quantize(USDT_QUANTIZE, rounding=ROUND_UP)
    available = _as_decimal(from_available)
    if not asset or want <= 0 or available <= 0:
        raise ClientError("BINANCE_CONVERT", f"Nothing to convert from {asset or '?'}", 400)

    quote = None
    used_from_amount = False
    try:
        quote = signed_request(
            method="POST",
            path="/sapi/v1/convert/getQuote",
            params={
                "fromAsset": asset,
                "toAsset": USDT_COIN,
                "toAmount": format(want, "f"),
                "walletType": "SPOT",
                "validTime": "10s",
            },
        )
    except ClientError as exc:
        logger.info("binance_convert_toAmount_failed asset=%s err=%s", asset, exc.client_message[:160])

    if not isinstance(quote, dict) or not str(quote.get("quoteId") or "").strip():
        used_from_amount = True
        quote = signed_request(
            method="POST",
            path="/sapi/v1/convert/getQuote",
            params={
                "fromAsset": asset,
                "toAsset": USDT_COIN,
                "fromAmount": format(available, "f"),
                "walletType": "SPOT",
                "validTime": "10s",
            },
        )
    if not isinstance(quote, dict):
        raise ClientError("BINANCE_CONVERT", f"No convert quote for {asset}→USDT", 502)
    quote_id = str(quote.get("quoteId") or "").strip()
    if not quote_id:
        raise ClientError("BINANCE_CONVERT", f"Insufficient {asset} to convert to USDT", 400)
    accepted = _accept_convert_quote(quote_id)
    got = _as_decimal(quote.get("toAmount") or accepted.get("toAmount"))
    spent = _as_decimal(quote.get("fromAmount") or accepted.get("fromAmount"))
    logger.info(
        "binance_convert_ok %s→USDT spent=%s got=%s from_amount_mode=%s",
        asset,
        spent,
        got,
        used_from_amount,
    )
    return {
        "ok": True,
        "asset": asset,
        "spent": spent,
        "got": got,
        "quote_id": quote_id,
        "from_amount_mode": used_from_amount,
    }


def _symbol_lot(symbol: str) -> tuple[Decimal, Decimal]:
    info = public_request(method="GET", path="/api/v3/exchangeInfo", params={"symbol": symbol})
    symbols = info.get("symbols") if isinstance(info, dict) else None
    row = symbols[0] if isinstance(symbols, list) and symbols else None
    if not isinstance(row, dict):
        raise ClientError("BINANCE_CONVERT", f"Market {symbol} is not available", 502)
    step = Decimal("0.000001")
    min_qty = Decimal("0")
    for filt in row.get("filters") or []:
        if not isinstance(filt, dict):
            continue
        if filt.get("filterType") == "LOT_SIZE":
            step = _as_decimal(filt.get("stepSize")) or step
            min_qty = _as_decimal(filt.get("minQty"))
    return step, min_qty


def market_convert_to_usdt(*, from_asset: str, from_available: Decimal) -> dict[str, Any]:
    """Spot MARKET fallback when Convert is unavailable for this pair."""
    asset = (from_asset or "").strip().upper()
    available = _as_decimal(from_available)
    symbol = MARKET_SYMBOLS.get(asset)
    if not symbol or available <= 0:
        raise ClientError("BINANCE_CONVERT", f"No spot market for {asset}→USDT", 400)

    if asset == UZS_COIN:
        body = signed_request(
            method="POST",
            path="/api/v3/order",
            params={
                "symbol": symbol,
                "side": "BUY",
                "type": "MARKET",
                "quoteOrderQty": format(available, "f"),
                "newOrderRespType": "RESULT",
            },
        )
    else:
        step, min_qty = _symbol_lot(symbol)
        qty = (available / step).to_integral_value(rounding=ROUND_DOWN) * step
        if qty < min_qty or qty <= 0:
            raise ClientError("BINANCE_CONVERT", f"{asset} free {available} is below the {symbol} lot size", 400)
        body = signed_request(
            method="POST",
            path="/api/v3/order",
            params={
                "symbol": symbol,
                "side": "SELL",
                "type": "MARKET",
                "quantity": format(qty, "f"),
                "newOrderRespType": "RESULT",
            },
        )
    if not isinstance(body, dict):
        raise ClientError("BINANCE_CONVERT", f"Spot {symbol} order returned an invalid payload", 502)
    got = _as_decimal(body.get("cummulativeQuoteQty") if asset != UZS_COIN else body.get("executedQty"))
    logger.info("binance_market_convert_ok %s symbol=%s got≈%s", asset, symbol, got)
    return {"ok": True, "asset": asset, "got": got, "market": symbol, "raw_status": body.get("status")}


def ensure_spot_usdt(need: Decimal) -> dict[str, Any]:
    """Move Funding→Spot, then convert TON/GRAM/UZS until Spot USDT covers ``need``."""
    target = (need or Decimal("0")).quantize(USDT_QUANTIZE, rounding=ROUND_UP)
    steps: list[dict[str, Any]] = []
    sweep = sweep_funding_to_spot()
    if sweep:
        steps.append({"ok": True, "funding_sweep": sweep})

    balances = list_free_balances()
    usdt = balances.get(USDT_COIN, Decimal("0"))
    if usdt >= target:
        return {"ok": True, "usdt": usdt, "need": target, "balances": balances, "steps": steps}

    for asset in CONVERT_SOURCES:
        usdt = balances.get(USDT_COIN, Decimal("0"))
        if usdt >= target:
            break
        free = balances.get(asset, Decimal("0"))
        if free <= 0:
            continue
        short = (target - usdt).quantize(USDT_QUANTIZE, rounding=ROUND_UP)
        converted = False
        try:
            result = convert_to_usdt(from_asset=asset, to_amount=short, from_available=free)
            steps.append(result)
            converted = True
        except ClientError as exc:
            logger.info("binance_convert_skipped asset=%s err=%s", asset, exc.client_message[:160])
            steps.append({"ok": False, "asset": asset, "via": "convert", "error": exc.client_message})
        if not converted:
            try:
                result = market_convert_to_usdt(from_asset=asset, from_available=free)
                steps.append(result)
            except ClientError as exc:
                logger.info("binance_market_skipped asset=%s err=%s", asset, exc.client_message[:160])
                steps.append({"ok": False, "asset": asset, "via": "market", "error": exc.client_message})
        balances = list_free_balances()

    usdt = balances.get(USDT_COIN, Decimal("0"))
    return {
        "ok": usdt >= target,
        "usdt": usdt,
        "need": target,
        "balances": balances,
        "steps": steps,
    }


def withdraw_usdt_ton(
    *,
    address: str,
    amount: Decimal,
    withdraw_order_id: str,
) -> dict[str, Any]:
    qty = quantize_usdt(amount)
    if qty <= 0:
        raise ClientError("BINANCE_AMOUNT", "Withdraw amount must be positive", 400)
    addr = (address or "").strip()
    if not addr:
        raise ClientError("BINANCE_ADDRESS", "Fragment wallet address is missing", 400)
    from .binance_topup import _is_partner_address

    if _is_partner_address(addr):
        raise ClientError(
            "BINANCE_PARTNER_WALLET",
            "Binance top-up is only for the main StarPay wallet",
            400,
        )
    body = signed_request(
        method="POST",
        path="/sapi/v1/capital/withdraw/apply",
        params={
            "coin": USDT_COIN,
            "network": USDT_TON_NETWORK,
            "address": addr,
            "amount": format(qty, "f"),
            "walletType": 0,
            "withdrawOrderId": (withdraw_order_id or "")[:32],
        },
    )
    if not isinstance(body, dict):
        raise ClientError("BINANCE_API", "Binance withdraw returned an invalid payload", 502)
    withdraw_id = str(body.get("id") or body.get("withdrawId") or "").strip()
    return {"id": withdraw_id, "raw": body}


def get_withdraw_by_order_id(*, withdraw_order_id: str) -> dict[str, Any] | None:
    order_id = (withdraw_order_id or "").strip()
    if not order_id:
        return None
    rows = signed_request(
        method="GET",
        path="/sapi/v1/capital/withdraw/history",
        params={"coin": USDT_COIN, "withdrawOrderId": order_id, "limit": 20},
    )
    if not isinstance(rows, list):
        return None
    for row in rows:
        if not isinstance(row, dict):
            continue
        if str(row.get("withdrawOrderId") or "").strip() == order_id:
            return row
        if str(row.get("id") or "").strip() == order_id:
            return row
    return rows[0] if rows and isinstance(rows[0], dict) else None


def withdraw_status_name(status: Any) -> str:
    try:
        code = int(status)
    except (TypeError, ValueError):
        return str(status or "")
    return {
        0: "email_sent",
        1: "cancelled",
        2: "awaiting_approval",
        3: "rejected",
        4: "processing",
        5: "failure",
        6: "completed",
    }.get(code, str(code))


def withdraw_is_pending(status: Any) -> bool:
    try:
        code = int(status)
    except (TypeError, ValueError):
        return True
    return code in {0, 2, 4}


def withdraw_is_success(status: Any) -> bool:
    try:
        return int(status) == 6
    except (TypeError, ValueError):
        return False


def withdraw_is_failed(status: Any) -> bool:
    try:
        return int(status) in {1, 3, 5}
    except (TypeError, ValueError):
        return False
