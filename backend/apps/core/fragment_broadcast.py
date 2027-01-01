"""Pre-broadcast journal for Fragment Stars/Premium purchases.

fragment-api-py signs and broadcasts inside ``execute_transaction`` and then waits for
confirmation; on ``ConfirmationTimeout`` (or any failure after sending) the tx hash is
lost. We wrap that single point of no return:

- before broadcast: persist the exact messages (destination, amount, body cell hash,
  comment) into the payout claim (``metadata["fragment_tx"]``) in its own commit;
- refuse a second broadcast for the same order while a previous one may have landed
  (blocks method fallback, proxy re-runs and blind admin retries);
- after: record ``sent`` / ``not_sent`` (provably failed before sending) / ``uncertain``.

``payout_verify`` later matches the journal against the wallet's on-chain history to
decide "money left" vs "never sent" without guessing.
"""

from __future__ import annotations

import asyncio
import contextvars
import logging
from contextlib import contextmanager
from typing import Any, Iterator

from django.db import close_old_connections, transaction
from django.utils import timezone

from .exceptions import ClientError

logger = logging.getLogger(__name__)

STATE_BROADCASTING = "broadcasting"
STATE_SENT = "sent"
STATE_UNCERTAIN = "uncertain"
STATE_NOT_SENT = "not_sent"
STATE_BOUNCED = "bounced"
# States where money may already have left the wallet — never broadcast again.
MAY_HAVE_SENT_STATES = frozenset({STATE_BROADCASTING, STATE_SENT, STATE_UNCERTAIN, STATE_BOUNCED})

# fragment-api-py raises these before ``_send_and_confirm`` — nothing was signed/sent.
_PRE_SEND_MESSAGES = (
    "insufficient balance:",
    "failed to fetch wallet balance:",
    "fragment returned invalid transaction payload",
)

_GUARD: contextvars.ContextVar["BroadcastGuard | None"] = contextvars.ContextVar(
    "fragment_broadcast_guard", default=None
)
_PATCH_ATTR = "_starpay_broadcast_guarded"
_PATCHED_MODULES = (
    "FragmentAPI.methods.purchase_stars",
    "FragmentAPI.methods.purchase_premium",
)


def journal(meta: dict[str, Any] | None) -> dict[str, Any]:
    raw = (meta or {}).get("fragment_tx") if isinstance(meta, dict) else None
    return dict(raw) if isinstance(raw, dict) else {}


def journal_state(meta: dict[str, Any] | None) -> str:
    return str(journal(meta).get("state") or "")


def may_have_sent(meta: dict[str, Any] | None) -> bool:
    return journal_state(meta) in MAY_HAVE_SENT_STATES


def _now_iso() -> str:
    return timezone.now().isoformat()


def _fragment_wallet_address() -> str:
    from . import partner_signer, ton_chain
    from .models import Wallet

    signer = partner_signer.current()
    if signer is not None:
        return ton_chain.normalize_address(signer.address)
    row = Wallet.objects.only("address").order_by("id").first()
    address = ton_chain.normalize_address(getattr(row, "address", "") or "")
    if address:
        return address
    try:
        from django.core.cache import cache

        from .fragment_client import WALLET_BALANCE_CACHE_KEY

        cached = cache.get(WALLET_BALANCE_CACHE_KEY)
        if isinstance(cached, dict):
            return ton_chain.normalize_address(cached.get("address") or "")
    except Exception:  # noqa: BLE001
        logger.exception("fragment_broadcast_wallet_address_cache_failed")
    return ""


def _decode_comment(payload: str | None) -> str | None:
    if not payload:
        return None
    try:
        from FragmentAPI.utils.decoder import decode_boc_comment
    except ImportError:
        return None
    try:
        text = decode_boc_comment(payload)
    except Exception:  # noqa: BLE001
        return None
    return str(text)[:500] if isinstance(text, str) and text else None


def snapshot_messages(transaction_data: dict[str, Any]) -> list[dict[str, Any]]:
    """What exactly is about to be signed: destination, nanotons, body hash, comment."""
    from . import ton_chain

    inner = (transaction_data or {}).get("transaction") or {}
    out: list[dict[str, Any]] = []
    for msg in inner.get("messages") or []:
        payload = msg.get("payload") or None
        try:
            amount = int(msg.get("amount") or 0)
        except (TypeError, ValueError):
            amount = 0
        out.append(
            {
                "dest": ton_chain.normalize_address(msg.get("address")),
                "amount": amount,
                "body_hash": ton_chain.payload_hash_from_b64(payload),
                "comment": _decode_comment(payload),
            }
        )
    return out


def is_pre_send_failure(exc: BaseException) -> bool:
    message = (str(exc) or "").strip().lower()
    return any(message.startswith(prefix) for prefix in _PRE_SEND_MESSAGES)


