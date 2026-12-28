"""Telethon session helpers for the singleton HUMO scrape Account."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

# SQLite session files cannot be safely shared by two live TelegramClients.
# humo_monitor holds an exclusive flock; admin auth/check wait briefly or fail soft.
_SESSION_LOCK_TIMEOUT_SEC = 45.0
_SQLITE_BUSY_TIMEOUT_MS = 30_000


def session_dir() -> str:
    path = str(getattr(settings, "TELETHON_SESSION_DIR", "/app/sessions") or "/app/sessions")
    Path(path).mkdir(parents=True, exist_ok=True)
    return path


def session_path_for_phone(phone: str) -> str:
    digest = hashlib.sha256((phone or "").strip().encode("utf-8")).hexdigest()[:16]
    return os.path.join(session_dir(), f"humo_{digest}")


def _cache_key(account_id: int) -> str:
    return f"telethon_auth_hash_{account_id}"


def _phone_cache_key(phone: str) -> str:
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    return f"telethon_auth_hash_phone_{digits}"


def _store_login(account_id: int, phone: str, phone_code_hash: str) -> None:
    payload = {"hash": str(phone_code_hash), "phone": phone}
    cache.set(_cache_key(account_id), payload, 600)
    if _phone_cache_key(phone).endswith("_"):
        return
    cache.set(_phone_cache_key(phone), payload, 600)


def _load_login(account_id: int, phone: str) -> tuple[str, str] | None:
    stored = cache.get(_cache_key(account_id)) or cache.get(_phone_cache_key(phone))
    if isinstance(stored, str) and stored:
        return stored, phone
    if isinstance(stored, dict) and stored.get("hash"):
        return str(stored["hash"]), str(stored.get("phone") or phone)
    return None


def _clear_login(account_id: int, phone: str) -> None:
    cache.delete(_cache_key(account_id))
    cache.delete(_phone_cache_key(phone))


def _run(coro):
    return asyncio.run(coro)


def _lock_path(session_path: str) -> str:
    return f"{session_path}.lock"


def _tolerant_session_class():
    from telethon.sessions import SQLiteSession

    class TolerantSQLiteSession(SQLiteSession):
        def _cursor(self):  # noqa: ANN202
            if self._conn is None:
                self._conn = sqlite3.connect(
                    self.filename,
                    check_same_thread=False,
                    timeout=_SQLITE_BUSY_TIMEOUT_MS / 1000.0,
                )
                try:
                    self._conn.execute("PRAGMA journal_mode=WAL")
                    self._conn.execute(f"PRAGMA busy_timeout={_SQLITE_BUSY_TIMEOUT_MS}")
                except sqlite3.Error:
                    logger.debug("telethon_session_pragma_failed", exc_info=True)
            return self._conn.cursor()

    return TolerantSQLiteSession


def build_telegram_client(
    session_path: str,
    api_id: int,
    api_hash: str,
    *,
    account_id: int | None = None,
    account=None,
    use_proxy: bool = True,
    purpose: str | None = None,
    **kwargs,
):
    """Build a TelegramClient.

    Sticky residential proxy follows ``purpose`` when set (``nft_parse`` /
    ``gift_ops`` / ``monitor``) against ``TELETHON_PROXY_ROLES`` (default:
    ``nft_parse`` only). Dual-role accounts keep gift/monitor traffic direct.
    """
    from telethon import TelegramClient

    if use_proxy and "proxy" not in kwargs:
        from .outbound_proxy import telethon_proxy_dict

        proxy = telethon_proxy_dict(account_id, account=account, purpose=purpose)
        if proxy:
            kwargs["proxy"] = proxy
            logger.info(
                "telethon_sticky_proxy account_id=%s purpose=%s port=%s host=%s",
                account_id,
                purpose or "account",
                proxy.get("port"),
                proxy.get("addr"),
            )

    session = _tolerant_session_class()(session_path)
    return TelegramClient(session, api_id, api_hash, **kwargs)


async def connect_with_proxy_fallback(client, *, rebuild_without_proxy=None):
    """Connect Telethon; on proxy transport failure, bypass and rebuild direct once."""
    had_proxy = bool(getattr(client, "_proxy", None) or getattr(client, "proxy", None))
    try:
        await client.connect()
        return client
    except Exception as exc:  # noqa: BLE001
        from .outbound_proxy import (
            force_proxy_bypass,
            is_proxy_transport_failure,
        )

        if not had_proxy or not is_proxy_transport_failure(exc) or rebuild_without_proxy is None:
            raise
        force_proxy_bypass("telethon")
        logger.warning("telethon_proxy_bypass_direct err=%s", str(exc)[:160])
        try:
            await client.disconnect()
        except Exception:  # noqa: BLE001
            pass
        direct = rebuild_without_proxy()
        await direct.connect()
        return direct


def _session_yield_key(session_path: str) -> str:
    digest = hashlib.sha256((session_path or "").encode("utf-8")).hexdigest()[:24]
    return f"telethon_session_yield_{digest}"


def request_session_yield(session_path: str, *, ttl: int = 180) -> None:
    """Ask long-lived Telethon holders (HUMO monitor) to disconnect and release the flock."""
    cache.set(_session_yield_key(session_path), "1", timeout=max(30, int(ttl)))


def clear_session_yield(session_path: str) -> None:
    cache.delete(_session_yield_key(session_path))


def session_yield_requested(session_path: str) -> bool:
    return bool(cache.get(_session_yield_key(session_path)))


@contextmanager
def exclusive_session_lock(session_path: str, *, blocking: bool = True, timeout: float = _SESSION_LOCK_TIMEOUT_SEC):
    """Exclusive flock around a Telethon session file (Linux/Docker)."""
    import fcntl

    lock_file = _lock_path(session_path)
    Path(lock_file).parent.mkdir(parents=True, exist_ok=True)
    fh = open(lock_file, "a+", encoding="utf-8")
    deadline = time.monotonic() + max(0.0, timeout)
    locked = False
    try:
        while True:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except BlockingIOError:
                if not blocking or time.monotonic() >= deadline:
                    raise TimeoutError(f"Telethon session locked: {session_path}")
                time.sleep(0.5)
        yield fh
    finally:
        # Never flock/unlock a file we already closed (that caused ValueError and
        # made Check falsely mark the session as unauthorized while monitor runs).
        if locked:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except (OSError, ValueError):
                pass
        try:
            fh.close()
        except OSError:
            pass


@contextmanager
def exclusive_session_lock_yielding(session_path: str, *, timeout: float = 120.0):
    """Yield-request then take the session lock (for gift catalog / send while monitor runs)."""
    request_session_yield(session_path, ttl=int(timeout) + 90)
    try:
        with exclusive_session_lock(session_path, blocking=True, timeout=timeout):
            yield
    finally:
        clear_session_yield(session_path)

async def _client(api_id: int, api_hash: str, session_path: str, *, account_id: int | None = None):
    client = build_telegram_client(session_path, api_id, api_hash, account_id=account_id)
    await client.connect()
    return client


def _wipe_session(session_path: str) -> None:
    base = session_path[:-8] if session_path.endswith(".session") else session_path
    for suffix in ("", ".session", ".session-journal", ".session-wal", ".session-shm"):
        try:
            os.remove(base + suffix)
        except OSError:
            pass


def send_login_code(*, account_id: int, phone: str, api_id: str, api_hash: str, session_path: str) -> bool:
    """Send a login code. Returns True when this phone is already signed in."""
    from telethon.errors import AuthRestartError

    phone = (phone or "").strip()
    api_id_int = int(str(api_id).strip())
    api_hash = (api_hash or "").strip()

    async def _send() -> bool:
        client = await _client(api_id_int, api_hash, session_path, account_id=account_id)
        try:
            if await client.is_user_authorized():
                return True
        finally:
            await client.disconnect()
        # A half-written auth key makes Telegram reject the right digits.
        _wipe_session(session_path)
        client = await _client(api_id_int, api_hash, session_path, account_id=account_id)
        try:
            last_exc: Exception | None = None
            for attempt in range(3):
                try:
                    sent = await client.send_code_request(phone)
                    client.session.save()
                    _store_login(account_id, phone, sent.phone_code_hash)
                    return False
                except AuthRestartError as exc:
                    last_exc = exc
                    logger.warning("telethon AuthRestartError on send_code (attempt %s)", attempt + 1)
                    await asyncio.sleep(1.5 * (attempt + 1))
            if last_exc:
                raise last_exc
            return False
        finally:
            await client.disconnect()

    # Yield-request so humo_monitor / catalog sync release the same session file.
    with exclusive_session_lock_yielding(session_path, timeout=90.0):
        return bool(_run(_send()))


def confirm_login_code(
    *,
    account_id: int,
    phone: str,
    api_id: str,
    api_hash: str,
    session_path: str,
    code: str,
) -> None:
    loaded = _load_login(account_id, phone)
    phone_code_hash = ""
    if loaded:
        phone_code_hash, phone = loaded
    phone = (phone or "").strip()
    api_id_int = int(str(api_id).strip())
    api_hash = (api_hash or "").strip()
    code = (code or "").strip()

    async def _sign():
        client = await _client(api_id_int, api_hash, session_path, account_id=account_id)
        try:
            if await client.is_user_authorized():
                return
            if not phone_code_hash:
                raise RuntimeError("Login code expired — request Auth again")
            await client.sign_in(phone, code, phone_code_hash=phone_code_hash)
            client.session.save()
        finally:
            await client.disconnect()

    with exclusive_session_lock_yielding(session_path, timeout=90.0):
        _run(_sign())
    _clear_login(account_id, phone)


def confirm_login_password(
    *,
    phone: str,
    api_id: str,
    api_hash: str,
    session_path: str,
    password: str,
    account_id: int | None = None,
) -> None:
    api_id_int = int(str(api_id).strip())
    api_hash = (api_hash or "").strip()

    async def _sign():
        client = await _client(api_id_int, api_hash, session_path, account_id=account_id)
        try:
            await client.sign_in(password=password)
        finally:
            await client.disconnect()

    with exclusive_session_lock_yielding(session_path, timeout=90.0):
        _run(_sign())


def is_session_authorized(
    *,
    api_id: str,
    api_hash: str,
    session_path: str,
    account_id: int | None = None,
) -> bool | None:
    """Live Telethon check.

    Returns:
      True — authorized
      False — definitively not authorized
      None — could not check (monitor holds lock / transient error); keep DB flag
    """
    if not api_id or not api_hash or not session_path:
        return False

    async def _check() -> bool:
        client = await _client(
            int(str(api_id).strip()),
            (api_hash or "").strip(),
            session_path,
            account_id=account_id,
        )
        try:
            return bool(await client.is_user_authorized())
        finally:
            await client.disconnect()

    try:
        with exclusive_session_lock(session_path, timeout=8.0):
            return bool(_run(_check()))
    except TimeoutError:
        # Monitor owns the session — do not fight it or flip the DB flag.
        logger.warning("telethon session busy (monitor running); skipping live check")
        return None
    except Exception:  # noqa: BLE001
        logger.exception("telethon session check failed")
        return None


def logout_session(
    *,
    api_id: str,
    api_hash: str,
    session_path: str,
    account_id: int | None = None,
    timeout: float = 6.0,
) -> bool:
    async def _logout():
        client = await _client(
            int(str(api_id).strip()),
            (api_hash or "").strip(),
            session_path,
            account_id=account_id,
        )
        try:
            if await client.is_user_authorized():
                await client.log_out()
        finally:
            await client.disconnect()

    request_session_yield(session_path, ttl=30)
    signed_out = False
    try:
        with exclusive_session_lock(session_path, timeout=timeout):
            _run(_logout())
        signed_out = True
    except TimeoutError:
        logger.warning("telegram logout skipped; monitor still holds the session")
    except Exception:  # noqa: BLE001
        logger.exception("telethon logout API failed")
    if not signed_out:
        clear_session_yield(session_path)
        return False

    for candidate in (
        session_path,
        f"{session_path}.session",
        f"{session_path}.session-journal",
        f"{session_path}.session-wal",
        f"{session_path}.session-shm",
    ):
        try:
            if os.path.exists(candidate):
                os.remove(candidate)
        except OSError:
            logger.warning("failed to remove session file %s", candidate)
    clear_session_yield(session_path)
    return True
