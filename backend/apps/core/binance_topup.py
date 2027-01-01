"""Auto-top-up Fragment treasury USDT from Binance (TON network).

Event-driven: paid orders, fulfill success/failure, TREASURY_NOT_FUNDED.
Enqueue is coalesced so a burst of orders becomes one Celery job. A 10-minute
beat only runs if a Binance withdraw is already in flight (history poll). A
3-minute beat also enqueues when auto top-up is enabled (coalesced + healthy
skip) so Fragment cannot stay under threshold with no traffic.

The admin amount is the **net** USDT that must arrive on the TON wallet.
Binance withdraw fee is added on top. If Spot USDT is short, TON (ex-GRAM)
and UZS are converted first. Funding wallet is swept via POST get-funding-asset.
Auto top-up cannot invent Spot balance — fund Binance separately.
"""

from __future__ import annotations

import logging
import secrets
from datetime import timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from django.core.cache import cache
from django.utils import timezone

from .exceptions import ClientError
from .models import Wallet

logger = logging.getLogger(__name__)

LOCK_KEY = "binance:usdt_topup_lock"
LOCK_TTL = 140
ENQUEUE_KEY = "binance:topup:enqueue"
URGENT_ENQUEUE_KEY = "binance:topup:enqueue_urgent"
HEALTHY_KEY = "binance:topup:healthy"
NEED_USDT_KEY = "binance:topup:need_usdt"
ENQUEUE_COALESCE_SEC = 30
URGENT_COALESCE_SEC = 5
HEALTHY_SKIP_SEC = 60
NEED_USDT_TTL_SEC = 15 * 60
AWAITING_CREDIT_MINUTES = 20
PENDING_STALE_MINUTES = 45
STATUS_MAX = 240
ALERT_COOLDOWN_SEC = 15 * 60

_WALLET_STATUS_FIELDS = [
    "binance_topup_status",
    "binance_last_withdraw_id",
    "binance_pending_withdraw_id",
    "binance_pending_amount",
    "binance_last_topup_at",
    "binance_awaiting_credit_until",
    "updated_at",
]

_ALERT_REASONS = {
    "no_keys",
    "no_address",
    "bad_config",
    "fragment_balance",
    "travel_rule",
    "withdraw_disabled",
    "below_min",
    "amount_too_small",
    "binance_underfunded",
    "convert_failed",
    "error",
    "crash",
    "pending_stale",
    "withdraw_failed",
}


def _dec(value: Any) -> Decimal:
    try:
        return Decimal(str(value or "0"))
    except (InvalidOperation, ValueError, TypeError):
        return Decimal("0")


def validate_topup_amounts(*, threshold: Decimal, amount: Decimal) -> None:
    """Admin + runtime: one net credit must lift the wallet above the trigger.

    Binance USDT/TON ``withdrawMin`` is enforced later when building the gross
    withdraw (see ``gross_withdraw_for_net``) — not as a fixed app floor here.
    """
    need = _dec(threshold)
    qty = _dec(amount)
    if need <= 0:
        raise ClientError("BINANCE_CONFIG", "Minimum USDT threshold must be greater than 0", 400)
    if qty <= 0:
        raise ClientError("BINANCE_CONFIG", "Top-up amount must be greater than 0", 400)
    if qty <= need:
        raise ClientError(
            "BINANCE_CONFIG",
            "Top-up amount must be greater than the minimum threshold, otherwise Binance would loop",
            400,
        )


def invalidate_fragment_usdt_cache() -> None:
    """Balance changed (spend or empty treasury) — next check must hit TonAPI."""
    try:
        from . import fragment_client

        cache.delete(fragment_client.WALLET_BALANCE_CACHE_KEY)
    except Exception:  # noqa: BLE001
        logger.exception("binance_topup_balance_cache_clear_failed")
    cache.delete(HEALTHY_KEY)


def _mark_healthy() -> None:
    cache.set(HEALTHY_KEY, "1", timeout=HEALTHY_SKIP_SEC)


