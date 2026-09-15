"""Bot UI strings — en / ru / uz."""

from __future__ import annotations

from typing import Any

SUPPORTED = ("en", "ru", "uz")

FAQ_ITEM_IDS = ("buy", "delivery", "pay", "order", "referral")

MESSAGES: dict[str, dict[str, str]] = {
    "en": {
        "welcome_named": (
            "Hey, {name}! 👋\n\n"
            "Buy Stars, Premium and NFT — fast and for less"
        ),
        "welcome_anon": "Buy Stars, Premium and NFT — fast and for less",
        "btn_stars": "⭐ Buy Stars",
        "btn_gifts": "🎁 Gifts",
        "btn_open_app": "📱 Open StarPay",
        "btn_support": "🆘 Support",
        "btn_faq_back": "← FAQ",
        "help": (
            "<b>How StarPay works</b>\n\n"
            "1️⃣ Open the app\n"
            "2️⃣ Pick a section — Stars, Premium, or Gifts\n"
            "3️⃣ Enter recipient, amount and pay"
        ),
        "faq_intro": "<b>FAQ</b>\n\nPick a question 👇",
        "faq_btn_buy": "What can I buy?",
        "faq_q_buy": "What can I buy?",
        "faq_a_buy": "Stars for Telegram, Premium, Gifts and NFT gifts.",
        "faq_btn_delivery": "Where does it go?",
        "faq_q_delivery": "Where does delivery go?",
        "faq_a_delivery": (
            "Stars and Premium — to the @username you enter. "
            "Gifts and NFT — straight to Telegram."
        ),
        "faq_btn_pay": "How do I pay?",
        "faq_q_pay": "How do I pay?",
        "faq_a_pay": "By card (UZS) in the app. Amount and recipient are confirmed before payment.",
        "faq_btn_order": "Order stuck?",
        "faq_q_order": "Order stuck?",
        "faq_a_order": (
            "Open <b>Orders</b> in the app — status updates automatically. "
            "Still waiting? Contact support."
        ),
        "faq_btn_referral": "Referrals",
        "faq_q_referral": "How do referrals work?",
        "faq_a_referral": "Invite friends — earn a share of their purchases in Stars.",
        "not_configured": "⚠️ Mini App URL is not configured. Please try again later.",
        "access_restricted": "Access to StarPay is restricted. Contact support if you think this is a mistake.",
    },
    "ru": {
        "welcome_named": (
            "Привет, {name}! 👋\n\n"
            "Покупайте Stars, Premium и NFT, быстро и дешевле"
        ),
        "welcome_anon": "Покупайте Stars, Premium и NFT, быстро и дешевле",
        "btn_stars": "⭐ Купить Stars",
        "btn_gifts": "🎁 Подарки",
        "btn_open_app": "📱 Открыть StarPay",
        "btn_support": "🆘 Поддержка",
        "btn_faq_back": "← Назад",
        "help": (
            "<b>Как работает StarPay</b>\n\n"
            "1️⃣ Откройте приложение\n"
            "2️⃣ Выберите раздел — Stars, Premium, или Подарки\n"
            "3️⃣ Укажите получателя, сумму и оплатите"
        ),
        "faq_intro": "<b>Частые вопросы</b>\n\nВыберите раздел 👇",
        "faq_btn_buy": "Что можно купить?",
        "faq_q_buy": "Что можно купить?",
        "faq_a_buy": "Stars для Telegram, Premium, подарки и NFT-подарки.",
        "faq_btn_delivery": "Куда приходит покупка?",
        "faq_q_delivery": "Куда приходит покупка?",
        "faq_a_delivery": (
            "Stars и Premium — на указанный @username. "
            "Подарки и NFT — в Telegram."
        ),
        "faq_btn_pay": "Как оплатить?",
        "faq_q_pay": "Как оплатить?",
        "faq_a_pay": (
            "Картой (UZS) в приложении. Сумма и получатель подтверждаются перед оплатой."
        ),
        "faq_btn_order": "Заказ завис?",
        "faq_q_order": "Заказ завис?",
        "faq_a_order": (
            "Откройте <b>Заказы</b> в приложении — статус обновляется сам. "
            "Ждёте долго? Напишите в поддержку."
        ),
        "faq_btn_referral": "Рефералы",
        "faq_q_referral": "Как работают рефералы?",
        "faq_a_referral": "Приглашайте друзей — получайте процент с их покупок в Stars.",
        "not_configured": "⚠️ URL Mini App не настроен. Попробуйте позже.",
        "access_restricted": "Доступ к StarPay ограничен. Если это ошибка — напишите в поддержку.",
    },
    "uz": {
        "welcome_named": (
            "Salom, {name}! 👋\n\n"
            "Stars, Premium va NFT — tezroq va arzonroq"
        ),
        "welcome_anon": "Stars, Premium va NFT — tezroq va arzonroq",
        "btn_stars": "⭐ Stars sotib olish",
        "btn_gifts": "🎁 Sovg'alar",
        "btn_open_app": "📱 StarPay ni ochish",
        "btn_support": "🆘 Yordam",
        "btn_faq_back": "← Orqaga",
        "help": (
            "<b>StarPay qanday ishlaydi</b>\n\n"
            "1️⃣ Ilovani oching\n"
            "2️⃣ Bo'limni tanlang — Stars, Premium yoki Sovg'alar\n"
            "3️⃣ Qabul qiluvchi, summa va to'lov"
        ),
        "faq_intro": "<b>Tez-tez so'raladigan savollar</b>\n\nBo'limni tanlang 👇",
        "faq_btn_buy": "Nima sotib olish mumkin?",
        "faq_q_buy": "Nima sotib olish mumkin?",
        "faq_a_buy": "Telegram Stars, Premium, sovg'alar va NFT-sovg'alar.",
        "faq_btn_delivery": "Qayerga yetkaziladi?",
        "faq_q_delivery": "Qayerga yetkaziladi?",
        "faq_a_delivery": (
            "Stars va Premium — kiritilgan @username ga. "
            "Sovg'alar va NFT — Telegramga."
        ),
        "faq_btn_pay": "Qanday to'lash?",
        "faq_q_pay": "Qanday to'lash?",
        "faq_a_pay": (
            "Karta (UZS) orqali ilovada. Summa va qabul qiluvchi to'lovdan oldin tasdiqlanadi."
        ),
        "faq_btn_order": "Buyurtma qotib qoldimi?",
        "faq_q_order": "Buyurtma qotib qoldimi?",
        "faq_a_order": (
            "Ilovada <b>Buyurtmalar</b> ni oching — holat yangilanadi. "
            "Uzoq kutayapsizmi? Yordamga yozing."
        ),
        "faq_btn_referral": "Referallar",
        "faq_q_referral": "Referallar qanday ishlaydi?",
        "faq_a_referral": (
            "Do'stlarni taklif qiling — ularning xaridlaridan ulush oling."
        ),
        "not_configured": "⚠️ Mini App manzili sozlanmagan. Keyinroq urinib ko'ring.",
        "access_restricted": "StarPay ga kirish cheklangan. Xato deb o'ylasangiz — yordamga yozing.",
    },
}


def normalize_locale(language_code: str | None) -> str:
    raw = (language_code or "").strip().lower().replace("_", "-")
    if not raw:
        return "en"
    primary = raw.split("-", 1)[0]
    if primary in SUPPORTED:
        return primary
    return "en"


def t(locale: str, key: str, **kwargs: Any) -> str:
    lang = locale if locale in MESSAGES else "en"
    template = MESSAGES[lang].get(key) or MESSAGES["en"][key]
    return template.format(**kwargs) if kwargs else template


def display_name(first_name: str | None, last_name: str | None) -> str:
    parts = [p.strip() for p in [(first_name or ""), (last_name or "")] if p.strip()]
    return " ".join(parts)


def welcome_text(*, locale: str, first_name: str | None, last_name: str | None) -> str:
    name = display_name(first_name, last_name)
    if name:
        return t(locale, "welcome_named", name=name)
    return t(locale, "welcome_anon")


def faq_answer_text(locale: str, item_id: str) -> str:
    return f"<b>{t(locale, f'faq_q_{item_id}')}</b>\n\n{t(locale, f'faq_a_{item_id}')}"
