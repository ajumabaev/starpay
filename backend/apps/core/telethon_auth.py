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
_SESSION_LOCK_TIMEOUT_SEC = 30.0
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


def build_telegram_client(session_path: str, api_id: int, api_hash: str, **kwargs):
    from telethon import TelegramClient

    session = _tolerant_session_class()(session_path)
    return TelegramClient(session, api_id, api_hash, **kwargs)


@contextmanager
def exclusive_session_lock(session_path: str, *, blocking: bool = True, timeout: float = _SESSION_LOCK_TIMEOUT_SEC):
    """Exclusive flock around a Telethon session file (Linux/Docker)."""
    import fcntl

    lock_file = _lock_path(session_path)
    Path(lock_file).parent.mkdir(parents=True, exist_ok=True)
    fh = open(lock_file, "a+", encoding="utf-8")
    deadline = time.monotonic() + max(0.0, timeout)
    try:
        while True:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if not blocking or time.monotonic() >= deadline:
                    fh.close()
                    raise TimeoutError(f"Telethon session locked: {session_path}")
                time.sleep(0.5)
        yield fh
    finally:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            fh.close()
        except OSError:
            pass


async def _client(api_id: int, api_hash: str, session_path: str):
    client = build_telegram_client(session_path, api_id, api_hash)
    await client.connect()
    return client


def send_login_code(*, account_id: int, phone: str, api_id: str, api_hash: str, session_path: str) -> None:
    phone = (phone or "").strip()
    api_id_int = int(str(api_id).strip())
    api_hash = (api_hash or "").strip()

    async def _send():
        client = await _client(api_id_int, api_hash, session_path)
        try:
            sent = await client.send_code_request(phone)
            cache.set(_cache_key(account_id), sent.phone_code_hash, 600)
        finally:
            await client.disconnect()

    with exclusive_session_lock(session_path):
        _run(_send())


def confirm_login_code(
    *,
    account_id: int,
    phone: str,
    api_id: str,
    api_hash: str,
    session_path: str,
    code: str,
) -> None:
    phone_code_hash = cache.get(_cache_key(account_id))
    if not phone_code_hash:
        raise RuntimeError("Login code expired — request Auth again")
    phone = (phone or "").strip()
    api_id_int = int(str(api_id).strip())
    api_hash = (api_hash or "").strip()
    code = (code or "").strip()

    async def _sign():
        client = await _client(api_id_int, api_hash, session_path)
        try:
            await client.sign_in(phone, code, phone_code_hash=phone_code_hash)
        finally:
            await client.disconnect()

    with exclusive_session_lock(session_path):
        _run(_sign())
    cache.delete(_cache_key(account_id))


def confirm_login_password(
    *,
    phone: str,
    api_id: str,
    api_hash: str,
    session_path: str,
    password: str,
) -> None:
    api_id_int = int(str(api_id).strip())
    api_hash = (api_hash or "").strip()

    async def _sign():
        client = await _client(api_id_int, api_hash, session_path)
        try:
            await client.sign_in(password=password)
        finally:
            await client.disconnect()

    with exclusive_session_lock(session_path):
        _run(_sign())


def is_session_authorized(*, api_id: str, api_hash: str, session_path: str) -> bool:
    if not api_id or not api_hash or not session_path:
        return False
    if not Path(f"{session_path}.session").exists() and not Path(session_path).exists():
        # Telethon may use session_path or session_path.session
        pass

    async def _check() -> bool:
        client = await _client(int(str(api_id).strip()), (api_hash or "").strip(), session_path)
        try:
            return bool(await client.is_user_authorized())
        finally:
            await client.disconnect()

    try:
        with exclusive_session_lock(session_path, timeout=5.0):
            return bool(_run(_check()))
    except TimeoutError:
        # Monitor owns the session — treat DB flag as source of truth instead of fighting it.
        logger.warning("telethon session busy (monitor running); skipping live check")
        return True
    except Exception:  # noqa: BLE001
        logger.exception("telethon session check failed")
        return False


def logout_session(*, api_id: str, api_hash: str, session_path: str) -> None:
    async def _logout():
        client = await _client(int(str(api_id).strip()), (api_hash or "").strip(), session_path)
        try:
            if await client.is_user_authorized():
                await client.log_out()
        finally:
            await client.disconnect()

    try:
        with exclusive_session_lock(session_path, timeout=10.0):
            _run(_logout())
    except TimeoutError as exc:
        raise RuntimeError(
            "HUMO monitor is using this session — stop humo_monitor, then logout"
        ) from exc
    except Exception:  # noqa: BLE001
        logger.exception("telethon logout API failed; removing session files")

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
