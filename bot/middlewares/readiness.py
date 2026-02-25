from __future__ import annotations
import time
import asyncio
from typing import Any, Callable, Awaitable
from aiogram import BaseMiddleware
from aiogram.types import Message, CallbackQuery, TelegramObject
from sqlalchemy import text as sql_text
from bot.config import config
from bot.database.core import async_session_factory
from bot.services.config_store import get_config_value
from bot.locales.texts import get_text
from bot.services.fragment import fragment_service
from bot.services.p2p import get_humo_listener
from bot.states import AdminConfigState, AdminHumoAuthState, LanguageState
from aiogram.fsm.context import FSMContext
import logging

TECHNICAL_ISSUE_MSG_KEY = "system.technical_issue"
TECHNICAL_WORK_MSG_KEY = "system.technical_work"

logger = logging.getLogger(__name__)

async def compute_readiness(redis_client, bot) -> tuple[bool, str]:
    missing: list[str] = []
    async def check_redis():
        try:
            await redis_client.ping()
        except Exception:
            return "REDIS"
        return None

    async def check_db():
        try:
            async with async_session_factory() as session:
                await session.execute(sql_text("SELECT 1"))
        except Exception:
            return "POSTGRES"
        return None

    async def check_fragment():
        try:
            frag_hash = await get_config_value("FRAGMENT_HASH")
            env_hash = config.FRAGMENT_HASH
            if not frag_hash and not env_hash:
                return "FRAGMENT_HASH"
            hc = await fragment_service.health_check()
            if not hc.get("ok"):
                return "FRAGMENT_API"
        except Exception:
            return "FRAGMENT_API"
        return None

    async def check_humo():
        try:
            card_last = await get_config_value("HUMO_CARD_LAST_DIGITS")
            if not card_last:
                card_number = await get_config_value("HUMO_CARD_NUMBER")
                if not card_number:
                    return "HUMO_CARD_NUMBER"
            session_str = await get_config_value("HUMO_SESSION_STRING")
            if not session_str:
                return "HUMO_SESSION_STRING"
            listener = get_humo_listener()
            if not listener or not getattr(listener, "_started", False):
                return "HUMO_LISTENER"
        except Exception:
            return "HUMO_CONFIG"
        return None

    results = await asyncio.gather(check_redis(), check_db(), check_fragment(), check_humo())
    missing = [r for r in results if r is not None]
    try:
        tw = await get_config_value("TECHNICAL_WORK_ENABLED")
        tech_block = str(tw).strip().lower() in ("1", "true", "yes", "on") if tw is not None else False
        if tech_block:
            missing.append("TECH_WORK")
    except Exception:
        pass
    return (len(missing) == 0, ",".join(missing) if missing else "READY")

class ReadinessMiddleware(BaseMiddleware):
    def __init__(self, redis_client, bot):
        self.redis = redis_client
        self.bot = bot
        self._cache_result: tuple[bool, str] | None = None
        self._cache_ts: float = 0.0
        self._cache_ttl_ready: float = 30.0
        self._cache_ttl_error: float = 5.0

    async def _is_ready(self) -> tuple[bool, str]:
        now = time.time()
        ttl = self._cache_ttl_ready if self._cache_result and self._cache_result[0] else self._cache_ttl_error
        if self._cache_result and now - self._cache_ts < ttl:
            return self._cache_result
        self._cache_result = await compute_readiness(self.redis, self.bot)
        self._cache_ts = now
        return self._cache_result

    def _is_admin(self, user_id: int | None) -> bool:
        try:
            return bool(user_id and user_id in config.ADMIN_IDS)
        except Exception:
            return False

    def _allowed_for_admin(self, text: str | None, callback_data: str | None) -> bool:
        allowed_cmds = ("/health", "/stats", "/balance", "/config", "/retry", "/cancel", "/commands", "/auth_userbot", "/auth", "/test")
        if text:
            t = text.strip()
            return any(t.startswith(cmd) for cmd in allowed_cmds)
        if callback_data:
            prefixes = ("balance_", "config_", "commands_", "admin_", "auth_")
            return any(callback_data.startswith(p) for p in prefixes)
        return False

    def _allowed_for_language(self, text: str | None, callback_data: str | None) -> bool:
        # Only allow language-related callbacks; do NOT whitelist /start
        if callback_data:
            cd = callback_data.strip()
            if cd.startswith("lang_") or cd.startswith("lang_page_"):
                return True
        return False

    async def _is_admin_fsm_allowed(self, data: dict[str, Any]) -> bool:
        state: FSMContext | None = data.get("state")
        if not state:
            return False
        try:
            cur = await state.get_state()
        except Exception:
            return False
        if not cur:
            return False
        allowed_states = {
            AdminConfigState.waiting_value.state,
            AdminHumoAuthState.waiting_phone.state,
            AdminHumoAuthState.waiting_code.state,
            AdminHumoAuthState.waiting_password.state,
        }
        return cur in allowed_states

    async def __call__(self,
                       handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
                       event: TelegramObject,
                       data: dict[str, Any]) -> Any:
        artificial_block = False
        try:
            tw = await get_config_value("TECHNICAL_WORK_ENABLED")
            if tw and str(tw).strip().lower() in ("1","true","yes","on"):
                artificial_block = True
        except Exception as e:
            logger.exception(f"Failed to read TECHNICAL_WORK_ENABLED flag: {e}")
        ready, reason = await self._is_ready()
        if artificial_block:
            ready = False
            reason = "TECHNICAL_WORK"
        lang = data.get("lang", "en")
        if isinstance(event, Message):
            user_id = event.from_user.id if event.from_user else None
            is_admin = self._is_admin(user_id)
            if not ready:
                data["system_ready"] = False
                data["system_reason"] = reason
                text = event.text or ""
                state: FSMContext | None = data.get("state")
                if state:
                    try:
                        cur = await state.get_state()
                        if cur == LanguageState.choose_lang.state:
                            return await handler(event, data)
                    except Exception:
                        pass
                if is_admin and (self._allowed_for_admin(text, None) or await self._is_admin_fsm_allowed(data)):
                    return await handler(event, data)
                await event.answer(
                    get_text(lang, TECHNICAL_WORK_MSG_KEY) if artificial_block else get_text(lang, TECHNICAL_ISSUE_MSG_KEY)
                )
                return
            else:
                data["system_ready"] = True
                data["system_reason"] = "READY"
        elif isinstance(event, CallbackQuery):
            user_id = event.from_user.id if event.from_user else None
            is_admin = self._is_admin(user_id)
            if not ready:
                data["system_ready"] = False
                data["system_reason"] = reason
                cd = event.data or ""
                if self._allowed_for_language(None, cd):
                    return await handler(event, data)
                state: FSMContext | None = data.get("state")
                if state:
                    try:
                        cur = await state.get_state()
                        if cur == LanguageState.choose_lang.state and (cd.startswith("lang_")):
                            return await handler(event, data)
                    except Exception:
                        pass
                if is_admin and self._allowed_for_admin(None, cd):
                    return await handler(event, data)
                if is_admin:
                    msg = get_text(lang, "system.maintenance_admin", reason=reason or get_text(lang, "system.missing_config"))
                else:
                    msg = get_text(lang, TECHNICAL_WORK_MSG_KEY) if artificial_block else get_text(lang, TECHNICAL_ISSUE_MSG_KEY)
                try:
                    await event.answer(msg, show_alert=not is_admin)
                except Exception as e:
                    logger.exception(f"Failed to send readiness callback answer: {e}")
                return
            else:
                data["system_ready"] = True
                data["system_reason"] = "READY"
        return await handler(event, data)
