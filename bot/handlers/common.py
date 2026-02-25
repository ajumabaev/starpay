from aiogram import Router, F
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, ChatMemberUpdated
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

@router.chat_member()
async def chat_member_update_handler(event: ChatMemberUpdated, subscription_service: SubscriptionService):
    """
    Listens for member updates in all chats where the bot is admin.
    If a user joins or leaves, we invalidate their subscription cache
    so the bot detects the change immediately on their next interaction.
    """
    # The person whose status changed is in event.new_chat_member.user
    user = event.new_chat_member.user
    user_id = user.id
    chat_id = event.chat.id
    
    # We only care about updates from our required channels
    valid_channels = await subscription_service.get_valid_channels()
    if chat_id not in valid_channels:
        return

    logger.debug(f"Smart Detector: Invalidation triggered for user {user_id} ({user.full_name}) in chat {chat_id}")
    await subscription_service.invalidate_user_cache(user_id)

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
    # Re-check subscription (force=True to bypass Redis cache)
    missing_channels = await subscription_service.check_user_subscription(callback.from_user.id, force=True)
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


