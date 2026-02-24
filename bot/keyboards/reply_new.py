from aiogram.types import ReplyKeyboardMarkup, KeyboardButton
from bot.locales.texts import get_text

def payment_kb(lang: str = "en", include_home: bool = True) -> ReplyKeyboardMarkup:
    """
    Keyboard for payment instructions screen with Back and Home.
    """
    kb = [
        [KeyboardButton(text=get_text(lang, "common.back"))],
        [KeyboardButton(text=get_text(lang, "common.home"))]
    ]
    return ReplyKeyboardMarkup(keyboard=kb, resize_keyboard=True)
