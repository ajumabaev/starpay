"""Read-only TON chain lookups for the Fragment wallet.

TonAPI is the primary source, toncenter v3 the independent fallback. Every helper
raises ``ChainUnavailable`` instead of guessing, so callers can tell "zero" from
"could not read" — the difference between a real empty treasury and a 429.
"""

from __future__ import annotations

import base64
import logging
from decimal import Decimal, InvalidOperation
from typing import Any

from django.conf import settings

logger = logging.getLogger(__name__)

# Official Tether USDT jetton on TON (raw form).
USDT_JETTON_MASTER_RAW = "0:b113a994b5024a16719f69139328eb759596c38a25f59028b146fecdc3621dfe"
USDT_DECIMALS = 6

TONAPI_BASE = "https://tonapi.io/v2"
TONCENTER_BASE = "https://toncenter.com/api/v3"
HTTP_TIMEOUT_SEC = 15.0
TX_PAGE_LIMIT = 100


class ChainUnavailable(Exception):
    """Chain data could not be read (HTTP error, rate limit, bad payload)."""


def _tonapi_headers() -> dict[str, str]:
    headers = {"Accept": "application/json"}
    key = (getattr(settings, "TONAPI_KEY", None) or "").strip()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    return headers


def _toncenter_headers() -> dict[str, str]:
    headers = {"Accept": "application/json"}
    key = (getattr(settings, "TONCENTER_API_KEY", None) or "").strip()
    if key:
        headers["X-API-Key"] = key
    return headers


def _get_json(
    url: str,
    *,
    headers: dict[str, str],
    params: dict[str, Any] | None = None,
    timeout: float = HTTP_TIMEOUT_SEC,
) -> dict:
    from .outbound_proxy import direct_httpx_client

    try:
        with direct_httpx_client(timeout=timeout, headers=headers) as http:
            response = http.get(url, params=params)
    except Exception as exc:  # noqa: BLE001
        raise ChainUnavailable(f"{url}: {exc}") from exc
    if response.status_code != 200:
        raise ChainUnavailable(f"{url}: HTTP {response.status_code}")
    try:
        payload = response.json()
    except ValueError as exc:
        raise ChainUnavailable(f"{url}: invalid JSON") from exc
    if not isinstance(payload, dict):
        raise ChainUnavailable(f"{url}: unexpected payload")
    return payload


def _b64_decode(value: str) -> bytes:
    s = (value or "").strip().replace("-", "+").replace("_", "/")
    s += "=" * (-len(s) % 4)
    return base64.b64decode(s)


def normalize_address(address: str | None) -> str:
    """Raw ``wc:hex`` (lowercase) for raw or user-friendly addresses; ``""`` if invalid."""
    value = (address or "").strip()
    if not value:
        return ""
    if ":" in value:
        wc, _, body = value.partition(":")
        try:
            return f"{int(wc)}:{bytes.fromhex(body).hex()}"
        except ValueError:
            return ""
    try:
        raw = _b64_decode(value)
    except (ValueError, TypeError):
        return ""
    if len(raw) != 36:
        return ""
    workchain = int.from_bytes(raw[1:2], "big", signed=True)
    return f"{workchain}:{raw[2:34].hex()}"


def cell_hash_hex(boc: bytes) -> str | None:
    """Representation hash of the root cell, or None when no cell library is installed."""
    if not boc:
        return None
    for module in ("ton_core", "pytoniq_core"):
        try:
            cell_cls = __import__(module, fromlist=["Cell"]).Cell
        except (ImportError, AttributeError):
            continue
        try:
            cell = cell_cls.one_from_boc(boc)
            digest = cell.hash
            return digest.hex() if isinstance(digest, (bytes, bytearray)) else str(digest).lower()
        except Exception:  # noqa: BLE001
            logger.warning("ton_cell_hash_failed module=%s", module)
            return None
    return None


def payload_hash_from_b64(payload: str | None) -> str | None:
    if not payload:
        return None
    try:
        return cell_hash_hex(_b64_decode(payload))
    except (ValueError, TypeError):
        return None


