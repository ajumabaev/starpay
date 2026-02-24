import logging
from aiogram import Bot
from bot.config import config
from bot.database.core import async_session_factory
from bot.database.models import User
from bot.locales.texts import get_text
from sqlalchemy import select

logger = logging.getLogger(__name__)

async def notify_admins(bot: Bot, message_key: str, **kwargs):
    """
    Send a localized message to all admins.
    """
    async with async_session_factory() as session:
        for admin_id in config.ADMIN_IDS:
            try:
                # Fetch admin language
                res = await session.execute(select(User.language_code).where(User.id == admin_id))
                lang = res.scalar() or "en"
                
                # If message_key is a key in TEXTS, localize it. 
                # Otherwise, it might be a raw message (fallback for old calls if we don't update all at once)
                # But we should prefer keys.
                
                header = get_text(lang, "admin.alert_header", message="") # Header has its own formatting
                # Actually admin.alert_header is "🚨 <b>ADMIN ALERT</b>\n{message}"
                
                text = get_text(lang, message_key, **kwargs)
                if text.startswith("MISSING:"):
                    # Fallback to raw message if it's not a key
                    final_text = header.format(message=message_key)
                else:
                    final_text = get_text(lang, "admin.alert_header", message=text)

                await bot.send_message(chat_id=admin_id, text=final_text)
            except Exception as e:
                logger.error(f"Failed to notify admin {admin_id}: {e}")
