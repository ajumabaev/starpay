import asyncio
import logging
from typing import Optional, List, Dict, Any
from aiogram import Bot
from aiogram.exceptions import TelegramNetworkError
from aiogram.types import InlineKeyboardMarkup, ReplyKeyboardMarkup
from django.conf import settings
from django.db.models import Q
from apps.users.models import User

logger = logging.getLogger(__name__)

class StaffNotificationManager:
    """
    Manager for sending notifications to staff and superuser users via Telegram.
    
    This class handles:
    - Sending messages to all staff/superuser users
    - Sending messages to specific users
    - Supporting keyboard markup and other Telegram message options
    - Error handling and retry logic
    """
    
    def __init__(self, bot: Optional[Bot] = None):
        """
        Initialize the notification manager.
        
        Args:
            bot: Optional Bot instance. If not provided, will create one on first use.
        """
        self._bot = bot
        self._uses_injected_bot = bot is not None

    def bind_bot(self, bot: Bot) -> None:
        """Attach the long-lived bot instance used by the runbot process."""
        self._bot = bot
        self._uses_injected_bot = True
    
    async def get_bot(self) -> tuple[Bot, bool]:
        """Return a bot instance and whether the caller must close it."""
        if self._bot is not None:
            return self._bot, False
            
        proxy_url = getattr(settings, "FRAGMENT_PROXY", None)
        session = None
        if proxy_url:
            from aiogram.client.session.aiohttp import AiohttpSession
            session = AiohttpSession(proxy=proxy_url)
            
        return Bot(token=settings.BOT_TOKEN, session=session), True
    
    async def _get_staff_users(self) -> List[User]:
        """
        Get all staff and superuser users.
        
        Returns:
            List of User objects with is_staff=True or is_superuser=True and telegram_id
        """
        try:
            users = await asyncio.to_thread(
                lambda: list(User.objects.filter(
                    Q(is_staff=True) | Q(is_superuser=True),
                    telegram_id__isnull=False,
                    is_active=True
                ))
            )
            return users
        except Exception:
            logger.exception("Error fetching staff users")
            return []
    
    async def send_to_staff(
        self,
        text: str,
        keyboard: Optional[InlineKeyboardMarkup | ReplyKeyboardMarkup] = None,
        parse_mode: str = "HTML",
        disable_web_page_preview: bool = True,
        disable_notification: bool = False,
        protect_content: bool = False,
        max_retries: int = 3,
    ) -> Dict[int, bool]:
        """
        Send a message to all staff and superuser users with retry logic.
        
        Args:
            text: Message text
            keyboard: Optional keyboard markup (InlineKeyboardMarkup or ReplyKeyboardMarkup)
            parse_mode: HTML, Markdown, or MarkdownV2
            disable_web_page_preview: Whether to disable web page preview
            disable_notification: Whether to send silently
            protect_content: Whether to protect message content
            max_retries: Maximum number of retry attempts per user (default: 3)
            
        Returns:
            Dict with telegram_id as key and success status as value
        """
        users = await self._get_staff_users()
        if not users:
            logger.warning("No staff/superuser users found to notify")
            return {}
        
        bot, should_close_bot = await self.get_bot()
        results = {}
        max_retries = max(1, min(max_retries, 3))  # Clamp to 1-3 range

        try:
            for user in users:
                success = False

                for attempt in range(max_retries):
                    try:
                        await bot.send_message(
                            chat_id=user.telegram_id,
                            text=text,
                            reply_markup=keyboard if keyboard else None,
                            parse_mode=parse_mode,
                            disable_web_page_preview=disable_web_page_preview,
                            disable_notification=disable_notification,
                            protect_content=protect_content,
                        )
                        logger.info("Notification sent to staff user")
                        success = True
                        break
                    except TelegramNetworkError as e:
                        if attempt < max_retries - 1:
                            wait_time = 2 ** attempt
                            logger.warning(f"Telegram network error (attempt {attempt + 1}/{max_retries}); retrying in {wait_time}s: {e}")
                            await asyncio.sleep(wait_time)
                        else:
                            logger.error(f"Failed to send to staff user after {max_retries} attempts due to network error: {e}")
                    except Exception as e:
                        if attempt < max_retries - 1:
                            wait_time = 2 ** attempt
                            logger.warning(f"Failed to send to staff user (attempt {attempt + 1}/{max_retries}); retrying in {wait_time}s: {e}")
                            await asyncio.sleep(wait_time)
                        else:
                            logger.exception(f"Unexpected error sending to staff user after {max_retries} attempts")

                results[user.telegram_id] = success
        finally:
            if should_close_bot:
                try:
                    # Properly close the bot session to release resources
                    await bot.session.close()
                except Exception:
                    logger.debug("Error closing bot session (may already be closed)")
        
        return results
    
    async def send_to_user(
        self,
        user_id: int,
        text: str,
        keyboard: Optional[InlineKeyboardMarkup | ReplyKeyboardMarkup] = None,
        parse_mode: str = "HTML",
        disable_web_page_preview: bool = True,
        disable_notification: bool = False,
        protect_content: bool = False,
        max_retries: int = 3,
    ) -> bool:
        """
        Send a message to a specific user with retry logic.
        
        Args:
            user_id: Telegram user ID or database user ID
            text: Message text
            keyboard: Optional keyboard markup
            parse_mode: HTML, Markdown, or MarkdownV2
            disable_web_page_preview: Whether to disable web page preview
            disable_notification: Whether to send silently
            protect_content: Whether to protect message content
            max_retries: Maximum number of retry attempts (default: 3)
            
        Returns:
            True if message was sent successfully, False otherwise
        """
        max_retries = max(1, min(max_retries, 3))  # Clamp to 1-3 range
        bot, should_close_bot = await self.get_bot()

        try:
            for attempt in range(max_retries):
                try:
                    # Try to get user from database if user_id is a database ID
                    user = await asyncio.to_thread(
                        lambda: User.objects.filter(
                            id=user_id,
                            is_active=True,
                            telegram_id__isnull=False
                        ).first()
                    )

                    telegram_id = user.telegram_id if user else user_id

                    await bot.send_message(
                        chat_id=telegram_id,
                        text=text,
                        reply_markup=keyboard if keyboard else None,
                        parse_mode=parse_mode,
                        disable_web_page_preview=disable_web_page_preview,
                        disable_notification=disable_notification,
                        protect_content=protect_content,
                    )
                    logger.info("Message sent to user")
                    return True
                except TelegramNetworkError as e:
                    if attempt < max_retries - 1:
                        wait_time = 2 ** attempt
                        logger.warning(f"Telegram network error (attempt {attempt + 1}/{max_retries}); retrying in {wait_time}s: {e}")
                        await asyncio.sleep(wait_time)
                    else:
                        logger.error(f"Failed to send message to user after {max_retries} attempts due to network error: {e}")
                except Exception as e:
                    if attempt < max_retries - 1:
                        # Exponential backoff: 1s, 2s, 4s, etc.
                        wait_time = 2 ** attempt
                        logger.warning(f"Failed to send message to user (attempt {attempt + 1}/{max_retries}); retrying in {wait_time}s: {e}")
                        await asyncio.sleep(wait_time)
                    else:
                        logger.exception(f"Unexpected error sending message to user after {max_retries} attempts")
        finally:
            if should_close_bot:
                try:
                    await bot.session.close()
                except Exception:
                    logger.debug("Error closing bot session (may already be closed)")
        
        return False
    
    async def send_to_user_list(
        self,
        user_ids: List[int],
        text: str,
        keyboard: Optional[InlineKeyboardMarkup | ReplyKeyboardMarkup] = None,
        parse_mode: str = "HTML",
        disable_web_page_preview: bool = True,
        disable_notification: bool = False,
        protect_content: bool = False,
        max_retries: int = 3,
    ) -> Dict[int, bool]:
        """
        Send a message to multiple users with retry logic.
        
        Args:
            user_ids: List of user IDs (telegram_id or database ID)
            text: Message text
            keyboard: Optional keyboard markup
            parse_mode: HTML, Markdown, or MarkdownV2
            disable_web_page_preview: Whether to disable web page preview
            disable_notification: Whether to send silently
            protect_content: Whether to protect message content
            max_retries: Maximum number of retry attempts per user (default: 3)
            
        Returns:
            Dict with user_id as key and success status as value
        """
        results = {}
        for user_id in user_ids:
            result = await self.send_to_user(
                user_id=user_id,
                text=text,
                keyboard=keyboard,
                parse_mode=parse_mode,
                disable_web_page_preview=disable_web_page_preview,
                disable_notification=disable_notification,
                protect_content=protect_content,
                max_retries=max_retries,
            )
            results[user_id] = result
        
        return results
    
    async def close(self):
        """Close bot session."""
        if self._bot and self._uses_injected_bot:
            await self._bot.session.close()


