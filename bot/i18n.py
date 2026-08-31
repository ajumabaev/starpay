"""Bot UI strings — en / ru / uz."""

from __future__ import annotations

from typing import Any

SUPPORTED = ("en", "ru", "uz")

MESSAGES: dict[str, dict[str, str]] = {
    "en": {
        "welcome_named": (
            "⭐ <b>StarPay</b>\n\n"
            "Hey, {name}! 👋\n\n"
            "Buy Telegram <b>Stars</b>, <b>Premium</b> and <b>Gifts</b> — quick and secure.\n\n"
            "Pick a section below 👇"
        ),
        "welcome_anon": (
            "⭐ <b>StarPay</b>\n\n"
            "Buy Telegram <b>Stars</b>, <b>Premium</b> and <b>Gifts</b> — quick and secure.\n\n"
            "Pick a section below 👇"
        ),
        "btn_stars": "⭐ Buy Stars",
        "btn_premium": "💎 Premium",
        "btn_gifts": "🎁 Gifts",
        "btn_nfts": "🖼 NFT Market",
        "btn_orders": "📦 My orders",
        "btn_rewards": "🎯 Rewards",
        "btn_balance": "💰 Balance",
        "btn_referral": "🤝 Referrals",
        "btn_open_app": "📱 Open StarPay",
        "btn_faq": "❓ FAQ",
        "btn_support": "🆘 Support",
        "help": (
            "ℹ️ <b>How StarPay works</b>\n\n"
            "1️⃣ Tap a section — Stars, Premium, Gifts or NFT.\n"
            "2️⃣ The Mini App opens on the right page.\n"
            "3️⃣ Enter recipient, amount and pay.\n\n"
            "📦 <b>Orders</b> — track status anytime.\n"
            "🎯 <b>Rewards</b> — earn Stars from tasks & referrals.\n"
            "💰 <b>Balance</b> — bonus Stars from rewards.\n\n"
            "Need the menu again? Send /menu"
        ),
        "faq": (
            "❓ <b>FAQ</b>\n\n"
            "<b>What can I buy?</b>\n"
            "Stars for Telegram, Premium subscription, Telegram Gifts and NFT gifts.\n\n"
            "<b>Where does delivery go?</b>\n"
            "Stars and Premium — to the @username you enter. Gifts — straight to Telegram.\n\n"
            "<b>How do I pay?</b>\n"
            "Card (UZS) in the Mini App. Amount and recipient are confirmed before payment.\n\n"
            "<b>Order stuck?</b>\n"
            "Open <b>My orders</b> — status updates automatically. Still waiting? Tap Support.\n\n"
            "<b>Referrals</b>\n"
            "Invite friends — earn a share of their purchases in Stars."
        ),
        "cmd_start": "Welcome & menu",
        "cmd_menu": "Show menu",
        "cmd_help": "How it works",
        "cmd_faq": "Common questions",
        "not_configured": "⚠️ Mini App URL is not configured. Please try again later.",
        "menu_hint": "👇 Choose a section:",
    },
    "ru": {
        "welcome_named": (
            "⭐ <b>StarPay</b>\n\n"
            "Привет, {name}! 👋\n\n"
            "Покупайте <b>Stars</b>, <b>Premium</b> и <b>подарки</b> — быстро и безопасно.\n\n"
            "Выберите раздел 👇"
        ),
        "welcome_anon": (
            "⭐ <b>StarPay</b>\n\n"
            "Покупайте <b>Stars</b>, <b>Premium</b> и <b>подарки</b> — быстро и безопасно.\n\n"
            "Выберите раздел 👇"
        ),
        "btn_stars": "⭐ Купить Stars",
        "btn_premium": "💎 Premium",
        "btn_gifts": "🎁 Подарки",
        "btn_nfts": "🖼 NFT маркет",
        "btn_orders": "📦 Мои заказы",
        "btn_rewards": "🎯 Награды",
        "btn_balance": "💰 Баланс",
        "btn_referral": "🤝 Рефералы",
        "btn_open_app": "📱 Открыть StarPay",
        "btn_faq": "❓ FAQ",
        "btn_support": "🆘 Поддержка",
        "help": (
            "ℹ️ <b>Как работает StarPay</b>\n\n"
            "1️⃣ Нажмите раздел — Stars, Premium, подарки или NFT.\n"
            "2️⃣ Откроется Mini App на нужной странице.\n"
            "3️⃣ Укажите получателя, сумму и оплатите.\n\n"
            "📦 <b>Заказы</b> — статус в любой момент.\n"
            "🎯 <b>Награды</b> — Stars за задания и рефералов.\n"
            "💰 <b>Баланс</b> — бонусные Stars с наград.\n\n"
            "Нужно меню снова? Отправьте /menu"
        ),
        "faq": (
            "❓ <b>Частые вопросы</b>\n\n"
            "<b>Что можно купить?</b>\n"
            "Stars для Telegram, Premium, подарки и NFT-подарки.\n\n"
            "<b>Куда приходит покупка?</b>\n"
            "Stars и Premium — на указанный @username. Подарки — в Telegram.\n\n"
            "<b>Как оплатить?</b>\n"
            "Картой (UZS) в Mini App. Сумма и получатель — перед оплатой.\n\n"
            "<b>Заказ завис?</b>\n"
            "Откройте <b>Мои заказы</b> — статус обновляется сам. Ждёте долго? Нажмите Поддержка.\n\n"
            "<b>Рефералы</b>\n"
            "Приглашайте друзей — получайте процент с их покупок в Stars."
        ),
        "cmd_start": "Приветствие и меню",
        "cmd_menu": "Показать меню",
        "cmd_help": "Как это работает",
        "cmd_faq": "Частые вопросы",
        "not_configured": "⚠️ URL Mini App не настроен. Попробуйте позже.",
        "menu_hint": "👇 Выберите раздел:",
    },
    "uz": {
        "welcome_named": (
            "⭐ <b>StarPay</b>\n\n"
            "Salom, {name}! 👋\n\n"
            "<b>Stars</b>, <b>Premium</b> va <b>sovg'alar</b> — tez va xavfsiz xarid.\n\n"
            "Bo'limni tanlang 👇"
        ),
        "welcome_anon": (
            "⭐ <b>StarPay</b>\n\n"
            "<b>Stars</b>, <b>Premium</b> va <b>sovg'alar</b> — tez va xavfsiz xarid.\n\n"
            "Bo'limni tanlang 👇"
        ),
        "btn_stars": "⭐ Stars sotib olish",
        "btn_premium": "💎 Premium",
        "btn_gifts": "🎁 Sovg'alar",
        "btn_nfts": "🖼 NFT bozor",
        "btn_orders": "📦 Buyurtmalarim",
        "btn_rewards": "🎯 Mukofotlar",
        "btn_balance": "💰 Balans",
        "btn_referral": "🤝 Referallar",
        "btn_open_app": "📱 StarPay ni ochish",
        "btn_faq": "❓ FAQ",
        "btn_support": "🆘 Yordam",
        "help": (
            "ℹ️ <b>StarPay qanday ishlaydi</b>\n\n"
            "1️⃣ Bo'limni bosing — Stars, Premium, sovg'alar yoki NFT.\n"
            "2️⃣ Mini App kerakli sahifada ochiladi.\n"
            "3️⃣ Qabul qiluvchi, summa va to'lov.\n\n"
            "📦 <b>Buyurtmalar</b> — holat har doim ko'rinadi.\n"
            "🎯 <b>Mukofotlar</b> — topshiriq va referallardan Stars.\n"
            "💰 <b>Balans</b> — mukofotlardan bonus Stars.\n\n"
            "Menyu kerakmi? /menu yuboring"
        ),
        "faq": (
            "❓ <b>Tez-tez so'raladigan savollar</b>\n\n"
            "<b>Nima sotib olish mumkin?</b>\n"
            "Telegram Stars, Premium, sovg'alar va NFT-sovg'alar.\n\n"
            "<b>Qayerga yetkaziladi?</b>\n"
            "Stars va Premium — kiritilgan @username ga. Sovg'alar — Telegramga.\n\n"
            "<b>Qanday to'lash?</b>\n"
            "Karta (UZS) orqali Mini App da. Summa va qabul qiluvchi — to'lovdan oldin.\n\n"
            "<b>Buyurtma qotib qoldimi?</b>\n"
            "<b>Buyurtmalarim</b> ni oching — holat yangilanadi. Uzoq kutayapsizmi? Yordamni bosing.\n\n"
            "<b>Referallar</b>\n"
            "Do'stlarni taklif qiling — ularning xaridlaridan ulush oling."
        ),
        "cmd_start": "Salomlashish va menyu",
        "cmd_menu": "Menyuni ko'rsatish",
        "cmd_help": "Qanday ishlaydi",
        "cmd_faq": "Savollar",
        "not_configured": "⚠️ Mini App manzili sozlanmagan. Keyinroq urinib ko'ring.",
        "menu_hint": "👇 Bo'limni tanlang:",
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


def welcome_text(*, locale: str, first_name: str | None) -> str:
    name = (first_name or "").strip()
    if name:
        return t(locale, "welcome_named", name=name)
    return t(locale, "welcome_anon")
