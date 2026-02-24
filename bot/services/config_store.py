from sqlalchemy.ext.asyncio import AsyncSession
from bot.database.core import async_session_factory
from bot.database.models import AppConfig
from sqlalchemy import select
from bot.services.crypto_store import encrypt_value, decrypt_value

_SENSITIVE_KEYS = {
    "FRAGMENT_HASH",
    "FRAGMENT_STEL_SSID",
    "FRAGMENT_STEL_TOKEN",
    "FRAGMENT_STEL_DT",
    "FRAGMENT_STEL_TON_TOKEN",
    "HUMO_SESSION_STRING",
}

_CACHE = {}


async def get_config_value(key: str, session: AsyncSession | None = None) -> str | None:
    if key in _CACHE and not session:
        return _CACHE[key]

    if session:
        result = await session.execute(select(AppConfig).where(AppConfig.key == key))
        row = result.scalars().first()
        if not row:
            return None
        value = row.value
        if key in _SENSITIVE_KEYS:
            return decrypt_value(value)
        _CACHE[key] = value
        return value

    async with async_session_factory() as session:
        result = await session.execute(select(AppConfig).where(AppConfig.key == key))
        row = result.scalars().first()
        if not row:
            return None
        value = row.value
        if key in _SENSITIVE_KEYS:
            return decrypt_value(value)
        _CACHE[key] = value
        return value


async def set_config_value(key: str, value: str, session: AsyncSession | None = None):
    if key not in _SENSITIVE_KEYS:
        _CACHE[key] = value
    if session:
        stored = value
        if key in _SENSITIVE_KEYS and value is not None:
            stored = "enc:" + encrypt_value(value)
        existing = (await session.execute(select(AppConfig).where(AppConfig.key == key))).scalars().first()
        if existing:
            existing.value = stored
        else:
            session.add(AppConfig(key=key, value=stored))
        await session.commit()
        return

    async with async_session_factory() as session:
        stored = value
        if key in _SENSITIVE_KEYS and value is not None:
            stored = "enc:" + encrypt_value(value)
        existing = (await session.execute(select(AppConfig).where(AppConfig.key == key))).scalars().first()
        if existing:
            existing.value = stored
        else:
            session.add(AppConfig(key=key, value=stored))
        await session.commit()
