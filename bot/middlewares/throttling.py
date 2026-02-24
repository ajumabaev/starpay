
import time
from typing import Any, Awaitable, Callable, Dict
from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Message, CallbackQuery
from bot.config import config

class ThrottlingMiddleware(BaseMiddleware):
    def __init__(self, redis_client):
        self.redis = redis_client
        self.delay = config.THROTTLE_DELAY

    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        user_id = None
        if isinstance(event, Message):
            user_id = event.from_user.id
        elif isinstance(event, CallbackQuery):
            user_id = event.from_user.id

        if user_id:
            key = f"throttle:{user_id}"
            last_msg_time = await self.redis.get(key)
            now = time.time()

            if last_msg_time:
                delta = now - float(last_msg_time)
                if delta < self.delay:
                    # User is spamming, drop the update silently
                    return
            
            await self.redis.set(key, str(now), ex=5)

        return await handler(event, data)
