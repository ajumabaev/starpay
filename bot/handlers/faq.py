from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery
from bot.keyboards.inline import faq_kb, faq_back_kb

from bot.services.cleaner import MessageCleaner
from bot.utils.msg import send_section, purge_after_batch

router = Router()

from aiogram.fsm.context import FSMContext
from bot.states import FAQState
from bot.keyboards.reply import common_nav_kb, faq_nav_kb
from bot.locales.texts import get_text, get_all_variants
from bot.config import config

@router.message(Command("help"))
async def cmd_help(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    """Command shortcut for FAQ section"""
    await state.clear()
    sent = await send_section(
        message, 
        cleaner, 
        get_text(lang, "faq.header"), 
        reply_markup=common_nav_kb(lang),
        parse_mode="HTML",
        section="faq_cmd",  # Different section name to trigger purge
        force_purge=True,
        keep_source_message=True,
        defer_purge=True
    )
    
    is_admin = message.from_user.id in config.ADMIN_IDS
    msg = await message.answer(get_text(lang, "faq.select"), reply_markup=faq_kb(lang=lang, is_admin=is_admin))
    await cleaner.add(message.chat.id, msg.message_id)
    await purge_after_batch(message, cleaner, sent.message_id, keep_source_message=True, extra_exclude_ids=[msg.message_id])

@router.message(F.text.in_(get_all_variants("menu.faq")))
async def show_faq(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    await state.clear()
    # Message 1: Navigation (Reply KB)
    sent = await send_section(
        message, 
        cleaner, 
        get_text(lang, "faq.header"), 
        reply_markup=common_nav_kb(lang),
        parse_mode="HTML",
        section="faq",
        force_purge=True,
        keep_source_message=True,  # Keep command/button message
        defer_purge=True
    )
    
    # Message 2: Questions (Inline KB)
    is_admin = message.from_user.id in config.ADMIN_IDS
    msg = await message.answer(get_text(lang, "faq.select"), reply_markup=faq_kb(lang=lang, is_admin=is_admin))
    await cleaner.add(message.chat.id, msg.message_id)
    await purge_after_batch(message, cleaner, sent.message_id, keep_source_message=True, extra_exclude_ids=[msg.message_id])

@router.callback_query(F.data == "faq_menu")
async def show_faq_callback(callback: CallbackQuery, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    await callback.answer()
    await state.clear()
    is_admin = callback.from_user.id in config.ADMIN_IDS
    await callback.message.edit_text(
        get_text(lang, "faq.header"),
        reply_markup=faq_kb(lang=lang, is_admin=is_admin)
    )
    await cleaner.add(callback.message.chat.id, callback.message.message_id)

@router.callback_query(F.data.startswith("faq_page_"))
async def change_faq_page(callback: CallbackQuery, cleaner: MessageCleaner, lang: str = "en"):
    await callback.answer()
    page = int(callback.data.split("_")[2])
    is_admin = callback.from_user.id in config.ADMIN_IDS
    await callback.message.edit_reply_markup(reply_markup=faq_kb(lang=lang, page=page, is_admin=is_admin))
    await cleaner.add(callback.message.chat.id, callback.message.message_id)

async def show_faq_answer(callback: CallbackQuery, state: FSMContext, cleaner: MessageCleaner, text: str, lang: str = "en"):
    await callback.answer()
    await callback.message.delete()
    
    await send_section(
        callback.message,
        cleaner,
        text,
        reply_markup=faq_nav_kb(lang), # Reply KB with Back
        parse_mode="HTML",
        section="faq",
        force_purge=True,
        keep_source_message=False
    )
    await state.set_state(FAQState.view_faq)

@router.callback_query(F.data == "faq_what_is")
async def faq_what_is(callback: CallbackQuery, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    text = get_text(lang, "faq.a_what_is")
    await show_faq_answer(callback, state, cleaner, text, lang)

@router.callback_query(F.data == "faq_how_to_buy")
async def faq_how_to_buy(callback: CallbackQuery, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    text = get_text(lang, "faq.a_how_to_buy")
    await show_faq_answer(callback, state, cleaner, text, lang)

@router.callback_query(F.data == "faq_safety")
async def faq_safety(callback: CallbackQuery, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    text = get_text(lang, "faq.a_safety")
    await show_faq_answer(callback, state, cleaner, text, lang)

@router.callback_query(F.data.in_({"faq_refund", "faq_time", "faq_crypto"}))
async def faq_generic_answer(callback: CallbackQuery, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    is_admin = callback.from_user.id in config.ADMIN_IDS
    if not is_admin:
        await callback.answer()
        return
    text = get_text(lang, "faq.placeholder")
    await show_faq_answer(callback, state, cleaner, text, lang)

@router.message(FAQState.view_faq, F.text.in_(get_all_variants("common.back")))
async def back_to_faq_menu(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    await show_faq(message, state, cleaner, lang)
    await cleaner._safe_delete(message.bot, message.chat.id, message.message_id)
