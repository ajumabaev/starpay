import asyncio
import logging
import openpyxl
from io import BytesIO
from datetime import datetime, timedelta
from typing import List, Dict, Optional

from telethon import events
from telethon.tl.functions.messages import GetBotCallbackAnswerRequest
from telethon.tl.types import ReplyInlineMarkup
from telethon.errors import RPCError, FloodWaitError

from django.utils import timezone

from apps.automation.telegram.singleton import get_client
from apps.automation.telegram.runner import run_coro_on_shared_loop
from apps.automation.telegram.payment_parser import PAYMENT_BOT_ID

logger = logging.getLogger(__name__)

# ── Configuration ─────────────────────────────────────────────────────────
# Use the same bot as the payment monitor
# PAYMENT_BOT_ID is 856254490 (likely @HUMOcardbot)
BOT_PEER = PAYMENT_BOT_ID
TIMEOUT = 30

FETCH_COOLDOWN = timedelta(seconds=30)
CACHE_TTL = timedelta(seconds=15)

# ── Internal Cache State (managed on the shared loop) ──────────────────────
_cache_registry_lock = asyncio.Lock()
_cache_registry: Dict[str, Dict] = {}


def _get_cache_entry(card_number: str, year: int, month: int) -> Dict:
    """Return a per-card-per-month cache dictionary, creating it lazily if needed."""
    key = f"{card_number}_{year}_{month:02d}"
    if key not in _cache_registry:
        _cache_registry[key] = {
            "lock": asyncio.Lock(),
            "event": asyncio.Event(),
            "rows": None,
            "fetched_at": None,
            "fetch_start": None,
            "fetch_in_progress": False,
        }
        _cache_registry[key]["event"].set()
    return _cache_registry[key]


# ── Exceptions ────────────────────────────────────────────────────────────
class PaymentCheckError(Exception):
    """Base error for all payment check failures."""

class BotTimeoutError(PaymentCheckError):
    """Bot did not respond in time."""

class BotFlowError(PaymentCheckError):
    """Unexpected bot response or flow broken."""

class XlsxParseError(PaymentCheckError):
    """Could not parse the xlsx file."""


# ── Helpers ───────────────────────────────────────────────────────────────
def has_inline_buttons(message) -> bool:
    return isinstance(getattr(message, "reply_markup", None), ReplyInlineMarkup)


def make_future_handler(client, bot_id: int, predicate):
    loop = asyncio.get_running_loop()
    future: asyncio.Future = loop.create_future()

    async def handler(event):
        try:
            if not future.done() and predicate(event.message):
                future.set_result(event.message)
        except Exception:
            pass

    client.on(events.NewMessage(from_users=bot_id))(handler)
    client.on(events.MessageEdited(from_users=bot_id))(handler)

    def remove():
        client.remove_event_handler(handler, events.NewMessage(from_users=bot_id))
        client.remove_event_handler(handler, events.MessageEdited(from_users=bot_id))

    return future, remove


async def await_response(future, remove_fn, label: str):
    try:
        return await asyncio.wait_for(future, timeout=TIMEOUT)
    except asyncio.TimeoutError:
        raise BotTimeoutError(f"Timed out waiting for: {label}")
    except Exception as e:
        raise BotFlowError(f"Unexpected error waiting for {label}: {e}") from e
    finally:
        remove_fn()


async def send_callback(client, bot, msg_id: int, data: str):
    try:
        return await client(GetBotCallbackAnswerRequest(
            peer=bot,
            msg_id=msg_id,
            data=data.encode(),
        ))
    except FloodWaitError as e:
        raise BotFlowError(f"Telegram flood wait: retry after {e.seconds}s") from e
    except RPCError as e:
        raise BotFlowError(f"Callback RPC failed (msg_id={msg_id}): {e}") from e


# ── xlsx parsing ──────────────────────────────────────────────────────────
def parse_xlsx(data: bytes) -> List[Dict]:
    try:
        wb = openpyxl.load_workbook(BytesIO(data), data_only=True)
        ws = wb.active
        headers = [cell.value for cell in ws[1]]
    except Exception as e:
        raise XlsxParseError(f"Failed to open xlsx: {e}") from e

    try:
        idx_amount = headers.index("Сумма")
        idx_time = headers.index("Время")
        idx_type = headers.index("Тип операции")
    except ValueError as e:
        raise XlsxParseError(f"Missing expected column: {e}") from e

    rows = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row or all(v is None for v in row):
            continue
        try:
            operation_type = row[idx_type] or ""
            if "Зачисление" not in operation_type and "Пополнение" not in operation_type:
                continue
            # "Время" is in European format "31.12.2024 23:59:59"
            dt_str = str(row[idx_time])
            dt = datetime.strptime(dt_str, "%d.%m.%Y %H:%M:%S")
            rows.append({"amount": int(row[idx_amount]), "time": dt})
        except Exception:
            continue

    return rows


