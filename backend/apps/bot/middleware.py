import logging
from typing import Any, Awaitable, Callable, Dict

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject
from aiogram.types import User as TgUser
from asgiref.sync import sync_to_async
from django.core.cache import cache
from django.utils.translation import override

logger = logging.getLogger(__name__)

class LanguageMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any]
    ) -> Any:
        from apps.users.models import User
        tg_user: TgUser = data.get("event_from_user")
        lang = 'en'  # default

        if tg_user:
            cache_key = f"user_lang_{tg_user.id}"

            # Always resolve fresh language from Telegram — never blindly use cache
            lang_code = tg_user.language_code or "en"
            if lang_code.startswith('ru'):
                fresh_lang = 'ru'
            elif lang_code.startswith('uz'):
                fresh_lang = 'uz'
            else:
                fresh_lang = 'en'

            # Always sync user data (language + username) to DB on every request
            def sync_user_data(tid, lcode, t_username):
                from django.contrib.auth.models import update_last_login
                db_user, created = User.objects.get_or_create(telegram_id=tid)

                fields_to_update = []
                # Only seed language from Telegram if the user has never had one set
                if db_user.language is None:
                    db_user.language = lcode
                    fields_to_update.append('language')
                    
                if db_user.telegram_username != t_username:
                    db_user.telegram_username = t_username
                    fields_to_update.append('telegram_username')
                    
                if not db_user.referral_code:
                    # User.save() will generate the code and add it to update_fields if needed
                    fields_to_update.append('referral_code')

                if fields_to_update:
                    db_user.save(update_fields=fields_to_update)

                update_last_login(None, db_user)
                return db_user.language

            try:
                lang = await sync_to_async(sync_user_data, thread_sensitive=False)(
                    tg_user.id, fresh_lang, tg_user.username
                )
                # Cache the language for 10 minutes
                cache.set(cache_key, lang, timeout=600)
            except Exception as e:
                logger.error(f"Failed to sync user data in middleware: {e}", exc_info=True)
                # Use fresh_lang so bot keeps working
                lang = fresh_lang


        # Pass language downstream via aiogram's data dict (survives await points)
        data['lang'] = lang

        from aiogram.exceptions import TelegramNetworkError
        try:
            with override(lang):
                return await handler(event, data)
        except TelegramNetworkError as e:
            logger.error(f"Telegram Network Error: {e.message}")
            return None
        except Exception:
            raise
