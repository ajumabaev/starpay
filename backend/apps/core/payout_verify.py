"""Decide from the chain whether an ambiguous Fragment payout actually left the wallet.

Input is the pre-broadcast journal written by ``fragment_broadcast`` (exact destination,
amount and body-cell hash of every signed message). We scan the Fragment wallet's
outgoing messages since the first attempt:

- ``sent``      — an outgoing message with the same destination + body hash (or comment)
                  exists → product was paid; complete the order with that tx hash.
- ``not_sent``  — no matching message (not even a weak dest+amount one) and the send
                  window + indexer grace has passed → safe to release the claim and retry.
- ``pending``   — window still open; check again later.
- ``bounced``   — the matching payment failed downstream; money may be back — ops review.
- ``unknown``   — chain unreadable, only weak matches, or a legacy claim without a
                  journal; never auto-acts, only shows candidates to ops.
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Any

from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from . import fragment_broadcast, ton_chain
from .models import BuyOrder, OnChainTransfer

logger = logging.getLogger(__name__)

VERDICT_SENT = "sent"
VERDICT_NOT_SENT = "not_sent"
VERDICT_PENDING = "pending"
VERDICT_BOUNCED = "bounced"
VERDICT_UNKNOWN = "unknown"

# fragment-api-py: up to 6 send retries + 40×3 s confirmation polls; signed messages
# stay valid ~1 min after the last attempt.
SEND_WINDOW = timedelta(minutes=15)
SETTLE_GRACE = timedelta(minutes=3)
LOOKBACK_SLACK_SEC = 120
LEGACY_WINDOW = timedelta(minutes=20)
UNKNOWN_ALERT_AFTER = timedelta(minutes=30)


@dataclass
class PayoutVerdict:
    verdict: str
    reason: str
    tx_hashes: list[str] = field(default_factory=list)
    candidates: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["checked_at"] = timezone.now().isoformat()
        return data


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    parsed = parse_datetime(str(value))
    if parsed is None:
        return None
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed)
    return parsed


def _out_messages(tx: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for msg in tx.get("out_msgs") or []:
        if not isinstance(msg, dict):
            continue
        decoded = msg.get("decoded_body")
        comment = None
        if msg.get("decoded_op_name") == "text_comment" and isinstance(decoded, dict):
            comment = decoded.get("text")
        try:
            value = int(msg.get("value") or 0)
        except (TypeError, ValueError):
            value = 0
        out.append(
            {
                "dest": ton_chain.normalize_address(((msg.get("destination") or {}).get("address"))),
                "amount": value,
                "body_hash": ton_chain.payload_hash_from_hex(msg.get("raw_body")),
                "comment": comment,
            }
        )
    return out


def _match(out: dict[str, Any], expected: dict[str, Any]) -> str:
    """'strong' (same dest + body), 'weak' (same dest + amount, body not comparable), ''."""
    if not expected.get("dest") or out["dest"] != expected["dest"]:
        return ""
    if expected.get("body_hash") and out.get("body_hash"):
        return "strong" if out["body_hash"] == expected["body_hash"] else ""
    if expected.get("comment") and out.get("comment") is not None:
        return "strong" if out["comment"] == expected["comment"] else ""
    return "weak" if int(out["amount"]) == int(expected.get("amount") or 0) else ""


def _candidate(tx: dict[str, Any], out: dict[str, Any]) -> dict[str, Any]:
    tx_hash = str(tx.get("hash") or "")
    return {
        "tx_hash": tx_hash,
        "utime": int(tx.get("utime") or 0),
        "dest": out["dest"],
        "amount_nano": int(out["amount"]),
        "comment": (out.get("comment") or "")[:120],
        "url": ton_chain.tonviewer_url(tx_hash) if tx_hash else "",
    }


def _verify_legacy(meta: dict[str, Any], wallet: str) -> PayoutVerdict:
    """Claim from before the journal existed: show outgoing payments around the invoke time."""
    started = _parse_dt(meta.get("fragment_invoke_started_at"))
    if started is None or not wallet:
        return PayoutVerdict(VERDICT_UNKNOWN, "legacy claim without invoke time / wallet")
    try:
        txs = ton_chain.wallet_transactions(
            wallet, since_utime=int(started.timestamp()) - LOOKBACK_SLACK_SEC
        )
    except ton_chain.ChainUnavailable as exc:
        return PayoutVerdict(VERDICT_UNKNOWN, f"chain unavailable: {exc}"[:200])
    until = int((started + LEGACY_WINDOW).timestamp())
    candidates = [
        _candidate(tx, out)
        for tx in txs
        if int(tx.get("utime") or 0) <= until
        for out in _out_messages(tx)
        if out["dest"] and out["dest"] != wallet
    ]
    return PayoutVerdict(
        VERDICT_UNKNOWN,
        "legacy claim (no pre-broadcast journal) — compare candidates manually",
        candidates=candidates[:10],
    )


def verify_payout_claim(claim: OnChainTransfer, *, now: datetime | None = None) -> PayoutVerdict:
    now = now or timezone.now()
    meta = claim.metadata if isinstance(claim.metadata, dict) else {}
    tx_journal = fragment_broadcast.journal(meta)
    wallet = ton_chain.normalize_address(tx_journal.get("wallet") or "") or (
        fragment_broadcast._fragment_wallet_address()
    )
    attempts = [a for a in (tx_journal.get("attempts") or []) if isinstance(a, dict)]
    if not attempts:
        return _verify_legacy(meta, wallet)
    if not wallet:
        return PayoutVerdict(VERDICT_UNKNOWN, "Fragment wallet address unknown")

    relevant = [a for a in attempts if a.get("outcome") != fragment_broadcast.STATE_NOT_SENT]
    if not relevant:
        return PayoutVerdict(VERDICT_NOT_SENT, "every attempt failed before signing/sending")

    starts = [d for d in (_parse_dt(a.get("at")) for a in relevant) if d is not None]
    if not starts:
        return PayoutVerdict(VERDICT_UNKNOWN, "journal attempts without timestamps")
    since = int(min(starts).timestamp()) - LOOKBACK_SLACK_SEC
    try:
        txs = ton_chain.wallet_transactions(wallet, since_utime=since)
    except ton_chain.ChainUnavailable as exc:
        return PayoutVerdict(VERDICT_UNKNOWN, f"chain unavailable: {exc}"[:200])

    expected = [m for a in relevant for m in (a.get("messages") or []) if isinstance(m, dict)]
    strong: list[str] = []
    weak: list[dict[str, Any]] = []
    for tx in txs:
        tx_hash = str(tx.get("hash") or "")
        for out in _out_messages(tx):
            kinds = {_match(out, exp) for exp in expected}
            if "strong" in kinds and tx_hash and tx_hash not in strong:
                strong.append(tx_hash)
            elif "weak" in kinds:
                weak.append(_candidate(tx, out))

    if strong:
        # Oldest first: that is the payment Fragment credited.
        strong.reverse()
        if ton_chain.trace_succeeded(strong[0]) is False:
            return PayoutVerdict(
                VERDICT_BOUNCED,
                "payment found on chain but its trace failed (bounced) — funds may be back",
                tx_hashes=strong,
            )
        reason = "matching payment found on chain"
        if len(strong) > 1:
            reason += f" ({len(strong)} matching payments — check for a double charge)"
        return PayoutVerdict(VERDICT_SENT, reason, tx_hashes=strong)

    if weak:
        return PayoutVerdict(
            VERDICT_UNKNOWN,
            "only dest+amount matches (body not comparable) — verify manually",
            candidates=weak[:10],
        )

    ends = []
    for attempt in relevant:
        ended = _parse_dt(attempt.get("ended_at"))
        started = _parse_dt(attempt.get("at"))
        if ended is not None:
            ends.append(ended)
        elif started is not None:
            ends.append(started + SEND_WINDOW)
    settle_at = max(ends) + SETTLE_GRACE
    if now < settle_at:
        return PayoutVerdict(
            VERDICT_PENDING,
            f"no matching payment yet; window open until {settle_at.isoformat()}",
        )
    return PayoutVerdict(VERDICT_NOT_SENT, "no matching outgoing payment after the send window")


def _payout_claim(order_id: str, *, lock: bool = False) -> OnChainTransfer | None:
    qs = OnChainTransfer.objects.filter(idempotency_key=f"payout:{order_id}")
    if lock:
        qs = qs.select_for_update()
    return qs.first()


def _alert(kind: str, text: str, ttl_sec: int = 60 * 60) -> None:
    try:
        from .ops_alerts import enqueue_ops_loss_alert

        enqueue_ops_loss_alert(kind=kind, text=text, ttl_sec=ttl_sec)
    except Exception:  # noqa: BLE001
        logger.exception("payout_verify_alert_failed kind=%s", kind)


def resolve_ambiguous_payout(
    order_id: str,
    *,
    apply: bool = True,
    source: str = "auto",
    requeue: bool = True,
) -> dict[str, Any]:
    """Verify an empty payout claim on chain and (optionally) act on a definite verdict.

    ``sent`` → order COMPLETED with the on-chain hash; ``not_sent`` → claim released and
    the order re-queued (if still active). Other verdicts only record ``chain_check``.
    """
    from .services import (
        _complete_order_from_transfers,
        _release_empty_payout_claim_for_retry,
    )
    from .locks import try_named_lock

    order_id = str(order_id)
    claim = _payout_claim(order_id)
    if claim is None:
        return {"ok": False, "verdict": VERDICT_UNKNOWN, "reason": "no payout claim"}
    if (claim.tx_hash or "").strip():
        return {"ok": True, "verdict": VERDICT_SENT, "reason": "claim already has tx_hash", "tx_hash": claim.tx_hash}

    verdict = verify_payout_claim(claim)
    outcome: dict[str, Any] = {"ok": True, **verdict.as_dict(), "applied": False}
    allow_requeue = requeue
    requeue = False

    with try_named_lock(f"fulfill:{order_id}", ttl_seconds=120) as acquired:
        if not acquired:
            outcome["reason"] = f"{verdict.reason} (fulfill in progress — not applied)"
            return outcome
        with transaction.atomic():
            order = BuyOrder.objects.select_for_update().filter(id=order_id).first()
            claim = _payout_claim(order_id, lock=True)
            if order is None or claim is None:
                return {"ok": False, "verdict": VERDICT_UNKNOWN, "reason": "order/claim vanished"}
            if (claim.tx_hash or "").strip():
                return {"ok": True, "verdict": VERDICT_SENT, "reason": "claim got tx_hash meanwhile"}

            meta = dict(claim.metadata or {})
            check = verdict.as_dict()
            check["source"] = source
            meta["chain_check"] = check
            tx_journal = fragment_broadcast.journal(meta)
            claim.metadata = meta

            if apply and verdict.verdict == VERDICT_SENT:
                tx_hash = verdict.tx_hashes[0]
                if tx_journal:
                    tx_journal["state"] = fragment_broadcast.STATE_SENT
                    tx_journal["chain_tx_hash"] = tx_hash
                    meta["fragment_tx"] = tx_journal
                claim.metadata = meta
                claim.tx_hash = tx_hash
                claim.status = OnChainTransfer.STATUS_CONFIRMED
                claim.save(update_fields=["metadata", "tx_hash", "status", "updated_at"])
                OnChainTransfer.objects.filter(idempotency_key=f"swap:{order_id}").update(
                    tx_hash=tx_hash,
                    status=OnChainTransfer.STATUS_CONFIRMED,
                    updated_at=timezone.now(),
                )
                if order.status != BuyOrder.STATUS_COMPLETED:
                    order.payout_tx_hash = tx_hash
                    order.swap_tx_hash = order.swap_tx_hash or tx_hash
                    _complete_order_from_transfers(
                        order, dry_run=False, swap_tx=order.swap_tx_hash, payout_tx=tx_hash
                    )
                outcome["applied"] = True
            elif apply and verdict.verdict == VERDICT_NOT_SENT:
                if tx_journal:
                    tx_journal["state"] = fragment_broadcast.STATE_NOT_SENT
                    tx_journal["verified_not_sent_at"] = timezone.now().isoformat()
                    meta["fragment_tx"] = tx_journal
                meta.pop("fragment_invoke_started", None)
                meta.pop("fragment_invoke_started_at", None)
                claim.metadata = meta
                claim.save(update_fields=["metadata", "updated_at"])
                if claim.status == OnChainTransfer.STATUS_SUBMITTED:
                    _release_empty_payout_claim_for_retry(order, reason=f"chain_verified_not_sent:{source}")
                order_meta = order.metadata if isinstance(order.metadata, dict) else {}
                requeue = (
                    allow_requeue
                    and order.status in BuyOrder.ACTIVE_FULFILL_STATUSES
                    and not order.manual_fulfill_only
                    and not order_meta.get("admin_manual_complete")
                )
                outcome["applied"] = True
            else:
                if verdict.verdict == VERDICT_BOUNCED and tx_journal:
                    tx_journal["state"] = fragment_broadcast.STATE_BOUNCED
                    meta["fragment_tx"] = tx_journal
                    claim.metadata = meta
                claim.save(update_fields=["metadata", "updated_at"])
            number = order.number or order.id
            order_status = order.status

    if requeue:
        from .tasks import schedule_fulfill_buy_order

        schedule_fulfill_buy_order(order_id)
    outcome["requeued"] = requeue

    if verdict.verdict == VERDICT_SENT and outcome["applied"]:
        _alert(
            f"payout_verify_sent:{order_id}",
            "✅ Ambiguous Fragment payout found on chain — order completed\n"
            f"Order №{number}\n"
            f"Tx: {ton_chain.tonviewer_url(verdict.tx_hashes[0])}\n"
            f"{verdict.reason}",
        )
    elif verdict.verdict == VERDICT_NOT_SENT and outcome["applied"]:
        _alert(
            f"payout_verify_not_sent:{order_id}",
            "ℹ️ Fragment payout verified NOT sent on chain — claim released\n"
            f"Order №{number} (status {order_status})\n"
            + ("Re-queued for fulfillment." if requeue else "Order not active — use admin Process."),
        )
    elif verdict.verdict == VERDICT_BOUNCED:
        _alert(
            f"payout_verify_bounced:{order_id}",
            "⚠️ Fragment payment bounced on chain — manual review\n"
            f"Order №{number}\n"
            f"Tx: {ton_chain.tonviewer_url(verdict.tx_hashes[0])}\n"
            "Check Fragment wallet balance / order on Fragment before retrying.",
        )
    elif verdict.verdict == VERDICT_UNKNOWN:
        first_at = _parse_dt(
            fragment_broadcast.journal(claim.metadata).get("first_at")
            or (claim.metadata or {}).get("fragment_invoke_started_at")
        )
        if first_at is None or timezone.now() - first_at >= UNKNOWN_ALERT_AFTER:
            lines = [
                "⚠️ Fragment payout still ambiguous — manual check needed",
                f"Order №{number}",
                f"Reason: {verdict.reason}",
            ]
            for cand in verdict.candidates[:5]:
                lines.append(f"• {cand['amount_nano'] / 1e9:.4f} TON → {cand['url']}")
            _alert(f"payout_verify_unknown:{order_id}", "\n".join(lines), ttl_sec=6 * 60 * 60)

    logger.info(
        "payout_verify order=%s verdict=%s applied=%s source=%s reason=%s",
        order_id,
        verdict.verdict,
        outcome["applied"],
        source,
        verdict.reason,
    )
    return outcome
