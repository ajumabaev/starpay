from aiogram import Router
from aiogram.filters import CommandStart
from aiogram.types import Message
from bot.keyboards.reply import main_menu_kb
from bot.services.cleaner import MessageCleaner
from bot.utils.msg import send_section

router = Router()

from aiogram.fsm.context import FSMContext
from bot.locales.texts import get_text

@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    await send_section(
        message,
        cleaner,
        get_text(lang, "start.welcome", user=message.from_user.first_name),
        reply_markup=main_menu_kb(lang),
        parse_mode="HTML",
        section="start_menu",
        force_purge=True,
        keep_source_message=True
    )