def _is_partner_address(address: str) -> bool:
    """True when this TON address belongs to any partner wallet."""
    from . import ton_chain
    from .models import PartnerWallet

    wanted = (address or "").strip()
    if not wanted:
        return False
    raw = ton_chain.normalize_address(wanted)
    for stored in PartnerWallet.objects.values_list("address", flat=True).iterator():
        other = (stored or "").strip()
        if other == wanted or (raw and ton_chain.normalize_address(other) == raw):
            return True
    return False


def enqueue_binance_usdt_topup(
    *,
    urgent: bool = False,
    spent: bool = False,
    need_usdt: Decimal | None = None,
) -> bool:
    """Queue a background top-up. Returns True if a Celery task was actually sent.

    ``spent``: Fragment USDT just moved (successful fulfill) — drop healthy skip.
    ``urgent``: treasury empty — bypass the 30s coalesce (still 5s among urgents).
    ``need_usdt``: order cost that failed payment_methods — raise effective threshold
    so we do not mark healthy while Fragment still cannot cover the order.
    """
    from . import partner_signer

    if partner_signer.current() is not None:  # partner spend never refills StarPay
        return False
    from .tasks import maybe_binance_usdt_topup_task

    wallet = Wallet.objects.only("binance_topup_enabled", "address").order_by("id").first()
    if wallet is None or not wallet.binance_topup_enabled:
        return False
    if _is_partner_address(wallet.address):
        return False
    need = _dec(need_usdt)
    if need > 0:
        prev = _dec(cache.get(NEED_USDT_KEY))
        if need > prev:
            cache.set(NEED_USDT_KEY, str(need), timeout=NEED_USDT_TTL_SEC)
    if spent or urgent:
        invalidate_fragment_usdt_cache()
    if not urgent:
        if not spent and cache.get(HEALTHY_KEY):
            return False
        if not cache.add(ENQUEUE_KEY, "1", timeout=ENQUEUE_COALESCE_SEC):
            return False
    elif not cache.add(URGENT_ENQUEUE_KEY, "1", timeout=URGENT_COALESCE_SEC):
        return False
    maybe_binance_usdt_topup_task.delay()
    return True


def _set_status(wallet: Wallet, status: str, **fields: Any) -> None:
    wallet.binance_topup_status = (status or "")[:STATUS_MAX]
    for key, value in fields.items():
        setattr(wallet, key, value)
    wallet.save(update_fields=list(_WALLET_STATUS_FIELDS))


def _alert(text: str) -> None:
    try:
        from .ops_alerts import enqueue_ops_alert

        enqueue_ops_alert(text)
    except Exception:  # noqa: BLE001
        logger.exception("binance_topup_alert_failed")


def _alert_throttled(reason: str, text: str, *, force: bool = False) -> None:
    key = f"binance:alert:{reason}"
    if not force and not cache.add(key, "1", timeout=ALERT_COOLDOWN_SEC):
        logger.info("binance_alert_throttled reason=%s", reason)
        return
    _alert(text)


def _fail(
    wallet: Wallet,
    reason: str,
    message: str,
    *,
    extra: dict[str, Any] | None = None,
    force_alert: bool = False,
) -> dict[str, Any]:
    _set_status(wallet, message)
    if reason in _ALERT_REASONS:
        _alert_throttled(reason, f"❌ {message}", force=force_alert)
    payload: dict[str, Any] = {"ok": False, "reason": reason, "error": message}
    if extra:
        payload.update(extra)
    return payload


def _fragment_usdt() -> Decimal:
    """Fresh on-chain USDT of the main wallet, never a partner wallet."""
    from . import fragment_client, partner_signer

    with partner_signer.main_wallet():
        balances = fragment_client.get_wallet_balances()
    if not fragment_client.usdt_balance_reliable(balances):
        raise ClientError(
            "FRAGMENT_BALANCE_UNKNOWN",
            (
                "Fragment USDT unreadable on-chain "
                f"(source={balances.get('usdt_source') or '?'}, "
                f"last known={balances.get('balance_usdt')}) — top-up skipped"
            ),
            503,
        )
    return _dec(balances.get("balance_usdt"))