class BroadcastGuard:
    """Per-order journal writer; lives in a contextvar for one fulfill attempt."""

    def __init__(self, order_id: str) -> None:
        self.order_id = str(order_id)
        self.broadcast_started = False

    def _locked_claim(self):
        from .models import OnChainTransfer

        return (
            OnChainTransfer.objects.select_for_update()
            .filter(idempotency_key=f"payout:{self.order_id}")
            .first()
        )

    def before_broadcast(self, messages: list[dict[str, Any]]) -> None:
        try:
            with transaction.atomic():
                claim = self._locked_claim()
                if claim is None:
                    raise ClientError(
                        "FRAGMENT_TX_NO_CLAIM",
                        "Payout claim missing — refusing to broadcast without a journal",
                        409,
                    )
                meta = dict(claim.metadata or {})
                tx = journal(meta)
                if tx.get("state") in MAY_HAVE_SENT_STATES:
                    raise ClientError(
                        "FRAGMENT_TX_ALREADY_BROADCAST",
                        "A Fragment payment for this order may already be on-chain "
                        f"(journal state={tx.get('state')}) — verify on chain before retrying",
                        409,
                    )
                attempts = list(tx.get("attempts") or [])
                attempts.append({"at": _now_iso(), "messages": messages, "outcome": STATE_BROADCASTING})
                tx.update(
                    {
                        "state": STATE_BROADCASTING,
                        "wallet": tx.get("wallet") or _fragment_wallet_address(),
                        "first_at": tx.get("first_at") or attempts[-1]["at"],
                        "attempts": attempts[-10:],
                    }
                )
                meta["fragment_tx"] = tx
                meta["fragment_tx_tracking"] = True
                claim.metadata = meta
                claim.save(update_fields=["metadata", "updated_at"])
        finally:
            close_old_connections()

    def after_broadcast(self, *, outcome: str, tx_hash: str = "", error: str = "") -> None:
        try:
            with transaction.atomic():
                claim = self._locked_claim()
                if claim is None:
                    return
                meta = dict(claim.metadata or {})
                tx = journal(meta)
                attempts = list(tx.get("attempts") or [])
                if attempts:
                    last = dict(attempts[-1])
                    last.update({"outcome": outcome, "ended_at": _now_iso()})
                    if tx_hash:
                        last["lib_tx_hash"] = tx_hash
                    if error:
                        last["error"] = error[:300]
                    attempts[-1] = last
                tx["attempts"] = attempts
                tx["state"] = outcome
                meta["fragment_tx"] = tx
                claim.metadata = meta
                claim.save(update_fields=["metadata", "updated_at"])
        except Exception:  # noqa: BLE001
            # Journal must never mask the purchase result; state stays "broadcasting" (= may have sent).
            logger.exception("fragment_broadcast_after_failed order=%s outcome=%s", self.order_id, outcome)
        finally:
            close_old_connections()


@contextmanager
def guard_order(order_id: str) -> Iterator[BroadcastGuard]:
    guard = BroadcastGuard(order_id)
    token = _GUARD.set(guard)
    try:
        yield guard
    finally:
        _GUARD.reset(token)


def current_guard() -> BroadcastGuard | None:
    return _GUARD.get()


def broadcast_started() -> bool:
    guard = _GUARD.get()
    return bool(guard and guard.broadcast_started)


def _wrap(original):
    async def guarded_execute_transaction(client, transaction_data, *args, **kwargs):
        guard = _GUARD.get()
        if guard is None:
            return await original(client, transaction_data, *args, **kwargs)

        messages = await asyncio.to_thread(snapshot_messages, transaction_data)
        await asyncio.to_thread(guard.before_broadcast, messages)
        guard.broadcast_started = True
        try:
            result = await original(client, transaction_data, *args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            if is_pre_send_failure(exc):
                await asyncio.to_thread(guard.after_broadcast, outcome=STATE_NOT_SENT, error=str(exc))
                guard.broadcast_started = False
                raise
            await asyncio.to_thread(guard.after_broadcast, outcome=STATE_UNCERTAIN, error=str(exc))
            raise ClientError(
                "FRAGMENT_TX_UNCONFIRMED",
                f"Fragment payment broadcast not confirmed — verifying on chain: {str(exc)[:160]}",
                502,
            ) from exc
        except BaseException as exc:
            await asyncio.to_thread(guard.after_broadcast, outcome=STATE_UNCERTAIN, error=repr(exc))
            raise
        await asyncio.to_thread(
            guard.after_broadcast,
            outcome=STATE_SENT,
            tx_hash=str(getattr(result, "tx_hash", "") or ""),
        )
        return result

    setattr(guarded_execute_transaction, _PATCH_ATTR, True)
    return guarded_execute_transaction


def install() -> None:
    """Idempotently wrap ``execute_transaction`` where the purchase flows look it up."""
    import importlib

    for name in _PATCHED_MODULES:
        try:
            module = importlib.import_module(name)
        except ImportError:
            continue
        current = getattr(module, "execute_transaction", None)
        if current is None or getattr(current, _PATCH_ATTR, False):
            continue
        module.execute_transaction = _wrap(current)


def find_client_error(exc: BaseException | None) -> ClientError | None:
    """Our ClientError raised inside the library comes back wrapped in UnexpectedError."""
    seen = 0
    while exc is not None and seen < 10:
        if isinstance(exc, ClientError):
            return exc
        exc = exc.__cause__ or exc.__context__
        seen += 1
    return None
