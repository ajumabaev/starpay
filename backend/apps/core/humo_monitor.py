"""Telethon listener for HUMO card payment notifications (premium-service pattern)."""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone as dt_timezone

from asgiref.sync import sync_to_async
from django.db import OperationalError, ProgrammingError
from django.utils import timezone

from .payment_parser import (
    PAYMENT_BOT_ID,
    PAYMENT_BOT_USERNAME,
    UZCARD_BOT_USERNAME,
    match_payment_to_order,
    monitor_event_source,
    parse_monitor_payment_message,
    payment_monitor_brand,
)
from .services import get_account
from .telethon_auth import build_telegram_client, exclusive_session_lock, session_yield_requested

logger = logging.getLogger(__name__)

# Cap how far back we scan on cold start when there are no pending payments.
BACKFILL_FALLBACK = timedelta(hours=6)
# How often to re-log the same waiting reason (avoids spam while admin is unfinished).
WAIT_LOG_INTERVAL = 300


def _oldest_pending_scan_start() -> datetime | None:
    """Earliest pending payment / order create time — scraper starts from here."""
    from django.db.models import Q

    from .models import BuyOrder, CryptoOperation, Payment

    pay_start = (
        Payment.objects.filter(
            status=Payment.STATUS_PENDING,
            provider=Payment.PROVIDER_CARD_TG,
        )
        .filter(
            Q(order__status=BuyOrder.STATUS_PENDING_PAYMENT)
            | Q(
                crypto_operation__op_type=CryptoOperation.OP_BALANCE_TOPUP,
                crypto_operation__status=CryptoOperation.STATUS_PENDING,
            )
            | Q(subscription_order__isnull=False, subscription_order__status="pending_payment")
        )
        .order_by("created_at")
        .values_list("created_at", flat=True)
        .first()
    )
    order_start = (
        BuyOrder.objects.filter(status=BuyOrder.STATUS_PENDING_PAYMENT)
        .order_by("created_at")
        .values_list("created_at", flat=True)
        .first()
    )
    candidates = [t for t in (pay_start, order_start) if t is not None]
    if not candidates:
        return timezone.now() - BACKFILL_FALLBACK
    return min(candidates)


def _aware(dt: datetime) -> datetime:
    if timezone.is_aware(dt):
        return dt
    return timezone.make_aware(dt, dt_timezone.utc)


async def _process_message_text(*, text: str, message_id: int, brand: str) -> bool:
    if not text:
        return False
    parsed = parse_monitor_payment_message(text, brand=brand)
    if not parsed:
        return False
    matched = await sync_to_async(match_payment_to_order)(
        parsed["amount"],
        parsed["card_last4"],
        raw_text=text,
        telegram_message_id=int(message_id),
        source=monitor_event_source(brand=brand),
    )
    logger.info(
        "card_message brand=%s amount=%s last4=%s matched=%s msg_id=%s",
        brand,
        parsed["amount"],
        parsed["card_last4"],
        matched,
        message_id,
    )
    return bool(matched)


async def _resolve_payment_bot(client, brand: str):
    """Resolve the selected bank bot. Auth of the Telethon session is unchanged."""
    if brand == "uzcard":
        refs: tuple[str | int, ...] = (UZCARD_BOT_USERNAME,)
    else:
        refs = (PAYMENT_BOT_USERNAME, PAYMENT_BOT_ID)
    for ref in refs:
        try:
            entity = await client.get_entity(ref)
            logger.info("payment_bot_resolved brand=%s ref=%s id=%s", brand, ref, getattr(entity, "id", None))
            return entity
        except Exception:  # noqa: BLE001
            logger.debug("payment_bot_resolve_failed brand=%s ref=%s", brand, ref, exc_info=True)
    raise RuntimeError(f"Cannot resolve payment bot for brand={brand!r} refs={refs!r}")


