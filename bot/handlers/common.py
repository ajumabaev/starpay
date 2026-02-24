from aiogram import Router, F
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from bot.keyboards.reply import main_menu_kb, common_nav_kb
from bot.config import config
import logging

from bot.services.cleaner import MessageCleaner
from bot.utils.msg import send_section
from bot.services.subscription import SubscriptionService

router = Router()

logger = logging.getLogger(__name__)

from bot.locales.texts import get_text, get_all_variants

@router.callback_query(F.data == "home")
async def home_nav(callback: CallbackQuery, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    await state.clear()
    await send_section(
        callback.message,
        cleaner,
        get_text(lang, "start.welcome", user=callback.from_user.first_name),
        reply_markup=main_menu_kb(lang),
        parse_mode="HTML",
        keep_source_message=False,
        section="home_menu",
        force_purge=True
    )
    await callback.answer() 

@router.message(F.text.in_(get_all_variants("common.home")))
async def home_text_nav(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    await state.clear()
    await send_section(
        message,
        cleaner,
        get_text(lang, "start.welcome", user=message.from_user.first_name),
        reply_markup=main_menu_kb(lang),
        parse_mode="HTML",
        keep_source_message=True,
        section="home_menu",
        force_purge=True
    ) 


@router.callback_query(F.data == "check_subscription")
async def check_subscription_cb(callback: CallbackQuery, state: FSMContext, cleaner: MessageCleaner, subscription_service: SubscriptionService, lang: str = "en"):
    # 1. Invalidate Cache immediately on manual click
    redis = state.storage.redis
    cache_key = f"sub:user:{callback.from_user.id}:all_ok"
    try:
        await redis.delete(cache_key)
    except Exception:
        pass
    
    # 2. Re-check subscription
    missing_channels = await subscription_service.check_user_subscription(callback.from_user.id)
    if missing_channels:
        kb_rows = []
        for index, chat_id in enumerate(missing_channels, start=1):
            try:
                chat = await subscription_service.bot.get_chat(chat_id)
                name = chat.title or chat.username or str(chat_id)
                if chat.username:
                    handle = chat.username.lstrip("@")
                    url = f"https://t.me/{handle}"
                else:
                    url = None
                if url:
                    kb_rows.append([
                        InlineKeyboardButton(
                            text=get_text(lang, "subscription.join_channel", name=name),
                            url=url
                        )
                    ])
                else:
                    kb_rows.append([
                        InlineKeyboardButton(
                            text=get_text(lang, "subscription.channel_fallback", id=index),
                            callback_data="noop"
                        )
                    ])
            except Exception:
                kb_rows.append([
                    InlineKeyboardButton(
                        text=get_text(lang, "subscription.channel_fallback", id=index),
                        callback_data="noop"
                    )
                ])
        kb_rows.append([InlineKeyboardButton(text=get_text(lang, "subscription.check_btn"), callback_data="check_subscription")])
        markup = InlineKeyboardMarkup(inline_keyboard=kb_rows)
        text = get_text(lang, "subscription.required")
        await callback.answer(get_text(lang, "subscription.still_missing"), show_alert=True)
        if callback.message:
            await callback.message.answer(text, parse_mode="HTML", reply_markup=markup)
        return
    await callback.answer(get_text(lang, "subscription.thanks"))
    if callback.message:
        try:
            await callback.message.delete()
        except Exception as e:
            logger.exception(f"Failed to delete subscription prompt message: {e}")
        await send_section(
            callback.message,
            cleaner,
            get_text(lang, "start.welcome", user=callback.from_user.first_name),
            reply_markup=main_menu_kb(lang),
            parse_mode="HTML",
            section="start_menu",
            force_purge=True,
            keep_source_message=False,
        )