def _poll_pending(wallet: Wallet) -> str | None:
    """Return a skip reason if we must not start a new withdraw, else None."""
    from . import binance_client

    pending_id = (wallet.binance_pending_withdraw_id or "").strip()
    awaiting = wallet.binance_awaiting_credit_until
    now = timezone.now()

    if pending_id:
        if wallet.binance_last_topup_at is None:
            _set_status(
                wallet,
                wallet.binance_topup_status or f"Pending Binance withdraw ({pending_id})",
                binance_last_topup_at=now,
            )
        try:
            row = binance_client.get_withdraw_by_order_id(withdraw_order_id=pending_id)
        except ClientError as exc:
            _set_status(wallet, f"Pending withdraw lookup failed: {exc.client_message}"[:STATUS_MAX])
            _alert_throttled("error", f"❌ Binance withdraw history failed: {exc.client_message}")
            return "pending"
        status = row.get("status") if isinstance(row, dict) else None
        name = binance_client.withdraw_status_name(status)
        last_at = wallet.binance_last_topup_at
        stale = bool(last_at and (now - last_at) > timedelta(minutes=PENDING_STALE_MINUTES))
        if row is None or binance_client.withdraw_is_pending(status):
            if stale:
                _set_status(
                    wallet,
                    f"Binance withdraw stale after {PENDING_STALE_MINUTES}m ({name or pending_id})",
                    binance_pending_withdraw_id="",
                    binance_pending_amount=Decimal("0"),
                )
                _alert_throttled(
                    "pending_stale",
                    "⚠️ Binance USDT top-up still pending/missing after "
                    f"{PENDING_STALE_MINUTES}m — releasing to retry. Check Binance history.",
                    force=True,
                )
                return None
            _set_status(wallet, f"Pending Binance withdraw ({name or pending_id})")
            return "pending"
        if binance_client.withdraw_is_failed(status):
            _set_status(
                wallet,
                f"Binance withdraw failed ({name})",
                binance_pending_withdraw_id="",
                binance_pending_amount=Decimal("0"),
            )
            _alert_throttled(
                "withdraw_failed",
                f"❌ Binance USDT top-up failed ({name}). Check whitelist / Travel Rule / balance.",
                force=True,
            )
            return None
        if binance_client.withdraw_is_success(status):
            _set_status(
                wallet,
                "Binance withdraw completed — waiting for TON credit",
                binance_pending_withdraw_id="",
                binance_last_withdraw_id=pending_id,
                binance_last_topup_at=now,
                binance_awaiting_credit_until=now + timedelta(minutes=AWAITING_CREDIT_MINUTES),
            )
            awaiting = wallet.binance_awaiting_credit_until
        else:
            _set_status(wallet, f"Pending Binance withdraw ({name or pending_id})")
            return "pending"

    if awaiting and awaiting > now:
        return "awaiting_credit"
    if awaiting and awaiting <= now:
        _set_status(
            wallet,
            wallet.binance_topup_status or "Awaiting-credit window expired",
            binance_awaiting_credit_until=None,
            binance_pending_amount=Decimal("0"),
        )
    return None


def _format_balances(balances: dict[str, Any] | None) -> str:
    if not balances:
        return "USDT=? TON=? UZS=?"
    usdt = _dec(balances.get("USDT"))
    ton = _dec(balances.get("TON"))
    gram = _dec(balances.get("GRAM"))
    uzs = _dec(balances.get("UZS"))
    bits = [f"USDT={usdt}", f"TON={ton}", f"UZS={uzs}"]
    if gram > 0:
        bits.append(f"GRAM={gram}")
    return " ".join(bits)


def _underfunded_message(
    *,
    net: Decimal,
    gross: Decimal,
    fee: Decimal,
    fragment_usdt: Decimal,
    threshold: Decimal,
    funded: dict[str, Any],
) -> str:
    steps = funded.get("steps") or []
    convert_bits = []
    for step in steps:
        if not isinstance(step, dict):
            continue
        asset = step.get("asset")
        if step.get("ok") and asset:
            convert_bits.append(f"{asset}→USDT +{step.get('got')}")
        elif asset and step.get("error"):
            convert_bits.append(f"{asset}: {step.get('error')}")
    convert_line = "; ".join(convert_bits) if convert_bits else "no convertible TON/UZS"
    return (
        "Binance cannot top up Fragment — not enough USDT/TON/UZS after fees. "
        f"Need {net} USDT on TON (withdraw {gross} incl. fee {fee}). "
        f"Spot {_format_balances(funded.get('balances'))}. "
        f"Convert: {convert_line}. "
        f"Fragment USDT={fragment_usdt} (threshold {threshold}). "
        "Fund Binance Spot or Funding with USDT, TON, or UZS."
    )


