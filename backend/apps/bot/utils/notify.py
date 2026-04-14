"""
Notification utility functions for sending structured notifications with keyboards.

This module provides common notification patterns and keyboard builders
for sending notifications to staff and users.
"""

import asyncio
import threading
import logging
from typing import Optional, Dict, Any, Callable, TypeVar
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder
from django.utils.html import escape
from apps.bot.notifications import notify_staff, notify_user, notify_users

logger = logging.getLogger(__name__)
ResultT = TypeVar('ResultT')


def _run_async_from_sync(coro_factory: Callable[[], "asyncio.Future[ResultT] | asyncio.coroutines" ]) -> ResultT:
    """
    Run an async coroutine from sync code (e.g. APScheduler background threads).

    Strategy:
    1. If the bot's main event loop is running (normal production case), schedule
       the coroutine on that loop via run_coroutine_threadsafe so the existing
       aiohttp session — which is bound to that loop — is reused without conflict.
    2. Otherwise (tests, dev, standalone scripts) fall back to asyncio.run() which
       creates a fresh loop and a fresh Bot/aiohttp session inside it.
    """
    from apps.bot.notifications import get_bot_event_loop

    bot_loop = get_bot_event_loop()
    if bot_loop is not None and bot_loop.is_running():
        # We are in a background thread; the bot's loop lives in the main thread.
        # run_coroutine_threadsafe is the correct cross-thread bridge.
        future = asyncio.run_coroutine_threadsafe(coro_factory(), bot_loop)
        try:
            return future.result(timeout=30)
        except Exception:
            logger.exception("Error dispatching notification to bot event loop")
            raise

    # No live bot loop (fallback: standalone management command, tests, etc.).
    # asyncio.run() wraps the coroutine in a proper Task so aiohttp timeouts work.
    try:
        return asyncio.run(coro_factory())
    except Exception:
        logger.exception("Error executing async notification via asyncio.run()")
        raise


class NotificationBuilder:
    """Helper class to build notification messages with proper formatting."""
    
    @staticmethod
    def error(title: str, details: Optional[Dict[str, str]] = None, error_code: Optional[str] = None) -> str:
        """
        Build an error notification message.
        
        Args:
            title: Error title
            details: Dict of key-value pairs for error details
            error_code: Optional error code
            
        Returns:
            Formatted error message
        """
        lines = [f"🚨 <b>Error: {escape(title)}</b>"]
        
        if error_code:
            lines.append(f"Code: <code>{escape(str(error_code))}</code>")
        
        if details:
            lines.append("")
            for key, value in details.items():
                lines.append(f"<b>{escape(str(key))}:</b> {escape(str(value))}")
        
        return "\n".join(lines)
    
    @staticmethod
    def success(title: str, details: Optional[Dict[str, str]] = None) -> str:
        """
        Build a success notification message.
        
        Args:
            title: Success title
            details: Dict of key-value pairs for details
            
        Returns:
            Formatted success message
        """
        lines = [f"✅ <b>{escape(title)}</b>"]
        
        if details:
            lines.append("")
            for key, value in details.items():
                lines.append(f"<b>{escape(str(key))}:</b> {escape(str(value))}")
        
        return "\n".join(lines)
    
    @staticmethod
    def warning(title: str, details: Optional[Dict[str, str]] = None) -> str:
        """
        Build a warning notification message.
        
        Args:
            title: Warning title
            details: Dict of key-value pairs for details
            
        Returns:
            Formatted warning message
        """
        lines = [f"⚠️ <b>{escape(title)}</b>"]
        
        if details:
            lines.append("")
            for key, value in details.items():
                lines.append(f"<b>{escape(str(key))}:</b> {escape(str(value))}")
        
        return "\n".join(lines)
    
    @staticmethod
    def info(title: str, details: Optional[Dict[str, str]] = None) -> str:
        """
        Build an information notification message.
        
        Args:
            title: Info title
            details: Dict of key-value pairs for details
            
        Returns:
            Formatted info message
        """
        lines = [f"ℹ️ <b>{escape(title)}</b>"]
        
        if details:
            lines.append("")
            for key, value in details.items():
                lines.append(f"<b>{escape(str(key))}:</b> {escape(str(value))}")
        
        return "\n".join(lines)
    
    @staticmethod
    def action_required(title: str, details: Optional[Dict[str, str]] = None) -> str:
        """
        Build an action required notification message.
        
        Args:
            title: Action title
            details: Dict of key-value pairs for details
            
        Returns:
            Formatted action message
        """
        lines = [f"📋 <b>Action Required: {escape(title)}</b>"]
        
        if details:
            lines.append("")
            for key, value in details.items():
                lines.append(f"<b>{escape(str(key))}:</b> {escape(str(value))}")
        
        return "\n".join(lines)