async def _backfill_since(client, bot_entity, *, since: datetime, brand: str) -> int:
    """Scan selected bank-bot history from ``since`` (order create) up to now."""
    scanned = 0
    matched_n = 0
    since = _aware(since)
    async for message in client.iter_messages(bot_entity):
        msg_date = _aware(message.date)
        if msg_date < since:
            break
        scanned += 1
        text = message.text or ""
        if await _process_message_text(text=text, message_id=int(message.id), brand=brand):
            matched_n += 1
        if scanned >= 500:
            logger.warning("humo_backfill_cap reached=500 since=%s", since.isoformat())
            break
    logger.info(
        "humo_backfill done scanned=%s matched=%s since=%s",
        scanned,
        matched_n,
        since.isoformat(),
    )
    return scanned


async def _run_monitor(*, api_id: int, api_hash: str, session_path: str, account_id: int | None = None) -> None:
    from telethon import events

    client = build_telegram_client(
        session_path,
        api_id,
        api_hash,
        account_id=account_id,
        purpose="monitor",
        connection_retries=15,
        retry_delay=10,
    )

    brand = await sync_to_async(payment_monitor_brand)()

    async def _stop_when_disabled() -> None:
        while True:
            await asyncio.sleep(3)
            if not client.is_connected():
                return
            if not await sync_to_async(_account_monitor_enabled)():
                logger.info("humo_monitor_stopped_by_admin — disconnecting")
                await client.disconnect()
                return
            current_brand = await sync_to_async(payment_monitor_brand)()
            if current_brand != brand:
                logger.info("payment_monitor_brand_changed %s -> %s — reconnecting listener", brand, current_brand)
                await client.disconnect()
                return
            if await sync_to_async(session_yield_requested)(session_path):
                logger.info("humo_monitor_yielding_session — gift/ops need Telethon")
                await client.disconnect()
                return

    try:
        await client.start()
        bot_entity = await _resolve_payment_bot(client, brand)

        @client.on(events.NewMessage(from_users=bot_entity))
        async def handle_new_message(event):  # noqa: ANN001
            text = event.message.text or ""
            await _process_message_text(text=text, message_id=int(event.message.id), brand=brand)

        # Some bank bots edit the push after sending — reprocess is safe (dedup by msg id).
        @client.on(events.MessageEdited(from_users=bot_entity))
        async def handle_edited_message(event):  # noqa: ANN001
            text = event.message.text or ""
            await _process_message_text(text=text, message_id=int(event.message.id), brand=brand)

        logger.info(
            "payment monitor started brand=%s bot_id=%s",
            brand,
            getattr(bot_entity, "id", PAYMENT_BOT_ID),
        )

        since = await sync_to_async(_oldest_pending_scan_start)()
        if since:
            logger.info("payment backfill brand=%s from %s (pending order create / payment)", brand, since.isoformat())
            try:
                await _backfill_since(client, bot_entity, since=since, brand=brand)
            except Exception:  # noqa: BLE001
                # Live listener still useful even if history scan fails.
                logger.exception("humo_backfill_failed — continuing with live listener")

        await asyncio.gather(
            client.run_until_disconnected(),
            _stop_when_disabled(),
        )
    finally:
        try:
            await client.disconnect()
        except Exception:  # noqa: BLE001
            logger.debug("humo_monitor_disconnect_failed", exc_info=True)


def _account_monitor_enabled() -> bool:
    try:
        account = get_account()
    except (ProgrammingError, OperationalError):
        return False
    return bool(account and account.monitor_enabled)


def _monitor_precondition_problem() -> str | None:
    """Return a wait reason, or None when the listener may start."""
    try:
        account = get_account()
    except (ProgrammingError, OperationalError):
        return "database not ready — waiting for migrations"
    if not account:
        return "no Telethon account — create Account in admin"
    if not account.monitor_enabled:
        return "monitor disabled — enable in admin (Account → Start monitor)"
    if not account.has_credentials():
        return "Telethon account incomplete — set phone / api_id / api_hash in admin"
    if not account.is_authorized:
        return "Telethon account not authorized — open Account in admin and run Auth"
    if not account.resolved_session_path():
        return "Telethon session path missing"
    return None


