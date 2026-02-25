import logging
import asyncio
from typing import List, Union
from aiogram import Bot
from aiogram.enums import ChatMemberStatus
from bot.config import config
from bot.services.config_store import get_config_value, set_config_value

logger = logging.getLogger(__name__)

from redis.asyncio import Redis
import json

class SubscriptionService:
    def __init__(self, bot: Bot, redis: Redis):
        self.bot = bot
        self.redis = redis

    async def clear_cache(self):
        """
        Clears the valid channels cache and increments the global version.
        This effectively invalidates all user-level subscription caches.
        """
        try:
            await self.redis.delete("sub:valid_channels")
            await self.redis.incr("sub:version")
            logger.info("Subscription cache cleared and version incremented.")
        except Exception as e:
            logger.error(f"Failed to clear subscription cache: {e}")

    async def invalidate_user_cache(self, user_id: int):
        """
        Instantly invalidates the subscription cache for a specific user.
        Called when a 'chat_member' update (leave/join) is detected.
        """
        try:
            version = await self._get_sub_version()
            cache_key = f"sub:user:{user_id}:all_ok:v{version}"
            await self.redis.delete(cache_key)
            logger.debug(f"Subscription cache invalidated for user {user_id}")
        except Exception as e:
            logger.error(f"Failed to invalidate cache for user {user_id}: {e}")

    async def _get_sub_version(self) -> str:
        """Returns the current global subscription version."""
        try:
            version = await self.redis.get("sub:version")
            if not version:
                # Initialize version if not exists
                await self.redis.set("sub:version", "1")
                return "1"
            return version.decode() if isinstance(version, bytes) else str(version)
        except Exception:
            return "0"

    async def get_valid_channels(self) -> List[Union[str, int]]:
        """
        Returns channels that are configured and where the bot is admin/creator.
        Cached for 10 minutes to avoid repeated API calls.
        """
        cache_key = "sub:valid_channels"
        try:
            cached = await self.redis.get(cache_key)
            if cached:
                return json.loads(cached)
        except Exception:
            pass

        raw = await get_config_value("REQUIRED_CHANNELS")
        if raw:
            configured: List[Union[str, int]] = []
            for x in str(raw).split(","):
                x = x.strip()
                if not x:
                    continue
                if x.lstrip("-").isdigit():
                    configured.append(int(x))
                else:
                    configured.append(x)
        else:
            configured = config.REQUIRED_CHANNELS

        valid: List[Union[str, int]] = []
        invalid: List[Union[str, int]] = []
        
        # Parallel validation for speed
        async def validate_cid(cid):
            try:
                chat = await self.bot.get_chat(cid)
                bot_user = await self.bot.get_me()
                member = await self.bot.get_chat_member(chat.id, bot_user.id)
                if member.status in [ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR]:
                    return chat.id, True
                else:
                    logger.warning(f"Bot is not admin in {chat.id}, skipping from required channels.")
                    return chat.id, False
            except Exception as e:
                msg = str(e).lower()
                if "chat not found" in msg:
                    logger.warning(f"Removing invalid required channel {cid}: {e}")
                    return cid, "invalid"
                elif "member list is inaccessible" in msg:
                    logger.warning(f"Member list inaccessible for channel {cid}, keeping in config but not enforcing.")
                    return cid, False
                else:
                    logger.error(f"Error validating required channel {cid}: {e}")
                    return cid, False

        tasks = [validate_cid(cid) for cid in configured]
        results = await asyncio.gather(*tasks)
        
        for cid, status in results:
            if status is True:
                valid.append(cid)
            elif status == "invalid":
                invalid.append(cid)

        if invalid:
            remaining = [c for c in configured if c not in invalid]
            try:
                new_value = ",".join(str(c) for c in remaining)
                await set_config_value("REQUIRED_CHANNELS", new_value)
                # Clear cache since we just modified the config
                await self.redis.delete(cache_key)
                await self.redis.incr("sub:version")
            except Exception as e:
                logger.error(f"Failed to clean invalid required channels {invalid}: {e}")

        # Cache valid list
        try:
            await self.redis.set(cache_key, json.dumps(valid), ex=600)
        except Exception:
            pass
            
        return valid

    async def check_user_subscription(self, user_id: int, force: bool = False) -> List[Union[str, int]]:
        """
        Checks if user is subscribed to all valid channels.
        Returns list of channels user is NOT subscribed to.
        
        Cache logic:
        - If user IS fully subscribed: Cache for 30 seconds (reduces Bot API spam).
        - If user IS NOT subscribed: DO NOT cache (so we detect re-join immediately).
        - Cache key includes a global version that changes when REQUIRED_CHANNELS is modified.
        """
        version = await self._get_sub_version()
        cache_key = f"sub:user:{user_id}:all_ok:v{version}"
        
        if not force:
            try:
                cached = await self.redis.get(cache_key)
                if cached:
                    # User was fully subscribed when we last checked
                    return []
            except Exception:
                pass
        else:
            # Explicitly clear cache if forced
            try:
                await self.redis.delete(cache_key)
            except Exception:
                pass

        channels = await self.get_valid_channels()
        if not channels:
            return []

        # Optimize: Check concurrently
        async def check_channel(chat_id):
            try:
                member = await self.bot.get_chat_member(chat_id, user_id)
                if member.status in (ChatMemberStatus.LEFT, ChatMemberStatus.KICKED):
                    return chat_id
                if member.status == ChatMemberStatus.RESTRICTED:
                    if not getattr(member, "is_member", False):
                        return chat_id
            except Exception as e:
                logger.error(f"Error checking user {user_id} in {chat_id}: {e}")
                return chat_id
            return None

        tasks = [check_channel(chat_id) for chat_id in channels]
        results = await asyncio.gather(*tasks)
        missing = [r for r in results if r is not None]
        
        # Cache ONLY if the user is fully subscribed
        if not missing:
            try:
                # With ChatMemberUpdated events, we can safely cache for a long time (30 mins)
                # for maximum speed. Unfollows will be detected via events instantly.
                await self.redis.set(cache_key, "1", ex=1800) 
            except Exception:
                pass
        else:
            # Explicitly delete "all_ok" cache if we found they aren't subscribed anymore
            try:
                await self.redis.delete(cache_key)
            except Exception:
                pass
            
        return missing
