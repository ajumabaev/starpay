import logging
from redis.asyncio import Redis
from aiogram import Bot
from bot.config import config
from bot.services.config_store import get_config_value

logger = logging.getLogger(__name__)

class MessageCleaner:
    def __init__(self, redis: Redis):
        self.redis = redis
        self.enabled = bool(getattr(config, "ENABLE_CLEARING", True))

    def _key(self, chat_id: int):
        return f"chat_history:{chat_id}"

    async def add(self, chat_id: int, message_id: int):
        """Track a message ID to be potentially cleaned later."""
        if not self.enabled:
            return
        try:
            key = self._key(chat_id)
            await self.redis.rpush(key, int(message_id))
            await self.redis.expire(key, 60 * 60 * 24)
        except Exception as e:
            logger.exception(f"Failed to track message {message_id} for chat {chat_id}: {e}")

    async def set_section(self, chat_id: int, section: str):
        """Set the current active main section."""
        if not self.enabled:
            return
        try:
            key = self._key(chat_id) + ":section"
            await self.redis.set(key, section)
        except Exception as e:
            logger.exception(f"Failed to set section for chat {chat_id}: {e}")

    async def get_section(self, chat_id: int) -> str | None:
        """Get the current active main section."""
        if not self.enabled:
            return None
        try:
            key = self._key(chat_id) + ":section"
            return await self.redis.get(key)
        except Exception as e:
            logger.exception(f"Failed to get section for chat {chat_id}: {e}")
            return None

    async def set_protected(self, chat_id: int, message_id: int):
        """Set a message ID that should be protected from purge within the same section."""
        if not self.enabled:
            return
        try:
            key = self._key(chat_id) + ":protected"
            if message_id and message_id > 0:
                await self.redis.set(key, int(message_id))
            else:
                await self.redis.delete(key)
        except Exception as e:
            logger.exception(f"Failed to set protected message for chat {chat_id}: {e}")

    async def get_protected(self, chat_id: int) -> int | None:
        """Get the protected message ID."""
        if not self.enabled:
            return None
        try:
            key = self._key(chat_id) + ":protected"
            raw = await self.redis.get(key)
            if not raw:
                return None
            try:
                return int(raw)
            except Exception:
                return None
        except Exception as e:
            logger.exception(f"Failed to get protected message for chat {chat_id}: {e}")
            return None

    async def purge(self, bot: Bot, chat_id: int, exclude_ids: list[int] = None):
        """
        Delete all tracked messages for this chat, excluding specific IDs.
        Uses batch deletion (Bot API 6.10+) for maximum speed.
        """
        if not self.enabled:
            return
        exclude_ids = exclude_ids or []
        exclude = {int(x) for x in exclude_ids if x}
        try:
            key = self._key(chat_id)
            raw_ids = await self.redis.lrange(key, 0, -1)
            
            # Unique IDs to delete
            to_delete: list[int] = []
            seen_ids: set[int] = set()
            remaining: list[int] = []
            failed: list[int] = []
            
            for raw in raw_ids:
                try:
                    mid = int(raw)
                    if mid in seen_ids:
                        continue
                    seen_ids.add(mid)
                    
                    if mid in exclude:
                        remaining.append(mid)
                    else:
                        to_delete.append(mid)
                except Exception:
                    continue
            
            # Batch delete (max 100 per call as per Bot API)
            if to_delete:
                for i in range(0, len(to_delete), 100):
                    batch = to_delete[i:i + 100]
                    try:
                        await bot.delete_messages(chat_id, batch)
                    except Exception as e:
                        # Fallback to single deletes if batch fails (e.g. old aiogram or specific API error)
                        logger.debug(f"Batch delete failed, falling back to safe_delete: {e}")
                        for mid in batch:
                            ok = await self._safe_delete(bot, chat_id, mid)
                            if not ok:
                                failed.append(mid)
            
            # Update Redis with remaining messages
            await self.redis.delete(key)
            if remaining or failed:
                keep = list(dict.fromkeys(remaining + failed))
                await self.redis.rpush(key, *keep)
                await self.redis.expire(key, 60 * 60 * 24)
        except Exception as e:
            logger.exception(f"Failed to purge messages for chat {chat_id}: {e}")
        
    async def _safe_delete(self, bot: Bot, chat_id: int, message_id: int) -> bool:
        if not message_id:
            return False
        try:
            await bot.delete_message(chat_id, message_id)
            return True
        except Exception as e:
            logger.debug(f"Failed to delete message {message_id} in chat {chat_id}: {e}")
            return False

# We need to initialize this with Redis connection, likely in main.py or via DI
