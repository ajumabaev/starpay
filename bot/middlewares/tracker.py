import asyncio
from typing import Callable, Dict, Any, Awaitable
from aiogram import BaseMiddleware
from aiogram.types import Message, TelegramObject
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
            # Track the incoming user message (non-blocking)
            asyncio.create_task(self.cleaner.add(event.chat.id, event.message_id))
            data['cleaner'] = self.cleaner
        elif isinstance(event, TelegramObject):
             # For callbacks and other updates, we still want cleaner in handlers
             # We might track callback message ID if needed: event.message.message_id
             # But main goal is injection
             data['cleaner'] = self.cleaner

        return await handler(event, data)
