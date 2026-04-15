import asyncio
import threading
import logging
import concurrent.futures
from asgiref.sync import async_to_sync, sync_to_async
from telethon import events
from django.conf import settings
from apps.automation.telegram.singleton import get_client
from apps.automation.telegram.payment_parser import parse_payment_message, match_payment_to_order, PAYMENT_BOT_ID

logger = logging.getLogger(__name__)

_shared_loop = None
_shared_thread = None
_running_tasks = {}

def _start_background_loop(loop):
    asyncio.set_event_loop(loop)
    loop.run_forever()

def get_shared_loop():
    global _shared_loop, _shared_thread
    if _shared_loop is None or not _shared_loop.is_running():
        _shared_loop = asyncio.new_event_loop()
        _shared_thread = threading.Thread(target=_start_background_loop, args=(_shared_loop,), daemon=True, name="TelegramSharedLoopThread")
        _shared_thread.start()
    return _shared_loop

def run_coro_on_shared_loop(coro):
    """
    Execute a coroutine on the centralized persistent loop and return its result.
    This provides a blocking bridge safe for use from Django sync threads.
    """
    loop = get_shared_loop()
    future = asyncio.run_coroutine_threadsafe(coro, loop)
    # Block until result is available
    return future.result(timeout=60)

async def start_monitor(account):
    client = await get_client(
        account.id,
        account.session_file_path,
        account.api_id,
        account.api_hash
    )

    @client.on(events.NewMessage(from_users=PAYMENT_BOT_ID))
    async def handler(event):
        if not event.message.text:
            return
            
        raw_text = event.message.text
        
        parsed = parse_payment_message(raw_text)
        if parsed:
            amount = parsed['amount']
            card_last4 = parsed['card_last4']
            
            # Use sync_to_async for DB operations with thread_sensitive=False
            # because we are in a non-main daemon thread
            matched = await sync_to_async(match_payment_to_order, thread_sensitive=False)(amount, card_last4)
            if matched:
                logger.info("Payment uniquely matched to order via bot message!")

    # Since get_client connects for us, we just wait until disconnected
    try:
        await client.run_until_disconnected()
    except asyncio.CancelledError:
        logger.info(f"Monitoring task cancelled for account {account.id}")
    except Exception as e:
        logger.error(f"Monitoring task error for account {account.id}: {e}")
    finally:
        _running_tasks.pop(account.id, None)

def ensure_monitor_running(account):
    """
    Ensure that a monitor task is running for the given account.
    """
    if account.id in _running_tasks:
        future = _running_tasks[account.id]
        if not future.done():
            logger.info(f"Monitoring is already active for account {account.id}")
            return
            
    loop = get_shared_loop()
    # Use run_coroutine_threadsafe to safely schedule onto the background loop
    future = asyncio.run_coroutine_threadsafe(start_monitor(account), loop)
    _running_tasks[account.id] = future
    logger.info(f"Started monitoring task for account {account.id}")

def stop_monitor(account_id):
    """Cancel the monitoring task for the given account id."""
    future = _running_tasks.get(account_id)
    if future and not future.done():
        logger.info(f"Stopping monitoring task for account {account_id}...")
        future.cancel()
        _running_tasks.pop(account_id, None)

def is_monitor_running(account_id=None):
    """
    Check if monitor is running. 
    If account_id is None, returns True if ANY monitor is running.
    """
    if account_id is not None:
        future = _running_tasks.get(account_id)
        return future is not None and not future.done()
    
    return any(not f.done() for f in _running_tasks.values())