# ── Telegram fetch ────────────────────────────────────────────────────────
async def _fetch_xlsx_from_telegram(card_number: str, year: int, month: int) -> bytes:
    from apps.automation.models import TelegramAccount
    from asgiref.sync import sync_to_async
    
    account = await sync_to_async(
        lambda: TelegramAccount.objects.filter(
            is_active=True, 
            is_authorized=True,
            can_monitor_payments=True
        ).first(),
        thread_sensitive=False
    )()
    if not account:
        raise PaymentCheckError("No active Telegram account with payment monitoring permissions found.")

    try:
        client = await get_client(
            account.id,
            account.session_file_path,
            account.api_id,
            account.api_hash
        )
    except Exception as e:
        raise PaymentCheckError(f"Failed to get Telegram client: {e}") from e

    try:
        try:
            # Try to get entity by ID (fastest if cached)
            bot = await client.get_entity(BOT_PEER)
        except (ValueError, RPCError):
            try:
                # Fallback to resolving by common username if ID fails
                # HUMOcardbot is known to be the payment notification bot
                bot = await client.get_entity("HUMOcardbot")
            except Exception as e:
                raise BotFlowError(f"Could not resolve Humo bot (ID: {BOT_PEER}): {e}") from e

        card_number = str(card_number).replace(" ", "")

        f1, rm1 = make_future_handler(client, bot.id, has_inline_buttons)
        await client.send_message(bot, "📊 Мониторинг")
        menu_msg = await await_response(f1, rm1, "initial menu")

        f2, rm2 = make_future_handler(client, bot.id, has_inline_buttons)
        await send_callback(client, bot, menu_msg.id, f"c=showCardMonitoring&cn={card_number}")
        card_msg = await await_response(f2, rm2, "card monitoring menu")

        f3, rm3 = make_future_handler(client, bot.id, has_inline_buttons)
        await send_callback(client, bot, card_msg.id, f"c=changeMonitoringMonth&cn={card_number}&export=1")
        export_msg = await await_response(f3, rm3, "export menu")

        f4, rm4 = make_future_handler(client, bot.id, lambda m: bool(m.file))
        await send_callback(client, bot, export_msg.id, f"c=export&cn={card_number}&m={year}-{month:02d}")
        file_msg = await await_response(f4, rm4, "xlsx file")

        try:
            buffer = BytesIO()
            await client.download_media(file_msg, file=buffer)
            return buffer.getvalue()
        except Exception as e:
            raise BotFlowError(f"Failed to download xlsx: {e}") from e

    except Exception as e:
        logger.error(f"Checker: Telegram fetch failed for card {card_number[-4:]} ({year}-{month:02d}): {e}")
        raise


# ── Cache layer ───────────────────────────────────────────────────────────
async def get_transactions(card_number: str, year: int, month: int, force: bool = False) -> List[Dict]:
    """
    Returns fresh or cached transaction list for a specific card and month.
    """
    async with _cache_registry_lock:
        cache = _get_cache_entry(card_number, year, month)

    while True:
        async with cache["lock"]:
            now = datetime.now()

            # 1. Cache valid
            cache_valid = (
                cache["rows"] is not None
                and cache["fetched_at"] is not None
                and (now - cache["fetched_at"]) < CACHE_TTL
            )
            if cache_valid and not force:
                return cache["rows"]

            # 2. Fetch running
            if cache["fetch_in_progress"]:
                event = cache["event"]
            
            # 3. Cooldown
            elif cache["fetch_start"] is not None and (now - cache["fetch_start"]) < FETCH_COOLDOWN:
                if cache["rows"] is not None:
                    return cache["rows"]
                return []

            # 4. We fetch
            else:
                cache["fetch_in_progress"] = True
                cache["fetch_start"] = now
                cache["event"].clear()
                break

        await cache["event"].wait()

    try:
        raw = await _fetch_xlsx_from_telegram(card_number, year, month)
        rows = parse_xlsx(raw)

        async with cache["lock"]:
            cache["rows"] = rows
            cache["fetched_at"] = datetime.now()

        return rows
    except Exception as e:
        logger.error(f"Checker: Error during get_transactions for {card_number} ({year}-{month:02d}): {e}")
        return cache["rows"] or []
    finally:
        async with cache["lock"]:
            cache["fetch_in_progress"] = False
        cache["event"].set()


