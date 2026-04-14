from typing import Any, Callable, Dict, Awaitable
from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, User as TgUser
from django.utils.translation import activate
from django.core.cache import cache
from asgiref.sync import sync_to_async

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
                try:
                    db_user = await sync_to_async(User.objects.only('language').get)(telegram_id=user.id)
                    lang = db_user.language
                except User.DoesNotExist:
                    lang = user.language_code or "en"
                
                if lang.startswith('ru'):
                    lang = 'ru'
                elif lang.startswith('uz'):
                    lang = 'uz'
                elif not lang.startswith('en'):
                    lang = 'en'
                else:
                    lang = 'en'
                
                cache.set(cache_key, lang, timeout=600)
                
            activate(lang)
            
        return await handler(event, data)
