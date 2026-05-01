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
import socket
from django.conf import settings
from telethon import TelegramClient

logger = logging.getLogger(__name__)

# Registry: account_id -> TelegramClient
_clients: dict[int, TelegramClient] = {}

# We use both a threading lock and an asyncio lock.
# The threading lock protects the registry dictionaries themselves.
# The asyncio lock ensures that concurrent coroutines on the SAME loop
# (the shared_loop) serialize their connection attempts.
_async_locks: dict[int, asyncio.Lock] = {}
_locks: dict[int, threading.RLock] = {}
_registry_lock = threading.Lock()   # guards _locks and _async_locks dict creation


def get_account_locks(account_id: int) -> tuple[threading.RLock, asyncio.Lock]:
    """Return per-account locks, creating them lazily. Public version of internal locks."""
    with _registry_lock:
        if account_id not in _locks:
            _locks[account_id] = threading.RLock()
        if account_id not in _async_locks:
            _async_locks[account_id] = asyncio.Lock()
        return _locks[account_id], _async_locks[account_id]


async def get_client(
    account_id: int,
    session_path: str,
    api_id: str,
    api_hash: str,
) -> TelegramClient:
    """
    Return an already-connected TelegramClient for *account_id*, or
    create and connect a new one. 
    
    NOTE: Callers are now responsible for acquiring the account lock
    (accessible via get_account_locks) before calling this function to 
    ensure serialised access to the session file on the shared loop.
    """
    # 1. Existing check
    existing = _clients.get(account_id)
    if existing is not None and existing.is_connected():
        logger.debug("singleton: returning existing connected client for account %d", account_id)
        return existing

    # Disconnect stale client if present
    if existing is not None:
        try:
            logger.info(f"singleton: disconnecting stale client for account {account_id}...")
            await asyncio.wait_for(existing.disconnect(), timeout=10)
        except asyncio.TimeoutError:
            logger.warning(f"singleton: disconnection timed out for account {account_id}")
        except Exception:
            pass
        _clients.pop(account_id, None)

    try:
        # api_id may arrive as a localized error string if decryption failed
        val = str(api_id)
        if "🔒" in val:
            logger.error("singleton: cannot connect for account %d because Vault is LOCKED or decryption failed: %s", account_id, val)
            raise ValueError(f"Vault error: {val}")

        api_id_int = int(val)
        
        # Get the current loop to pass to TelegramClient explicitly
        loop = asyncio.get_event_loop()
        
        # Support proxy for restricted environments (like Uzbekistan)
        proxy = None
        proxy_url = getattr(settings, 'FRAGMENT_PROXY', None)
        if proxy_url:
            from urllib.parse import urlparse
            try:
                parsed = urlparse(proxy_url)
                # Telethon expects (proxy_type, addr, port, rdns, user, password)
                import socks
                ptype = socks.SOCKS5 if parsed.scheme.lower() == 'socks5' else socks.HTTP
                proxy = (ptype, parsed.hostname, parsed.port, True, parsed.username, parsed.password)
                logger.info("singleton: using proxy for account %d", account_id)
            except Exception as e:
                logger.warning("singleton: failed to parse FRAGMENT_PROXY: %s", e)

        client = TelegramClient(
            session_path,
            api_id_int,
            str(api_hash),
            proxy=proxy,
            connection_retries=3,
            retry_delay=2,
            timeout=15,
            loop=loop
        )
    except (ValueError, TypeError) as e:
        logger.error("singleton: invalid api_id for account %d. Value: %s", account_id, api_id)
        raise
    
    logger.info(f"singleton: connecting to Telegram for account {account_id}...")
    try:
        await asyncio.wait_for(client.connect(), timeout=30)
        
        # Check if authorized to provide better logs
        if not await asyncio.wait_for(client.is_user_authorized(), timeout=10):
            logger.info(f"singleton: client connected but NOT authorized for account {account_id}")
        else:
            logger.info(f"singleton: client connected and authorized for account {account_id}")
            
        _clients[account_id] = client
        return client
    except asyncio.TimeoutError:
        logger.error(f"singleton: connection timed out for account {account_id}")
        raise
    except Exception as e:
        logger.exception(f"singleton: connection failed for account {account_id}")
        raise


async def release_client(account_id: int) -> None:
    """
    Disconnect and remove the client for *account_id* from the registry.
    Call this when an account is deactivated / deleted.
    
    NOTE: Callers are now responsible for acquiring the account lock
    before calling this to ensure consistency.
    """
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
