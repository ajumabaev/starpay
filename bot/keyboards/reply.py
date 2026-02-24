from aiogram.types import ReplyKeyboardMarkup, KeyboardButton
from bot.locales.texts import get_text

def main_menu_kb(lang: str = "en") -> ReplyKeyboardMarkup:
    kb = [
        [KeyboardButton(text=get_text(lang, "menu.buy")), KeyboardButton(text=get_text(lang, "menu.orders"))],
        [KeyboardButton(text=get_text(lang, "menu.settings")), KeyboardButton(text=get_text(lang, "menu.faq"))]
    ]
    return ReplyKeyboardMarkup(
        keyboard=kb,
        resize_keyboard=True,
        input_field_placeholder=get_text(lang, "common.input_main_menu_placeholder")
    )

def settings_menu_kb(lang: str = "en") -> ReplyKeyboardMarkup:
    kb = [
        [KeyboardButton(text=get_text(lang, "menu.language")), KeyboardButton(text=get_text(lang, "menu.support"))],
        [KeyboardButton(text=get_text(lang, "common.home"))]
    ]
    return ReplyKeyboardMarkup(
        keyboard=kb,
        resize_keyboard=True,
        input_field_placeholder=get_text(lang, "common.input_settings_placeholder")
    )

def settings_sub_nav_kb(lang: str = "en") -> ReplyKeyboardMarkup:
    kb = [
        [KeyboardButton(text=get_text(lang, "common.back")), KeyboardButton(text=get_text(lang, "common.home"))]
    ]
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

from aiogram.types import KeyboardButtonRequestUsers

def request_user_kb(lang: str = "en") -> ReplyKeyboardMarkup:
    """
    Keyboard to request a user.
    """
    kb = [
        [KeyboardButton(text=get_text(lang, "buy.choose_user"), request_users=KeyboardButtonRequestUsers(request_id=1, user_is_bot=False))],
        [KeyboardButton(text=get_text(lang, "common.cancel"))]
    ]
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True, one_time_keyboard=True)

def buy_recipient_kb(lang: str = "en", show_me_btn: bool = False) -> ReplyKeyboardMarkup:
    # Row 1: Choose User (Native)
    # Row 2: Me (Optional)
    # Row 3: Continue
    # Row 4: Cancel
    kb = []
    
    # Direct Native Request
    kb.append([KeyboardButton(text=get_text(lang, "buy.continue"), )])
    
    if show_me_btn:
        kb.append([KeyboardButton(text=get_text(lang, "buy.select_me"))])
    kb.append([KeyboardButton(
        text=get_text(lang, "buy.choose_user"), 
        request_users=KeyboardButtonRequestUsers(request_id=1, user_is_bot=False)
    )])
    kb.append([KeyboardButton(text=get_text(lang, "common.cancel"))])
    
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

def buy_amount_kb(lang: str = "en") -> ReplyKeyboardMarkup:
    kb = [
        [KeyboardButton(text=get_text(lang, "buy.custom_amount"))],
        [KeyboardButton(text=get_text(lang, "common.back")), KeyboardButton(text=get_text(lang, "common.cancel"))]
    ]
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

def buy_confirm_kb(lang: str = "en") -> ReplyKeyboardMarkup:
    kb = [
        [KeyboardButton(text=get_text(lang, "buy.confirm_btn"))],
        [KeyboardButton(text=get_text(lang, "common.back")), KeyboardButton(text=get_text(lang, "common.cancel"))]
    ]
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

def common_nav_kb(lang: str = "en", include_home: bool = True) -> ReplyKeyboardMarkup:
    kb = []
    if include_home:
        kb.append([KeyboardButton(text=get_text(lang, "common.home"))])
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

def cancel_home_kb(lang: str = "en") -> ReplyKeyboardMarkup:
    kb = [
        [KeyboardButton(text=get_text(lang, "common.home"))]
    ]
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

def buy_custom_amount_kb(lang: str = "en") -> ReplyKeyboardMarkup:
    kb = [
        [KeyboardButton(text=get_text(lang, "common.back")), KeyboardButton(text=get_text(lang, "common.cancel"))]
    ]
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

def orders_menu_kb(lang: str = "en") -> ReplyKeyboardMarkup:
    kb = [
        [KeyboardButton(text=get_text(lang, "orders.all")), KeyboardButton(text=get_text(lang, "orders.active"))],
        [KeyboardButton(text=get_text(lang, "orders.completed")), KeyboardButton(text=get_text(lang, "orders.cancelled"))],
        [KeyboardButton(text=get_text(lang, "common.home"))]
    ]
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

def orders_list_nav_kb(lang: str = "en") -> ReplyKeyboardMarkup:
    kb = [
        [KeyboardButton(text=get_text(lang, "common.back")), KeyboardButton(text=get_text(lang, "common.home"))]
    ]
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

def faq_nav_kb(lang: str = "en") -> ReplyKeyboardMarkup:
    kb = [
        [KeyboardButton(text=get_text(lang, "common.back")), KeyboardButton(text=get_text(lang, "common.home"))]
    ]
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

def order_detail_kb(status: str, lang: str = "en", show_back: bool = True, show_home: bool = True) -> ReplyKeyboardMarkup:
    kb = []
    if status in ("pending", "awaiting_payment"):
        kb.append([KeyboardButton(text=get_text(lang, "buy.pay_now"))])
        kb.append([KeyboardButton(text=get_text(lang, "buy.cancel_order"))])
    
    row = []
    if show_back:
        row.append(KeyboardButton(text=get_text(lang, "common.back")))
    if show_home:
        row.append(KeyboardButton(text=get_text(lang, "common.home")))
    kb.append(row)
    
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

def cancel_confirm_kb(lang: str = "en") -> ReplyKeyboardMarkup:
    kb = [
        [KeyboardButton(text=get_text(lang, "common.yes")), KeyboardButton(text=get_text(lang, "common.no"))]
    ]
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)

def payment_kb(lang: str = "en") -> ReplyKeyboardMarkup:
    kb = [
        [KeyboardButton(text=get_text(lang, "common.back")), KeyboardButton(text=get_text(lang, "common.home"))]
    ]
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)