def _shrink_net_to_fit_spot(
    *,
    shortfall: Decimal,
    spot_free: Decimal,
    fee: Decimal,
    integer_multiple: Decimal,
    withdraw_min: Decimal,
) -> tuple[Decimal, Decimal] | None:
    """If Spot can cover shortfall(+fee) but not the buffered ask, shrink net to fit.

    Returns ``(net, gross)`` or None when Spot still cannot cover the order gap.
    """
    from . import binance_client

    need = _dec(shortfall)
    free = _dec(spot_free)
    fee_d = _dec(fee)
    if need <= 0 or free <= 0:
        return None
    # Largest net we can afford after fee (before Binance min bump).
    max_net = free - fee_d
    if max_net < need:
        # Gross may still hit withdraw_min; try shortfall-sized gross against Spot.
        try:
            gross = binance_client.gross_withdraw_for_net(
                net=need,
                fee=fee_d,
                integer_multiple=integer_multiple,
                withdraw_min=withdraw_min,
            )
        except ClientError:
            return None
        if gross <= free:
            return need, gross
        return None
    try:
        gross = binance_client.gross_withdraw_for_net(
            net=need,
            fee=fee_d,
            integer_multiple=integer_multiple,
            withdraw_min=withdraw_min,
        )
    except ClientError:
        return None
    if gross > free:
        return None
    return need, gross


