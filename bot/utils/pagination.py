import math
from aiogram.types import InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder

class Paginator:
    def __init__(self, items: list, page: int = 1, per_page: int = 5):
        self.items = items
        self.page = page
        self.per_page = per_page
        self.total_items = len(items)
        self.total_pages = math.ceil(self.total_items / self.per_page)

    def get_page_items(self):
        start = (self.page - 1) * self.per_page
        end = start + self.per_page
        return self.items[start:end]

    def has_next(self):
        return self.page < self.total_pages

    def has_prev(self):
        return self.page > 1

def get_pagination_buttons(current_page: int, total_pages: int, callback_prefix: str) -> list[InlineKeyboardButton]:
    """
    Returns a list of inline buttons for pagination: [Prev] [Current/Total] [Next]
    callback_prefix should be unique, e.g. "orders_page" or "buy_page"
    Callbacks will be: f"{callback_prefix}_{page_number}"
    """
    buttons = []
    
    # Previous Button
    if current_page > 1:
        buttons.append(InlineKeyboardButton(text="⬅️", callback_data=f"{callback_prefix}_{current_page - 1}"))
    else:
        buttons.append(InlineKeyboardButton(text=" ", callback_data="noop")) # Placeholder

    # Counter
    buttons.append(InlineKeyboardButton(text=f"{current_page}/{total_pages}", callback_data="noop"))

    # Next Button
    if current_page < total_pages:
        buttons.append(InlineKeyboardButton(text="➡️", callback_data=f"{callback_prefix}_{current_page + 1}"))
    else:
        buttons.append(InlineKeyboardButton(text=" ", callback_data="noop")) # Placeholder
        
    return buttons