def payload_hash_from_hex(raw_body: str | None) -> str | None:
    if not raw_body:
        return None
    try:
        return cell_hash_hex(bytes.fromhex(raw_body))
    except ValueError:
        return None


def _units_to_usdt(raw: Any) -> Decimal:
    try:
        return (Decimal(str(raw or 0)) / (Decimal(10) ** USDT_DECIMALS)).quantize(Decimal("0.0001"))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ChainUnavailable(f"bad jetton balance {raw!r}") from exc


def tonapi_usdt_balance(owner: str, *, timeout: float = HTTP_TIMEOUT_SEC) -> Decimal:
    """Official USDT balance via TonAPI. 0 when the wallet holds no USDT jetton."""
    payload = _get_json(
        f"{TONAPI_BASE}/accounts/{owner}/jettons", headers=_tonapi_headers(), timeout=timeout
    )
    balances = payload.get("balances")
    if not isinstance(balances, list):
        raise ChainUnavailable("tonapi jettons: no balances list")
    for item in balances:
        jetton = (item or {}).get("jetton") or {}
        if normalize_address(jetton.get("address")) != USDT_JETTON_MASTER_RAW:
            continue
        decimals = int(jetton.get("decimals") or USDT_DECIMALS)
        try:
            return (Decimal(str(item.get("balance") or 0)) / (Decimal(10) ** decimals)).quantize(
                Decimal("0.0001")
            )
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise ChainUnavailable("tonapi jettons: bad balance") from exc
    return Decimal("0")


def toncenter_usdt_balance(owner: str, *, timeout: float = HTTP_TIMEOUT_SEC) -> Decimal:
    """Official USDT balance via toncenter v3 — independent of TonAPI."""
    payload = _get_json(
        f"{TONCENTER_BASE}/jetton/wallets",
        headers=_toncenter_headers(),
        params={"owner_address": owner, "jetton_address": USDT_JETTON_MASTER_RAW, "limit": 1},
        timeout=timeout,
    )
    wallets = payload.get("jetton_wallets")
    if not isinstance(wallets, list):
        raise ChainUnavailable("toncenter jetton wallets: no list")
    if not wallets:
        return Decimal("0")
    return _units_to_usdt(wallets[0].get("balance"))


def wallet_transactions(owner: str, *, since_utime: int, max_pages: int = 5) -> list[dict[str, Any]]:
    """Wallet transactions newer than ``since_utime`` (newest first).

    Raises ``ChainUnavailable`` if the window could not be fully covered, so a caller
    never mistakes a truncated page for "no matching transaction".
    """
    result: list[dict[str, Any]] = []
    before_lt: int | None = None
    for _ in range(max_pages):
        params: dict[str, Any] = {"limit": TX_PAGE_LIMIT, "sort_order": "desc"}
        if before_lt is not None:
            params["before_lt"] = before_lt
        payload = _get_json(
            f"{TONAPI_BASE}/blockchain/accounts/{owner}/transactions",
            headers=_tonapi_headers(),
            params=params,
        )
        page = payload.get("transactions")
        if not isinstance(page, list):
            raise ChainUnavailable("tonapi transactions: no list")
        for tx in page:
            if int(tx.get("utime") or 0) < since_utime:
                return result
            result.append(tx)
        if len(page) < TX_PAGE_LIMIT:
            return result
        before_lt = int(page[-1].get("lt") or 0) or None
        if before_lt is None:
            break
    raise ChainUnavailable("tonapi transactions: window not fully covered")


def trace_succeeded(tx_hash: str) -> bool | None:
    """False if any transaction in the trace failed/aborted (e.g. bounced jetton transfer).

    None when the trace could not be read — callers must stay conservative.
    """
    try:
        payload = _get_json(f"{TONAPI_BASE}/traces/{tx_hash}", headers=_tonapi_headers())
    except ChainUnavailable:
        return None

    def _walk(node: dict[str, Any]) -> bool:
        tx = node.get("transaction") or {}
        if tx.get("aborted") or tx.get("success") is False:
            return False
        return all(_walk(child) for child in (node.get("children") or []) if isinstance(child, dict))

    return _walk(payload)


def tonviewer_url(tx_hash: str) -> str:
    return f"https://tonviewer.com/transaction/{tx_hash}"
