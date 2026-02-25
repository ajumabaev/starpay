import asyncio
from typing import Callable, Dict, Any, Awaitable
from aiogram import BaseMiddleware
from aiogram.types import Message, CallbackQuery, TelegramObject
from bot.services.cleaner import MessageCleaner

class MessageTrackerMiddleware(BaseMiddleware):
    def __init__(self, cleaner: MessageCleaner):
        self.cleaner = cleaner

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any]
    ) -> Any:
        
        if isinstance(event, Message):
            asyncio.create_task(self.cleaner.add(event.chat.id, event.message_id))
            data['cleaner'] = self.cleaner
        elif isinstance(event, CallbackQuery):
            try:
                if event.message:
                    asyncio.create_task(self.cleaner.add(event.message.chat.id, event.message.message_id))
            except Exception:
                pass
            data['cleaner'] = self.cleaner
        else:
            data['cleaner'] = self.cleaner

        return await handler(event, data)
