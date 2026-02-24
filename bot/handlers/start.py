from aiogram import Router
from aiogram.filters import CommandStart
from aiogram.types import Message
from bot.keyboards.reply import main_menu_kb
from bot.services.cleaner import MessageCleaner
from bot.utils.msg import send_section

router = Router()

from bot.database.core import async_session_factory
from bot.database.models import User
from sqlalchemy import select
from bot.states import LanguageState
from bot.keyboards.inline import language_selection_kb
from aiogram.fsm.context import FSMContext
from aiogram.types import ReplyKeyboardRemove
from bot.locales.texts import get_text

@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    user_id = message.from_user.id
    
    async with async_session_factory() as session:
        result = await session.execute(select(User).where(User.id == user_id))
        user = result.scalars().first()
        
        # If user doesn't exist or has no language set -> Force Language Selection
        if not user or not user.language_code:
            msg = await message.answer(
                get_text("en", "start.lang_prompt_multilang"),
                reply_markup=language_selection_kb(current_lang=None)
            )
            await cleaner.add(message.chat.id, msg.message_id)
            
            await state.set_state(LanguageState.choose_lang)
            return

    # If language is set, proceed to Main Menu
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


