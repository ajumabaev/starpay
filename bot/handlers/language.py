from aiogram import Router, F
from aiogram.types import Message, CallbackQuery, ReplyKeyboardRemove, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from bot.states import LanguageState
from bot.keyboards.inline import language_selection_kb
from bot.keyboards.reply import main_menu_kb, common_nav_kb
from bot.database.core import async_session_factory
from bot.database.models import User
from bot.services.cleaner import MessageCleaner
from bot.services.subscription import SubscriptionService
from bot.utils.msg import send_section
from sqlalchemy import update, select
from bot.locales.texts import get_text

router = Router()

@router.callback_query(LanguageState.choose_lang, F.data.startswith("lang_page_"))
async def change_lang_page(callback: CallbackQuery, cleaner: MessageCleaner, lang: str = "en"):
    page = int(callback.data.split("_")[2])
    await callback.message.edit_reply_markup(reply_markup=language_selection_kb(current_lang=lang, page=page))
    await cleaner.add(callback.message.chat.id, callback.message.message_id)

@router.callback_query(LanguageState.choose_lang, F.data.startswith("lang_"))
async def select_language(
    callback: CallbackQuery,
    state: FSMContext,
    cleaner: MessageCleaner,
    subscription_service: SubscriptionService,
):
    lang_code = callback.data.split("_")[1]
    user_id = callback.from_user.id
    
    # 1. Update Redis Cache immediately for instant middleware consistency
    redis = state.storage.redis
    cache_key = f"user_lang:{user_id}"
    try:
        await redis.set(cache_key, lang_code, ex=3600)
    except Exception:
        pass

    # 2. Answer immediately
    await callback.answer(get_text(lang_code, "settings.lang_changed"))
    await callback.message.delete()
    
    # 3. Update database
    async with async_session_factory() as session:
        result = await session.execute(select(User).where(User.id == user_id))
        user = result.scalars().first()
        
        if not user:
             user = User(
                id=user_id,
                username=callback.from_user.username,
                full_name=callback.from_user.full_name,
                language_code=lang_code 
             )
             session.add(user)
        else:
            user.language_code = lang_code
            
        await session.commit()
    
    # After saving language, immediately check subscription
    missing_channels = await subscription_service.check_user_subscription(user_id)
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
                            text=get_text(lang_code, "subscription.join_channel", name=name),
                            url=url
                        )
                    ])
                else:
                    kb_rows.append([
                        InlineKeyboardButton(
                            text=get_text(lang_code, "subscription.channel_fallback", id=index),
                            callback_data="noop"
                        )
                    ])
            except Exception:
                kb_rows.append([
                    InlineKeyboardButton(
                        text=get_text(lang_code, "subscription.channel_fallback", id=index),
                        callback_data="noop"
                    )
                ])
        kb_rows.append([InlineKeyboardButton(text=get_text(lang_code, "subscription.check_btn"), callback_data="check_subscription")])
        markup = InlineKeyboardMarkup(inline_keyboard=kb_rows)
        text = get_text(lang_code, "subscription.required")
        await callback.message.answer(text, parse_mode="HTML", reply_markup=markup)
    else:
        # If no subscription required, show welcome and main menu
        await send_section(
            callback.message,
            cleaner,
            get_text(lang_code, "start.welcome", user=callback.from_user.first_name),
            reply_markup=main_menu_kb(lang_code),
            parse_mode="HTML",
            section="main",
            force_purge=True,
            keep_source_message=False
        )
    await state.clear()