class NotificationKeyboard:
    """Helper class to build common notification keyboards."""
    
    @staticmethod
    def action_buttons(
        actions: Dict[str, tuple[str, str]],  # {button_text: (callback_data, action_description)}
        rows: int = 1
    ) -> InlineKeyboardMarkup:
        """
        Build action buttons keyboard.
        
        Args:
            actions: Dict where key is button text and value is (callback_data, optional_description)
            rows: Number of buttons per row
            
        Returns:
            InlineKeyboardMarkup
        """
        builder = InlineKeyboardBuilder()
        buttons = [
            InlineKeyboardButton(text=text, callback_data=data)
            for text, (data, _) in actions.items()
        ]
        
        for i in range(0, len(buttons), rows):
            builder.row(*buttons[i:i+rows])
        
        return builder.as_markup()
    
    @staticmethod
    def link_buttons(
        links: Dict[str, str],  # {button_text: url}
        rows: int = 1
    ) -> InlineKeyboardMarkup:
        """
        Build link buttons keyboard.
        
        Args:
            links: Dict where key is button text and value is URL
            rows: Number of buttons per row
            
        Returns:
            InlineKeyboardMarkup
        """
        builder = InlineKeyboardBuilder()
        buttons = [
            InlineKeyboardButton(text=text, url=url)
            for text, url in links.items()
        ]
        
        for i in range(0, len(buttons), rows):
            builder.row(*buttons[i:i+rows])
        
        return builder.as_markup()
    
    @staticmethod
    def confirmation_buttons(
        confirm_callback: str = "confirm",
        cancel_callback: str = "cancel",
        confirm_text: str = "✅ Confirm",
        cancel_text: str = "❌ Cancel"
    ) -> InlineKeyboardMarkup:
        """
        Build confirmation buttons (Yes/No).
        
        Args:
            confirm_callback: Callback data for confirm button
            cancel_callback: Callback data for cancel button
            confirm_text: Text for confirm button
            cancel_text: Text for cancel button
            
        Returns:
            InlineKeyboardMarkup
        """
        builder = InlineKeyboardBuilder()
        builder.row(
            InlineKeyboardButton(text=confirm_text, callback_data=confirm_callback),
            InlineKeyboardButton(text=cancel_text, callback_data=cancel_callback)
        )
        return builder.as_markup()


# Convenience functions for common notification patterns

async def notify_staff_error(
    title: str,
    details: Optional[Dict[str, str]] = None,
    error_code: Optional[str] = None,
    keyboard: Optional[InlineKeyboardMarkup] = None
) -> Dict[int, bool]:
    """Send error notification to all staff users."""
    message = NotificationBuilder.error(title, details, error_code)
    return await notify_staff(message, keyboard=keyboard)


def notify_staff_error_sync(
    title: str,
    details: Optional[Dict[str, str]] = None,
    error_code: Optional[str] = None,
    keyboard: Optional[InlineKeyboardMarkup] = None
) -> Dict[int, bool]:
    return _run_async_from_sync(
        lambda: notify_staff_error(title, details, error_code=error_code, keyboard=keyboard)
    )


async def notify_staff_success(
    title: str,
    details: Optional[Dict[str, str]] = None,
    keyboard: Optional[InlineKeyboardMarkup] = None
) -> Dict[int, bool]:
    """Send success notification to all staff users."""
    message = NotificationBuilder.success(title, details)
    return await notify_staff(message, keyboard=keyboard)


async def notify_staff_warning(
    title: str,
    details: Optional[Dict[str, str]] = None,
    keyboard: Optional[InlineKeyboardMarkup] = None
) -> Dict[int, bool]:
    """Send warning notification to all staff users."""
    message = NotificationBuilder.warning(title, details)
    return await notify_staff(message, keyboard=keyboard)


def notify_staff_warning_sync(
    title: str,
    details: Optional[Dict[str, str]] = None,
    keyboard: Optional[InlineKeyboardMarkup] = None
) -> Dict[int, bool]:
    return _run_async_from_sync(
        lambda: notify_staff_warning(title, details, keyboard=keyboard)
    )


async def notify_staff_info(
    title: str,
    details: Optional[Dict[str, str]] = None,
    keyboard: Optional[InlineKeyboardMarkup] = None
) -> Dict[int, bool]:
    """Send info notification to all staff users."""
    message = NotificationBuilder.info(title, details)
    return await notify_staff(message, keyboard=keyboard)


async def notify_staff_action(
    title: str,
    details: Optional[Dict[str, str]] = None,
    keyboard: Optional[InlineKeyboardMarkup] = None
) -> Dict[int, bool]:
    """Send action required notification to all staff users."""
    message = NotificationBuilder.action_required(title, details)
    return await notify_staff(message, keyboard=keyboard)


async def notify_user_error(
    user_id: int,
    title: str,
    details: Optional[Dict[str, str]] = None,
    error_code: Optional[str] = None,
    keyboard: Optional[InlineKeyboardMarkup] = None
) -> bool:
    """Send error notification to a specific user."""
    message = NotificationBuilder.error(title, details, error_code)
    return await notify_user(user_id, message, keyboard=keyboard)


async def notify_user_success(
    user_id: int,
    title: str,
    details: Optional[Dict[str, str]] = None,
    keyboard: Optional[InlineKeyboardMarkup] = None
) -> bool:
    """Send success notification to a specific user."""
    message = NotificationBuilder.success(title, details)
    return await notify_user(user_id, message, keyboard=keyboard)


async def notify_user_warning(
    user_id: int,
    title: str,
    details: Optional[Dict[str, str]] = None,
    keyboard: Optional[InlineKeyboardMarkup] = None
) -> bool:
    """Send warning notification to a specific user."""
    message = NotificationBuilder.warning(title, details)
    return await notify_user(user_id, message, keyboard=keyboard)


async def notify_user_info(
    user_id: int,
    title: str,
    details: Optional[Dict[str, str]] = None,
    keyboard: Optional[InlineKeyboardMarkup] = None
) -> bool:
    """Send info notification to a specific user."""
    message = NotificationBuilder.info(title, details)
    return await notify_user(user_id, message, keyboard=keyboard)
