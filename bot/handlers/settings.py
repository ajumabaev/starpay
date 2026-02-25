from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message
from aiogram.fsm.context import FSMContext
from bot.keyboards.reply import settings_menu_kb, common_nav_kb, settings_sub_nav_kb
from bot.keyboards.inline import language_selection_kb
from bot.services.cleaner import MessageCleaner
from bot.utils.msg import send_section, purge_after_batch
from bot.states import LanguageState, SettingsState

router = Router()

from bot.locales.texts import get_text, get_all_variants
from bot.config import config
from bot.services.fragment import fragment_service

@router.message(Command("settings"))
async def cmd_settings(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    """Command shortcut for Settings section"""
    await state.clear()
    await send_section(
        message, 
        cleaner, 
        get_text(lang, "settings.header"), 
        reply_markup=settings_menu_kb(lang),
        parse_mode="HTML",
        section="settings_cmd",  # Different section name to trigger purge
        force_purge=True,
        keep_source_message=True
    )

@router.message(F.text.in_(get_all_variants("menu.settings")))
async def show_settings(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en", keep_source_message: bool = True):
    await state.clear()
    await send_section(
        message, 
        cleaner, 
        get_text(lang, "settings.header"), 
        reply_markup=settings_menu_kb(lang),
        parse_mode="HTML",
        section="settings",
        force_purge=True,
        keep_source_message=keep_source_message  # Keep command/button message
    )

@router.message(F.text.in_(get_all_variants("menu.support")))
async def cmd_support(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    # Retrieve support contact from config or hardcode for now
    await state.clear() # Clear state when entering support
    await send_section(
        message, 
        cleaner, 
        get_text(lang, "settings.support_header"), 
        reply_markup=settings_sub_nav_kb(lang),
        section="settings", 
        force_purge=True, 
        keep_source_message=False
    )
    await state.set_state(SettingsState.view_support)

@router.message(F.text.in_(get_all_variants("menu.language")))
async def replace_language(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    # When entering from Settings, we want Back/Home buttons (as per req)
    
    # Send the Language Selection Interface
    sent = await send_section(
        message,
        cleaner,
        get_text(lang, "settings.lang_header"),
        reply_markup=settings_sub_nav_kb(lang),
        parse_mode="HTML",
        section="settings",
        force_purge=True, 
        keep_source_message=False,
        defer_purge=True
    )
    
    msg = await message.answer(get_text(lang, "settings.lang_prompt"), reply_markup=language_selection_kb(current_lang=lang))
    await cleaner.add(message.chat.id, msg.message_id)
    await purge_after_batch(message, cleaner, sent.message_id, keep_source_message=False, extra_exclude_ids=[msg.message_id])
    
    await state.set_state(LanguageState.choose_lang)

@router.message(SettingsState.view_support, F.text.in_(get_all_variants("common.back")))
@router.message(LanguageState.choose_lang, F.text.in_(get_all_variants("common.back")))
async def back_to_settings(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    await show_settings(message, state, cleaner, lang=lang, keep_source_message=False)
