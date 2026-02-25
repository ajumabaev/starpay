import logging
from aiogram import Bot
from bot.config import config
from bot.database.core import async_session_factory
from bot.database.models import User
from bot.locales.texts import get_text
from sqlalchemy import select

logger = logging.getLogger(__name__)

async def notify_admins(bot: Bot, message_key: str, **kwargs):
    try:
        async with async_session_factory() as session:
            for admin_id in config.ADMIN_IDS:
                try:
                    res = await session.execute(select(User.language_code).where(User.id == admin_id))
                    lang = res.scalar() or "en"
                    text = get_text(lang, message_key, **kwargs)
                    header = get_text(lang, "admin.alert_header", message="")
                    if text.startswith("MISSING:"):
                        final_text = header.format(message=message_key)
                    else:
                        final_text = get_text(lang, "admin.alert_header", message=text)
                    await bot.send_message(chat_id=admin_id, text=final_text, parse_mode="HTML")
                except Exception as e:
                    logger.error(f"Failed to notify admin {admin_id}: {e}")
    except Exception as outer:
        for admin_id in config.ADMIN_IDS:
            try:
                lang = "en"
                text = get_text(lang, message_key, **kwargs)
                header = get_text(lang, "admin.alert_header", message="")
                if text.startswith("MISSING:"):
                    final_text = header.format(message=message_key)
                else:
                    final_text = get_text(lang, "admin.alert_header", message=text)
                await bot.send_message(chat_id=admin_id, text=final_text, parse_mode="HTML")
            except Exception as e:
                logger.error(f"Fallback notify failed for admin {admin_id}: {e}")
