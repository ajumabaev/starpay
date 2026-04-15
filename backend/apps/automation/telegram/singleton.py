"""
Telethon singleton client registry.

Keeps one connected TelegramClient per account ID so that
check_session / rotate_sessions never re-create a connection
on every call — reducing latency and FloodWait risk.

Thread-safety note
------------------
check_session() and rotate_sessions() call this module via
asgiref.async_to_sync(), which spawns each coroutine in its own
OS thread with its own event loop.  asyncio.Lock objects are bound
to a specific event loop and are therefore invisible across threads,
so they cannot protect the shared _clients dict in this scenario.

All guards here therefore use threading.RLock / threading.Lock, which
are safe to acquire from any thread regardless of event loop identity.

CRITICAL: Since TelegramClient is bound to the loop where it connected,
all calls to this module MUST happen on the shared loop provided by 
`apps.automation.telegram.runner.get_shared_loop()`. 
Use `run_coro_on_shared_loop()` for sync-to-async bridging.
"""
import asyncio
import logging
import threading
from typing import Optional

from telethon import TelegramClient

logger = logging.getLogger(__name__)

# Registry: account_id -> TelegramClient
_clients: dict[int, TelegramClient] = {}

# One threading.RLock per account so that concurrent threads for
# different accounts never block each other, while concurrent threads
# for the *same* account serialize around connect().
_locks: dict[int, threading.RLock] = {}
_registry_lock = threading.Lock()   # guards _locks dict creation


def _get_lock(account_id: int) -> threading.RLock:
    """Return a per-account threading.RLock, creating it lazily."""
    # Fast path — no need to take the registry lock if it already exists.
    lock = _locks.get(account_id)
    if lock is not None:
        return lock
    with _registry_lock:
        # Re-check inside the critical section (double-checked locking).
        if account_id not in _locks:
            _locks[account_id] = threading.RLock()
        return _locks[account_id]


async def get_client(
    account_id: int,
    session_path: str,
    api_id: str,
    api_hash: str,
) -> TelegramClient:
    """
    Return an already-connected TelegramClient for *account_id*, or
    create and connect a new one if none exists or the current one is
    disconnected.

    Safe to call from multiple threads via async_to_sync() because the
    per-account guard is a threading.RLock, not an asyncio.Lock.
    """
    lock = _get_lock(account_id)

    # Blocking acquire — safe inside async_to_sync worker threads.
    logger.debug("singleton: acquiring lock for account %d", account_id)
    with lock:
        logger.debug("singleton: lock acquired for account %d", account_id)
        existing = _clients.get(account_id)
        if existing is not None and existing.is_connected():
            logger.debug("singleton: returning existing connected client for account %d", account_id)
            return existing

        # Disconnect stale client if present
        if existing is not None:
            try:
                await existing.disconnect()
            except Exception:
                pass
            _clients.pop(account_id, None)
            logger.debug("singleton: reconnecting client for account %d", account_id)

        logger.debug("singleton: creating new TelegramClient for account %d", account_id)
        try:
            # api_id may arrive as a localized error string if decryption failed
            val = str(api_id)
            if "🔒" in val:
                logger.error("singleton: cannot connect for account %d because Vault is LOCKED or decryption failed: %s", account_id, val)
                raise ValueError(f"Vault error: {val}")

            api_id_int = int(val)
            client = TelegramClient(
                session_path,
                api_id_int,
                str(api_hash),
                connection_retries=5,
                retry_delay=5,
            )
        except (ValueError, TypeError) as e:
            logger.error("singleton: invalid api_id for account %d. Ensure the Vault is unlocked with the correct password. Value received: %s", account_id, api_id)
            raise
        logger.debug("singleton: connecting to Telegram for account %d...", account_id)
        await client.connect()
        _clients[account_id] = client
        logger.debug("singleton: new client connected for account %d", account_id)
        return client


async def release_client(account_id: int) -> None:
    """
    Disconnect and remove the client for *account_id* from the registry.
    Call this when an account is deactivated / deleted.
    """
    lock = _get_lock(account_id)
    logger.debug("singleton: releasing client - acquiring lock for account %d", account_id)
    with lock:
        client = _clients.pop(account_id, None)
        if client is not None:
            try:
                logger.debug("singleton: disconnecting client for account %d", account_id)
                await client.disconnect()
                logger.debug("singleton: client disconnected and removed for account %d", account_id)
            except Exception:
                logger.debug("singleton: error disconnecting client for account %d", account_id)
        else:
            logger.debug("singleton: no client found to release for account %d", account_id)


async def release_all_clients() -> None:
    """Disconnect all managed clients. Call on process shutdown."""
    with _registry_lock:
        ids = list(_clients.keys())
    for account_id in ids:
        await release_client(account_id)
