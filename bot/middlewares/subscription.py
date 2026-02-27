from typing import Callable, Dict, Any, Awaitable
from aiogram import BaseMiddleware
from aiogram.types import Message, CallbackQuery, TelegramObject, InlineKeyboardMarkup, InlineKeyboardButton
from bot.services.subscription import SubscriptionService
from bot.services.cleaner import MessageCleaner
from bot.utils.msg import send_section
from bot.locales.texts import get_text
from bot.database.core import async_session_factory
from bot.database.models import User
from sqlalchemy import select
import logging

logger = logging.getLogger(__name__)


class SubscriptionMiddleware(BaseMiddleware):
    def __init__(self, service: SubscriptionService):
        self.service = service

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any]
    ) -> Any:
        data["subscription_service"] = self.service
        
        # Bypass subscription checks entirely when system is not ready
        if data.get("system_ready") is False:
            return await handler(event, data)

        if isinstance(event, CallbackQuery) and event.data:
            if event.data.startswith(("lang_", "lang_page_", "set_language")):
                return await handler(event, data)

        if not data.get("has_user_language"):
            return await handler(event, data)

        if isinstance(event, (Message, CallbackQuery)):
            user = event.from_user
        else:
            user = data.get("event_from_user")

        if not user:
            return await handler(event, data)

        # Optimization: Reuse language from I18nMiddleware if available
        # If lang is "en" and not from a user who set it, we might still want to skip sub check
        # until they actually pick a language (handled by I18nMiddleware's first-run logic)
        lang = data.get("lang", "en")
        
        # We only enforce subscription for users who have a language set in cache/DB
        # I18nMiddleware sets 'lang' based on DB. If it's a new user, I18nMiddleware
        # will handle the redirection to language selection and stop the handler.
        # So here we can just proceed with the subscription check.

        missing_channels = await self.service.check_user_subscription(user.id)
        
        if missing_channels and not (isinstance(event, CallbackQuery) and getattr(event, "data", None) == "check_subscription"):
            # Generate join links from usernames/IDs
            kb_rows = []
            for index, chat_id in enumerate(missing_channels, start=1):
                try:
                    chat = await self.service.bot.get_chat(chat_id)
                    name = chat.title or chat.username or str(chat_id)
                    # Prefer explicit username when present
                    if chat.username:
                        handle = chat.username.lstrip("@")
                        url = f"https://t.me/{handle}"
                    else:
                        url = None
                    if url:
                        kb_rows.append([
                            InlineKeyboardButton(
                                text=get_text(lang, "subscription.join_channel", name=name),
                                url=url
                            )
                        ])
                    else:
                        kb_rows.append([
                            InlineKeyboardButton(
                                text=get_text(lang, "subscription.channel_fallback", id=index),
                                callback_data="noop"
                            )
                        ])
                except Exception:
                    kb_rows.append([
                        InlineKeyboardButton(
                            text=get_text(lang, "subscription.channel_fallback", id=index),
                            callback_data="noop"
                        )
                    ])

            kb_rows.append([InlineKeyboardButton(text=get_text(lang, "subscription.check_btn"), callback_data="check_subscription")])
            
            markup = InlineKeyboardMarkup(inline_keyboard=kb_rows)
            text = get_text(lang, "subscription.required")

            # If it's a message, reply/answer
            if isinstance(event, Message):
                cleaner: MessageCleaner = data.get("cleaner")
                if cleaner:
                    await send_section(event, cleaner, text, parse_mode="HTML", reply_markup=markup)
                else:
                    await event.answer(text, parse_mode="HTML", reply_markup=markup)
            
            elif isinstance(event, CallbackQuery):
                await event.answer(get_text(lang, "subscription.required_alert"), show_alert=True)
                    
            return # Stop processing
            
        if isinstance(event, CallbackQuery) and event.data == "check_subscription":
            return await handler(event, data)

        return await handler(event, data)