# Global instance
_notification_manager: Optional[StaffNotificationManager] = None
# The event loop in which the bot (and its aiohttp session) is running.
# Set when the bot is first bound via get_notification_manager(bot=...) so that
# background threads (APScheduler) can schedule coroutines on it instead of
# creating a new loop and reusing a session bound to the wrong loop.
_bot_event_loop: Optional[asyncio.AbstractEventLoop] = None


def get_bot_event_loop() -> Optional[asyncio.AbstractEventLoop]:
    """Return the event loop where the bot's aiohttp session lives, or None."""
    return _bot_event_loop


def get_notification_manager(bot: Optional[Bot] = None) -> StaffNotificationManager:
    """
    Get or create global notification manager instance.
    
    Args:
        bot: Optional Bot instance to use (useful for passing bot from runbot command)
        
    Returns:
        StaffNotificationManager instance
    """
    global _notification_manager, _bot_event_loop
    if _notification_manager is None:
        _notification_manager = StaffNotificationManager(bot=bot)
    elif bot is not None:
        _notification_manager.bind_bot(bot)
    if bot is not None:
        # Capture the running loop so background threads can schedule on it.
        try:
            _bot_event_loop = asyncio.get_running_loop()
        except RuntimeError:
            pass
    return _notification_manager


# Convenience functions for common use cases
async def notify_staff(
    text: str,
    keyboard: Optional[InlineKeyboardMarkup | ReplyKeyboardMarkup] = None,
    **kwargs
) -> Dict[int, bool]:
    """
    Convenience function to send notification to all staff users.
    
    Args:
        text: Message text
        keyboard: Optional keyboard markup
        **kwargs: Additional kwargs to pass to send_to_staff
        
    Returns:
        Dict with telegram_id as key and success status as value
    """
    manager = get_notification_manager()
    return await manager.send_to_staff(text=text, keyboard=keyboard, **kwargs)


