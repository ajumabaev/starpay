from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from bot.locales.texts import get_text
from bot.utils.pagination import Paginator, get_pagination_buttons
from aiogram.utils.keyboard import InlineKeyboardBuilder

def faq_kb(lang: str = "en", page: int = 1, is_admin: bool = False) -> InlineKeyboardMarkup:
    # Keys for questions
    all_questions = [
        (get_text(lang, "faq.q_what_is"), "faq_what_is"),
        (get_text(lang, "faq.q_how_to_buy"), "faq_how_to_buy"),
        (get_text(lang, "faq.q_safety"), "faq_safety"),
        (get_text(lang, "faq.q_refund"), "faq_refund"),
        (get_text(lang, "faq.q_time"), "faq_time"),
        (get_text(lang, "faq.q_crypto"), "faq_crypto")
    ]
    
    if is_admin:
        questions = all_questions
    else:
        # Only show questions that have real answers for clients
        allowed_callbacks = {"faq_what_is", "faq_how_to_buy", "faq_safety"}
        questions = [(label, cb) for (label, cb) in all_questions if cb in allowed_callbacks]
    
    paginator = Paginator(questions, page, per_page=4)
    builder = InlineKeyboardBuilder()
    
    for label, callback in paginator.get_page_items():
        builder.button(text=label, callback_data=callback)
        
    builder.adjust(1)
    
    # Add navigation row
    if paginator.total_pages > 1:
        nav_row = get_pagination_buttons(page, paginator.total_pages, "faq_page")
        builder.row(*nav_row)
    
    return builder.as_markup()

def language_selection_kb(current_lang: str = None, page: int = 1) -> InlineKeyboardMarkup:
    languages = [
        ("🇬🇧 English", "lang_en", "en"),
        ("🇷🇺 Русский", "lang_ru", "ru"),
        ("🇺🇿 O'zbekcha", "lang_uz", "uz")
    ]
    
    paginator = Paginator(languages, page, per_page=5) 
    builder = InlineKeyboardBuilder()
    
    for label, callback, code in paginator.get_page_items():
        if current_lang == code:
            label = f"{label} ✅"
        builder.button(text=label, callback_data=callback)
        
    builder.adjust(1)
    
    # Add navigation row
    if paginator.total_pages > 1:
        nav_row = get_pagination_buttons(page, paginator.total_pages, "lang_page")
        builder.row(*nav_row)
    
    return builder.as_markup()

def faq_back_kb(lang: str = "en") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=get_text(lang, "faq.back_to"), callback_data="faq_menu")]])

# Buying Flow Keyboards

def recipient_kb(lang: str = "en") -> InlineKeyboardMarkup:
    # Only for hybrid/fallback if needed
    kb = [
        [InlineKeyboardButton(text=get_text(lang, "buy.choose_user"), callback_data="buy_recipient_choose")],
        [InlineKeyboardButton(text=get_text(lang, "buy.continue"), callback_data="buy_recipient_continue")],
        [InlineKeyboardButton(text=get_text(lang, "common.cancel"), callback_data="buy_cancel")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=kb)

from bot.utils.pagination import Paginator, get_pagination_buttons
from aiogram.utils.keyboard import InlineKeyboardBuilder

def amount_options_kb(steps: list[int], page: int = 1) -> InlineKeyboardMarkup:
    from bot.utils.msg import format_number
    packages = [(v, f"{format_number(v)} ⭐️") for v in steps]

    paginator = Paginator(packages, page, per_page=4)
    builder = InlineKeyboardBuilder()

    for amount, label in paginator.get_page_items():
        builder.button(text=label, callback_data=f"buy_amount_{amount}")

    builder.adjust(2)  # 2 columns

    # Add navigation row
    if paginator.total_pages > 1:
        nav_row = get_pagination_buttons(page, paginator.total_pages, "buy_page")
        builder.row(*nav_row)

    return builder.as_markup()

def confirm_kb(lang: str = "en") -> InlineKeyboardMarkup:
    kb = [
        [InlineKeyboardButton(text=get_text(lang, "buy.confirm_btn"), callback_data="buy_confirm")],
        [InlineKeyboardButton(text=get_text(lang, "common.back"), callback_data="buy_back"), InlineKeyboardButton(text=get_text(lang, "common.cancel"), callback_data="buy_cancel")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=kb)

def payment_kb(order_id: int, lang: str = "en") -> InlineKeyboardMarkup:
    # Placeholder for payment link
    kb = [
        [InlineKeyboardButton(text=get_text(lang, "buy.pay_now"), url="https://google.com")], # TODO: Replace with real payment link
        [InlineKeyboardButton(text=get_text(lang, "buy.cancel_order"), callback_data=f"order_cancel_{order_id}")],
        [InlineKeyboardButton(text=get_text(lang, "common.home"), callback_data="home")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=kb)

def cancel_kb(lang: str = "en") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=get_text(lang, "common.home"), callback_data="home")]
    ])
