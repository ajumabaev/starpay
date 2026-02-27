from aiogram.fsm.state import State, StatesGroup

class BuyStarsState(StatesGroup):
    choose_recipient = State()
    enter_recipient_manual = State()
    choose_amount = State()
    enter_recipient = State() # If manual entry
    enter_amount = State()    # If custom amount
    confirm_order = State()
    order_created = State()

class OrdersState(StatesGroup):
    filter_selection = State()
    view_list = State()
    view_detail = State()

class SettingsState(StatesGroup):
    view_support = State()

class FAQState(StatesGroup):
    view_faq = State()

class LanguageState(StatesGroup):
    choose_lang = State()

class AdminConfigState(StatesGroup):
    waiting_value = State()

class AdminHumoAuthState(StatesGroup):
    waiting_phone = State()
    waiting_code = State()
    waiting_password = State()

class AdminUsersState(StatesGroup):
    waiting_search = State()

class AdminOrdersState(StatesGroup):
    waiting_search = State()

class AdminTransactionsState(StatesGroup):
    waiting_search = State()
