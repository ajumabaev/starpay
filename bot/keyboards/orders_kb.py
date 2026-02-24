from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot.locales.texts import get_text

def orders_filter_kb(lang: str = "en") -> InlineKeyboardMarkup:
    """
    Keyboard for filtering orders by status.
    """
    kb = [
        [
            InlineKeyboardButton(text=get_text(lang, "orders.all"), callback_data="orders_filter_all"),
            InlineKeyboardButton(text=get_text(lang, "orders.active"), callback_data="orders_filter_active")
        ],
        [
            InlineKeyboardButton(text=get_text(lang, "orders.completed"), callback_data="orders_filter_completed"),
            InlineKeyboardButton(text=get_text(lang, "orders.cancelled"), callback_data="orders_filter_cancelled")
        ],
        [InlineKeyboardButton(text=get_text(lang, "common.home"), callback_data="home")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=kb)

from bot.utils.pagination import get_pagination_buttons

def orders_list_kb(orders, page: int, total_pages: int, lang: str = "en") -> InlineKeyboardMarkup:
    """
    Dynamic keyboard listing orders with pagination.
    """
    builder = InlineKeyboardBuilder()
    
    # Emoji mapping for status
    status_emojis = {
        "pending": "⏳",
        "awaiting_payment": "💳",
        "paid": "🟢",
        "completed": "✅",
        "cancelled": "❌",
        "failed": "🚫"
    }

    if not orders:
        builder.button(text=get_text(lang, "orders.no_orders"), callback_data="noop")
    else:
        for order in orders:
            emoji = status_emojis.get(order.status, "❓")
            details = f"{emoji} #{order.id} | {order.stars_amount} ⭐"
            builder.button(text=details, callback_data=f"order_detail_{order.id}")

    # Adjust layout to 1 column
    builder.adjust(1)
    
    if total_pages > 1:
        nav_row = get_pagination_buttons(page, total_pages, "orders_page")
        builder.row(*nav_row)
    
    return builder.as_markup()

def order_detail_kb(order_id: int, status: str, lang: str = "en") -> InlineKeyboardMarkup:
    """
    Keyboard for order detail view.
    """
    kb = []
    
    # Only show Pay/Cancel if pending
    if status == "pending":
        kb.append([InlineKeyboardButton(text=get_text(lang, "buy.pay_now"), url="https://google.com")])
        kb.append([InlineKeyboardButton(text=get_text(lang, "orders.simulate_payment"), callback_data=f"order_simulate_pay_{order_id}")])
        kb.append([InlineKeyboardButton(text=get_text(lang, "buy.cancel_order"), callback_data=f"order_cancel_{order_id}")])
    
    kb.append([InlineKeyboardButton(text=get_text(lang, "common.back"), callback_data="orders_back_list")])
    
    return InlineKeyboardMarkup(inline_keyboard=kb)
