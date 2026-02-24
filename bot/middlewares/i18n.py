from typing import Callable, Dict, Any, Awaitable
from aiogram import BaseMiddleware
from aiogram.types import Message, CallbackQuery
from bot.database.core import async_session_factory
from bot.database.models import User
from sqlalchemy import select
from bot.locales.texts import get_text
import logging

logger = logging.getLogger(__name__)


class I18nMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[Message | CallbackQuery, Dict[str, Any]], Awaitable[Any]],
        event: Message | CallbackQuery,
        data: Dict[str, Any]
    ) -> Any:
        user_id = None
        if isinstance(event, Message):
            user_id = event.from_user.id
        elif isinstance(event, CallbackQuery):
            user_id = event.from_user.id

        user_lang: str | None = None
        if user_id:
            # 1. Try Redis Cache first
            redis = data.get("state").storage.redis # Use the same redis as FSM
            cache_key = f"user_lang:{user_id}"
            try:
                cached = await redis.get(cache_key)
                if cached:
                    user_lang = cached.decode('utf-8')
                    if user_lang == "null": # Handle explicit "no language" markers
                        user_lang = None
            except Exception:
                pass
            
            # 2. Fallback to DB
            if not user_lang:
                async with async_session_factory() as session:
                    result = await session.execute(select(User.language_code).where(User.id == user_id))
                    user_lang = result.scalar()
                
                # 3. Save to cache
                try:
                    # If language is set, cache it. If not, cache a marker to avoid re-querying too often
                    # but only for 1 minute to allow for new registration flow.
                    if user_lang:
                        await redis.set(cache_key, user_lang, ex=3600) 
                    else:
                        await redis.set(cache_key, "null", ex=60)
                except Exception:
                    pass

        effective_lang = user_lang or "en"
        data["lang"] = effective_lang
        data["i18n"] = get_text

        if user_id and not user_lang:
            state = data.get("state")
            current_state = None
            if state is not None:
                try:
                    current_state = await state.get_state()
                except Exception:
                    current_state = None

            if isinstance(event, Message):
                text = event.text or ""
                if text.startswith("/start"):
                    return await handler(event, data)

            if isinstance(event, CallbackQuery):
                cd = event.data or ""
                if cd.startswith("lang_") or cd.startswith("lang_page_"):
                    return await handler(event, data)

            try:
                from bot.states import LanguageState
                from bot.keyboards.inline import language_selection_kb
            except Exception as e:
                logger.exception(f"I18nMiddleware failed to import language selection resources: {e}")
                return await handler(event, data)

            if isinstance(event, Message):
                await event.answer(
                    get_text("en", "start.lang_prompt_multilang"),
                    reply_markup=language_selection_kb(current_lang=None),
                )
            elif isinstance(event, CallbackQuery):
                try:
                    await event.message.answer(
                        get_text("en", "start.lang_prompt_multilang"),
                        reply_markup=language_selection_kb(current_lang=None),
                    )
                    await event.answer()
                except Exception as e:
                    logger.exception(f"I18nMiddleware failed to send language prompt callback: {e}")

            if state is not None:
                try:
                    await state.set_state(LanguageState.choose_lang)
                except Exception as e:
                    logger.exception(f"I18nMiddleware failed to set language state: {e}")

            return

        return await handler(event, data)