# ── Integrated Logic ──────────────────────────────────────────────────────
def _prepare_tx_matching_data(tx_list: List) -> List[Dict]:
    """
    Extract all necessary data from Transaction models into simple dicts.
    MUST be called from a sync context (e.g. inside sync_to_async).
    """
    data = []
    for tx in tx_list:
        # Resolve all lazy properties and relations while in sync-land
        data.append({
            "id": tx.id,
            "amount_to_pay": int(tx.amount_to_pay),
            "start_time": (tx.order.created_at if tx.order else tx.created_at).astimezone().replace(tzinfo=None),
            "end_time": (tx.order.expires_at if tx.order and tx.order.expires_at else timezone.now()).astimezone().replace(tzinfo=None),
        })
    return data


def _match_transactions_to_rows(tx_prepared_data: List[Dict], rows: List[Dict]) -> List[int]:
    """
    Pure logic matching: compares prepared data with XLSX rows.
    Returns list of transaction IDs that were matched.
    """
    matched_ids = []
    for tx in tx_prepared_data:
        for row in rows:
            if row["amount"] == tx["amount_to_pay"] and tx["start_time"] <= row["time"] <= tx["end_time"]:
                matched_ids.append(tx["id"])
                break
    return matched_ids


async def process_pending_payments():
    """
    Group pending transactions by card and month, and check them against their reports.
    """
    from apps.wallet.models import Transaction
    from apps.wallet.constants import TransactionStatus
    from asgiref.sync import sync_to_async

    # 1. Fetch all pending transactions and prepare them for matching
    def get_and_prepare_pending():
        txs = list(Transaction.objects.filter(
            status=TransactionStatus.PENDING,
            card__isnull=False
        ).select_related('order__lines', 'card').order_by('created_at'))
        
        if not txs:
            return [], {}
            
        # Prepare matching groups
        by_context = {}
        for tx in txs:
            num = str(tx.card.number).replace(" ", "")
            start_at = (tx.order.created_at if tx.order else tx.created_at).astimezone()
            stop_at = (tx.order.expires_at if tx.order and tx.order.expires_at else timezone.now()).astimezone()
            
            periods = []
            curr_y, curr_m = start_at.year, start_at.month
            while True:
                periods.append((curr_y, curr_m))
                if (curr_y, curr_m) == (stop_at.year, stop_at.month): break
                curr_m += 1
                if curr_m > 12: curr_m = 1; curr_y += 1
                if (curr_y > stop_at.year) or (curr_y == stop_at.year and curr_m > stop_at.month): break
            
            # Prepare the tx data once (pre-calculating properties in sync context)
            prepared = _prepare_tx_matching_data([tx])[0]
            
            for y, m in periods:
                key = (num, y, m)
                if key not in by_context: by_context[key] = []
                by_context[key].append(prepared)
        
        return txs, by_context

    _, by_context = await sync_to_async(get_and_prepare_pending, thread_sensitive=False)()
    if not by_context:
        return

    confirmed_count = 0
    # 2. Process each card/month group
    for (card_number, year, month), tx_prepared_list in by_context.items():
        try:
            rows = await get_transactions(card_number, year, month)
            if not rows:
                continue

            # 3. Match prepared data against XLSX rows (pure logic)
            matched_ids = _match_transactions_to_rows(tx_prepared_list, rows)
            
            for tx_id in matched_ids:
                # 4. Confirm matched transactions (sync bridge)
                def confirm_one(tid):
                    try:
                        tx = Transaction.objects.get(id=tid)
                        return tx.confirm_order_payment()
                    except Exception:
                        return False

                res = await sync_to_async(confirm_one, thread_sensitive=False)(tx_id)
                if res:
                    confirmed_count += 1
                    logger.info(f"Checker: Confirmed payment for tx {tx_id} on card {card_number[-4:]}")

        except Exception:
            logger.exception(f"Checker: Batch error for {card_number} ({year}-{month:02d})")
            continue

    if confirmed_count:
        logger.info(f"Checker: Total batch confirmed {confirmed_count} payments across all cards/periods.")


def run_checker():
    """Entry point for the scheduler (runs on shared loop)."""
    return run_coro_on_shared_loop(process_pending_payments())