async def notify_user(
    user_id: int,
    text: str,
    keyboard: Optional[InlineKeyboardMarkup | ReplyKeyboardMarkup] = None,
    **kwargs
) -> bool:
    """
    Convenience function to send notification to a specific user.
    
    Args:
        user_id: User ID (telegram_id or database ID)
        text: Message text
        keyboard: Optional keyboard markup
        **kwargs: Additional kwargs to pass to send_to_user
        
    Returns:
        True if sent successfully, False otherwise
    """
    manager = get_notification_manager()
    return await manager.send_to_user(user_id=user_id, text=text, keyboard=keyboard, **kwargs)


async def notify_users(
    user_ids: List[int],
    text: str,
    keyboard: Optional[InlineKeyboardMarkup | ReplyKeyboardMarkup] = None,
    **kwargs
) -> Dict[int, bool]:
    """
    Convenience function to send notification to multiple users.
    
    Args:
        user_ids: List of user IDs
        text: Message text
        keyboard: Optional keyboard markup
        **kwargs: Additional kwargs to pass to send_to_user_list
        
    Returns:
        Dict with user_id as key and success status as value
    """
    manager = get_notification_manager()
    return await manager.send_to_user_list(user_ids=user_ids, text=text, keyboard=keyboard, **kwargs)
