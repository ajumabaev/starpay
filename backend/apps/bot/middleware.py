from typing import Any, Callable, Dict, Awaitable
import logging
from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, User as TgUser
from django.utils.translation import activate
from django.core.cache import cache
from asgiref.sync import sync_to_async

logger = logging.getLogger(__name__)

class LanguageMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any]
    ) -> Any:
        from apps.users.models import User
        user: TgUser = data.get("event_from_user")
        if user:
            cache_key = f"user_lang_{user.id}"
            lang = cache.get(cache_key)
            
            if not lang:
                # Resolve language code
                lang_code = user.language_code or "en"
                if lang_code.startswith('ru'):
                    lang = 'ru'
                elif lang_code.startswith('uz'):
                    lang = 'uz'
                else:
                    lang = 'en'

                # Proactive User Registration & Language Sync
                def sync_user_data(tid, first_name, last_name, username, lcode):
                    db_user, created = User.objects.get_or_create(telegram_id=tid)
                    
                    # Update name/username if needed (bonus)
                    # and ensure language matches
                    changed = False
                    if db_user.language != lcode:
                        db_user.language = lcode
                        changed = True
                    
                    if changed or created:
                        db_user.save()
                    return db_user.language

                try:
                    lang = await sync_to_async(sync_user_data, thread_sensitive=False)(
                        user.id, user.first_name, user.last_name, user.username, lang
                    )
                except Exception as e:
                    logger.error(f"Failed to sync user data in middleware: {e}")
                
                cache.set(cache_key, lang, timeout=600)
                
            activate(lang)
            
        from aiogram.exceptions import TelegramNetworkError
        try:
            return await handler(event, data)
        except TelegramNetworkError as e:
            logger.error(f"Telegram Network Error: {e.message}")
            return None
        except Exception:
            # We still want tracebacks for other unexpected errors
            raise