def run_humo_monitor(*, wait: bool = False) -> None:
    """Run the listener. ``wait=True`` (compose service) never exits: it waits until
    admin enables the monitor + Telethon auth, and restarts after crashes/disconnects."""

    last_problem: str | None = None
    last_log_at = 0.0

    while True:
        problem = _monitor_precondition_problem()
        if problem:
            if not wait:
                raise SystemExit(problem)
            now = time.monotonic()
            if problem != last_problem or (now - last_log_at) >= WAIT_LOG_INTERVAL:
                # Disabled is expected idle — info. Everything else is actionable.
                log = logger.info if "monitor disabled" in problem else logger.warning
                log("humo_monitor_waiting: %s", problem)
                last_problem = problem
                last_log_at = now
                if "monitor disabled" not in problem:
                    try:
                        from .ops_alerts import enqueue_ops_loss_alert

                        enqueue_ops_loss_alert(
                            kind="humo_monitor_waiting",
                            text=(
                                "🏦 HUMO card monitor is not running\n"
                                f"Reason: {problem}\n"
                                "Clients paying by card will wait until TTL — risk of unmatched "
                                "transfers. Fix monitor account / auth / enable in admin."
                            ),
                            ttl_sec=30 * 60,
                        )
                    except Exception:  # noqa: BLE001
                        logger.exception("humo_monitor_waiting_ops_alert_failed")
            time.sleep(15 if "monitor disabled" in problem else 30)
            continue

        last_problem = None
        account = get_account()
        session_path = account.resolved_session_path()
        try:
            # Hold exclusive lock for the whole live session so admin auth/check
            # cannot open a second SQLite connection and crash us with "database is locked".
            with exclusive_session_lock(session_path, timeout=60.0):
                asyncio.run(
                    _run_monitor(
                        api_id=int(account.api_id.strip()),
                        api_hash=account.api_hash.strip(),
                        session_path=session_path,
                        account_id=int(account.pk),
                    )
                )
            if not wait:
                return
            logger.warning("humo_monitor_disconnected — restarting in 10s")
            try:
                from .ops_alerts import enqueue_ops_loss_alert

                enqueue_ops_loss_alert(
                    kind="humo_monitor_disconnected",
                    text=(
                        "🏦 HUMO card monitor disconnected — restarting\n"
                        "Card payments may pause briefly. If this repeats, check Telethon session."
                    ),
                    ttl_sec=30 * 60,
                )
            except Exception:  # noqa: BLE001
                logger.exception("humo_monitor_disconnect_ops_alert_failed")
            time.sleep(10)
        except TimeoutError:
            if not wait:
                raise
            logger.warning("humo_monitor_session_busy — another process holds the session; retry in 20s")
            try:
                from .ops_alerts import enqueue_ops_loss_alert

                enqueue_ops_loss_alert(
                    kind="humo_monitor_session_busy",
                    text=(
                        "🏦 HUMO monitor session busy\n"
                        "Another process holds the Telethon session (gift/custody/auth). "
                        "Card matching is paused until the lock is free."
                    ),
                    ttl_sec=30 * 60,
                )
            except Exception:  # noqa: BLE001
                logger.exception("humo_monitor_busy_ops_alert_failed")
            time.sleep(20)
        except (KeyboardInterrupt, SystemExit):
            raise
        except Exception:  # noqa: BLE001
            if not wait:
                raise
            logger.exception("humo_monitor_crashed — restarting in 15s")
            try:
                from .ops_alerts import enqueue_ops_loss_alert

                enqueue_ops_loss_alert(
                    kind="humo_monitor_crashed",
                    text=(
                        "🏦 HUMO card monitor crashed — restarting\n"
                        "Check monitor logs. Clients paying by card may hit unmatched transfers."
                    ),
                    ttl_sec=15 * 60,
                )
            except Exception:  # noqa: BLE001
                logger.exception("humo_monitor_crash_ops_alert_failed")
            time.sleep(15)