def maybe_topup_fragment_usdt(*, force: bool = False, pending_only: bool = False) -> dict[str, Any]:
    """Withdraw a USDT chunk from Binance to the main Fragment wallet if needed."""
    from . import binance_client, partner_signer

    if partner_signer.current() is not None:
        return {"ok": False, "reason": "partner_wallet"}

    wallet = Wallet.objects.order_by("id").first()
    if wallet is None:
        return {"ok": False, "reason": "no_wallet"}
    pending_id = (wallet.binance_pending_withdraw_id or "").strip()
    awaiting = wallet.binance_awaiting_credit_until
    now = timezone.now()
    has_inflight = bool(pending_id or (awaiting and awaiting > now))
    if pending_only and not has_inflight:
        return {"ok": True, "reason": "idle"}
    if not wallet.binance_topup_enabled and not force:
        return {"ok": True, "reason": "disabled"}
    if not wallet.binance_topup_enabled:
        return {"ok": False, "reason": "disabled"}
    if force:
        invalidate_fragment_usdt_cache()
    if not force and not pending_only and cache.get(HEALTHY_KEY):
        return {"ok": True, "reason": "healthy_skip"}
    if not binance_client.credentials_configured():
        return _fail(
            wallet,
            "no_keys",
            "BINANCE_API_KEY / BINANCE_API_SECRET missing in .env",
        )
    address = (wallet.address or "").strip()
    if not address:
        return _fail(wallet, "no_address", "Fragment TON wallet address is missing")
    if _is_partner_address(address):
        return _fail(wallet, "partner_wallet", "Binance top-up never funds a partner wallet")

    try:
        validate_topup_amounts(
            threshold=wallet.binance_usdt_min_threshold,
            amount=wallet.binance_usdt_topup_amount,
        )
    except ClientError as exc:
        return _fail(wallet, "bad_config", exc.client_message)

    if not cache.add(LOCK_KEY, "1", timeout=LOCK_TTL):
        return {"ok": True, "reason": "locked"}

    try:
        wallet.refresh_from_db()
        if not wallet.binance_topup_enabled:
            return {"ok": not force, "reason": "disabled"}
        skip = _poll_pending(wallet)
        if skip:
            return {"ok": True, "reason": skip}

        try:
            usdt = _fragment_usdt()
        except ClientError as exc:
            if exc.code == "FRAGMENT_BALANCE_UNKNOWN":
                # Never withdraw on a guess; the 3-min beat re-checks once chain reads recover.
                _set_status(wallet, exc.client_message[:STATUS_MAX])
                logger.warning("binance_topup_balance_unknown %s", exc.client_message)
                return {"ok": True, "reason": "balance_unknown"}
            return _fail(
                wallet,
                "fragment_balance",
                f"Fragment balance check failed: {exc.client_message}",
            )

        threshold = _dec(wallet.binance_usdt_min_threshold)
        admin_net = _dec(wallet.binance_usdt_topup_amount)
        order_need = _dec(cache.get(NEED_USDT_KEY))
        # Cover the stuck order + modest headroom (admin threshold or +25% of need).
        # Do NOT force a hard +10 USDT floor — that oversized asks and failed Spot
        # checks when Binance almost had enough (e.g. Spot 13.2 vs gross 13.7).
        shortfall = max(Decimal("0"), order_need - usdt) if order_need > 0 else Decimal("0")
        order_buffer = (
            max(threshold, (order_need * Decimal("0.25")).quantize(Decimal("0.01")))
            if order_need > 0
            else Decimal("0")
        )
        # Order-driven: size to shortfall+buffer only — do not inflate to admin_net when
        # Binance Spot may only cover the order gap (oversized ask → underfunded fail).
        if shortfall > 0:
            net = shortfall + order_buffer
        else:
            net = admin_net
        effective_threshold = (
            max(threshold, order_need + Decimal("1")) if order_need > 0 else threshold
        )
        if not force and usdt >= effective_threshold:
            was_awaiting = bool(wallet.binance_awaiting_credit_until)
            if wallet.binance_awaiting_credit_until or order_need > 0:
                _set_status(
                    wallet,
                    f"Fragment USDT={usdt} (above {effective_threshold})",
                    binance_awaiting_credit_until=None,
                    binance_pending_amount=Decimal("0"),
                )
            cache.delete(NEED_USDT_KEY)
            _mark_healthy()
            if was_awaiting or order_need > 0:
                try:
                    from .services import retry_safe_treasury_frozen_orders

                    retry_safe_treasury_frozen_orders()
                except Exception:  # noqa: BLE001
                    logger.exception("retry_safe_treasury_frozen_after_credit_failed")
            return {
                "ok": True,
                "reason": "funded",
                "usdt": str(usdt),
                "threshold": str(effective_threshold),
            }
        if not force and usdt >= threshold and order_need > usdt:
            # Above admin min but still short for a stuck order — keep trying to top up.
            logger.info(
                "binance_topup_order_need fragment_usdt=%s threshold=%s order_need=%s net=%s",
                usdt,
                threshold,
                order_need,
                net,
            )

        try:
            if binance_client.travel_rule_required():
                return _fail(
                    wallet,
                    "travel_rule",
                    "Binance Travel Rule questionnaire required — cannot auto-withdraw",
                )

            net_info = binance_client.get_usdt_ton_network()
        except ClientError as exc:
            return _fail(wallet, "error", exc.client_message, extra={"code": exc.code})

        if not net_info["withdraw_enable"]:
            return _fail(wallet, "withdraw_disabled", "Binance USDT withdrawals on TON are disabled")

        fee = net_info["withdraw_fee"]
        withdraw_min = net_info["withdraw_min"]
        try:
            gross = binance_client.gross_withdraw_for_net(
                net=net,
                fee=fee,
                integer_multiple=net_info["withdraw_integer_multiple"],
                withdraw_min=withdraw_min,
            )
        except ClientError as exc:
            return _fail(wallet, "below_min", exc.client_message)

        if gross < withdraw_min:
            return _fail(
                wallet,
                "below_min",
                f"Top-up withdraw {gross} USDT is below Binance min {withdraw_min}",
                extra={"withdraw_min": str(withdraw_min)},
            )
        received = gross - fee
        # Admin top-ups must clear the min threshold. Order-driven top-ups may be smaller
        # when they still cover shortfall + buffer (Fragment already has some USDT).
        if received <= threshold and not (shortfall > 0 and received >= shortfall):
            return _fail(
                wallet,
                "amount_too_small",
                f"Net credit {received} USDT would not exceed threshold {threshold}",
            )

        try:
            funded = binance_client.ensure_spot_usdt(gross)
        except ClientError as exc:
            return _fail(
                wallet,
                "convert_failed",
                f"Binance convert/withdraw prep failed: {exc.client_message}",
                extra={"code": exc.code},
            )

        if not funded.get("ok") and shortfall > 0:
            # Spot almost enough but buffer/fee overshot — shrink to cover shortfall only.
            spot_free = _dec(funded.get("usdt"))
            shrunk = _shrink_net_to_fit_spot(
                shortfall=shortfall,
                spot_free=spot_free,
                fee=fee,
                integer_multiple=net_info["withdraw_integer_multiple"],
                withdraw_min=withdraw_min,
            )
            if shrunk is not None:
                net, gross = shrunk
                received = gross - fee
                try:
                    funded = binance_client.ensure_spot_usdt(gross)
                except ClientError as exc:
                    return _fail(
                        wallet,
                        "convert_failed",
                        f"Binance convert/withdraw prep failed: {exc.client_message}",
                        extra={"code": exc.code},
                    )
                if funded.get("ok"):
                    logger.info(
                        "binance_topup_shrunk_to_fit shortfall=%s net=%s gross=%s spot=%s",
                        shortfall,
                        net,
                        gross,
                        spot_free,
                    )

        if not funded.get("ok"):
            msg = _underfunded_message(
                net=net,
                gross=gross,
                fee=fee,
                fragment_usdt=usdt,
                threshold=threshold,
                funded=funded,
            )
            return _fail(
                wallet,
                "binance_underfunded",
                msg,
                extra={"free": str(funded.get("usdt") or "0"), "need": str(gross)},
            )

        order_id = f"sp{int(timezone.now().timestamp())}{secrets.token_hex(2)}"[:32]
        result = binance_client.withdraw_usdt_ton(
            address=address,
            amount=gross,
            withdraw_order_id=order_id,
        )
        withdraw_id = (result.get("id") or order_id).strip()
        _set_status(
            wallet,
            f"Submitted {gross} USDT to receive {net} (fee {fee}); Fragment had {usdt}",
            binance_pending_withdraw_id=order_id,
            binance_last_withdraw_id=withdraw_id or order_id,
            binance_pending_amount=net,
            binance_last_topup_at=timezone.now(),
        )
        convert_note = ""
        convert_ok = [
            f"{s.get('asset')}→USDT"
            for s in (funded.get("steps") or [])
            if isinstance(s, dict) and s.get("ok") and s.get("asset")
        ]
        if convert_ok:
            convert_note = f"\nConverted: {', '.join(convert_ok)}"
        _alert(
            "💸 Binance USDT top-up submitted\n"
            f"Will arrive on TON: {net} USDT\n"
            f"Binance withdraw: {gross} USDT (fee {fee})\n"
            f"Fragment USDT was: {usdt} (threshold {threshold})\n"
            f"To: {address[:8]}…{address[-6:] if len(address) > 14 else address}"
            f"{convert_note}"
        )
        logger.info(
            "binance_usdt_topup_submitted net=%s gross=%s fee=%s fragment_usdt=%s order=%s",
            net,
            gross,
            fee,
            usdt,
            order_id,
        )
        return {
            "ok": True,
            "reason": "submitted",
            "amount": str(net),
            "gross": str(gross),
            "fee": str(fee),
            "withdraw_order_id": order_id,
            "withdraw_id": withdraw_id,
            "fragment_usdt": str(usdt),
        }
    except ClientError as exc:
        return _fail(wallet, "error", exc.client_message, extra={"code": exc.code})
    except Exception as exc:  # noqa: BLE001
        logger.exception("binance_usdt_topup_crashed")
        return _fail(wallet, "crash", str(exc)[:STATUS_MAX])
    finally:
        cache.delete(LOCK_KEY)
