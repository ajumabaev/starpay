import asyncio
import logging
import os
import sys

import httpx
from aiogram import Bot, Dispatcher, F
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError, TelegramNetworkError
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery,
    ErrorEvent,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    User,
    WebAppInfo,
)

from i18n import FAQ_ITEM_IDS, SUPPORTED, faq_answer_text, normalize_locale, t, welcome_text

logger = logging.getLogger("starpay.bot")
logging.getLogger("httpx").setLevel(logging.WARNING)

API_BASE = os.getenv("API_INTERNAL_URL", "http://backend:8000/api").rstrip("/")
INTERNAL_SERVICE_TOKEN = os.getenv("INTERNAL_SERVICE_TOKEN", "")
PUBLIC_ORIGIN_FALLBACK = os.getenv("PUBLIC_ORIGIN", "http://127.0.0.1").rstrip("/")
BACKEND_RETRY_SECONDS = 2
BACKEND_MAX_ATTEMPTS = 15
CONFIG_POLL_SECONDS = 5
TELEGRAM_RETRY_SECONDS = 5
TELEGRAM_MAX_ATTEMPTS = 36

WEBAPP_PAGES = {
    "home": "/shop",
    "stars": "/stars",
    "gifts": "/gifts",
    "orders": "/orders/all",
    "rating": "/rating",
}

RUNTIME = {
    "config_version": 0,
    "bot_token": "",
    "webapp_url": PUBLIC_ORIGIN_FALLBACK,
    "support_url": "",
}

dp = Dispatcher()


def webapp_url() -> str:
    return (RUNTIME.get("webapp_url") or PUBLIC_ORIGIN_FALLBACK).rstrip("/")


def support_url() -> str:
    return (RUNTIME.get("support_url") or "").strip()


def webapp_origin() -> str:
    base = webapp_url()
    # Strip locale + /shop entry suffix so pages are /shop, /stars, /orders/all — not /shop/stars.
    strip_tails = (
        "/en/shop",
        "/ru/shop",
        "/uz/shop",
        "/en",
        "/ru",
        "/uz",
        "/shop",
    )
    for tail in strip_tails:
        if base.endswith(tail):
            return base[: -len(tail)].rstrip("/")
    return base.rstrip("/")


def webapp_page(locale: str, page_key: str) -> str:
    _ = locale  # URLs are locale-less; the frontend proxy resolves the locale.
    return f"{webapp_origin()}{WEBAPP_PAGES.get(page_key, '/shop')}"


def webapp_button(locale: str, page_key: str, label_key: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(
        text=t(locale, label_key),
        web_app=WebAppInfo(url=webapp_page(locale, page_key)),
    )


def start_keyboard(locale: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                webapp_button(locale, "stars", "btn_stars"),
                webapp_button(locale, "gifts", "btn_gifts"),
            ],
            [webapp_button(locale, "home", "btn_open_app")],
        ]
    )


def help_keyboard(locale: str) -> InlineKeyboardMarkup | None:
    url = support_url()
    if not url:
        return None
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=t(locale, "btn_support"), url=url)]]
    )


def faq_list_keyboard(locale: str) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=t(locale, f"faq_btn_{item_id}"), callback_data=f"faq:{item_id}")]
        for item_id in FAQ_ITEM_IDS
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def faq_answer_keyboard(locale: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=t(locale, "btn_faq_back"), callback_data="faq:list")]
        ]
    )


def apply_config_runtime(cfg: dict) -> None:
    url = (cfg.get("webapp_url") or "").strip().rstrip("/")
    if url:
        RUNTIME["webapp_url"] = url
    support = (cfg.get("support_url") or "").strip()
    if support != RUNTIME.get("support_url"):
        if support:
            logger.info("Support URL updated from backend")
        RUNTIME["support_url"] = support


def _internal_headers() -> dict[str, str]:
    return {"X-Internal-Token": INTERNAL_SERVICE_TOKEN}


async def fetch_config(client: httpx.AsyncClient) -> dict:
    response = await client.get(f"{API_BASE}/internal/bot-config", headers=_internal_headers())
    response.raise_for_status()
    return response.json()


async def report_username(client: httpx.AsyncClient, username: str) -> None:
    await client.post(
        f"{API_BASE}/internal/bot-identity",
        headers=_internal_headers(),
        json={"username": username},
    )


async def touch_user(
    client: httpx.AsyncClient,
    *,
    telegram_id: int,
    first_name: str,
    last_name: str,
    telegram_username: str,
    language_code: str,
    referral_code: str,
) -> dict:
    response = await client.post(
        f"{API_BASE}/internal/bot-user-touch",
        headers=_internal_headers(),
        json={
            "telegram_id": telegram_id,
            "first_name": first_name,
            "last_name": last_name,
            "telegram_username": telegram_username or "",
            "language_code": language_code,
            "referral_code": referral_code or None,
        },
    )
    response.raise_for_status()
    return response.json()


def user_locale(user: User | None) -> str:
    if user is None:
        return "en"
    return normalize_locale(user.language_code)


def referral_from_message(message: Message) -> str:
    if not message.text or " " not in message.text:
        return ""
    return message.text.split(" ", 1)[1].strip()


async def sync_user_profile(message: Message, referral_code: str = "") -> tuple[str, str, str, bool]:
    user = message.from_user
    if user is None:
        return "", "", "en", False

    first_name = user.first_name or ""
    last_name = user.last_name or ""
    locale = user_locale(user)
    is_blocked = False

    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            profile = await touch_user(
                client,
                telegram_id=user.id,
                first_name=first_name,
                last_name=last_name,
                telegram_username=user.username or "",
                language_code=user.language_code or "",
                referral_code=referral_code,
            )
            first_name = profile.get("telegram_first_name") or profile.get("first_name") or first_name
            last_name = profile.get("telegram_last_name") or profile.get("last_name") or last_name
            locale = normalize_locale(profile.get("locale") or user.language_code)
            is_blocked = bool(profile.get("is_blocked"))
        except httpx.HTTPStatusError as exc:
            logger.warning("bot-user-touch HTTP %s", exc.response.status_code)
        except httpx.RequestError as exc:
            logger.warning("bot-user-touch unreachable (%s)", exc.__class__.__name__)
        except Exception as exc:  # noqa: BLE001
            logger.warning("bot-user-touch failed: %s", exc)

    return first_name, last_name, locale, is_blocked


async def send_start(
    message: Message,
    *,
    locale: str,
    first_name: str,
    last_name: str,
    is_blocked: bool = False,
) -> None:
    if is_blocked:
        try:
            await message.answer(t(locale, "access_restricted"), reply_markup=help_keyboard(locale))
        except TelegramNetworkError as exc:
            logger.warning("Failed to send blocked /start (network): %s", exc)
        except TelegramAPIError as exc:
            logger.error("Failed to send blocked /start (api): %s", exc)
        return

    if not webapp_url():
        await message.answer(t(locale, "not_configured"))
        return

    text = welcome_text(locale=locale, first_name=first_name, last_name=last_name)
    try:
        await message.answer(text, reply_markup=start_keyboard(locale))
    except TelegramNetworkError as exc:
        logger.warning("Failed to send /start (network): %s", exc)
    except TelegramAPIError as exc:
        logger.error("Failed to send /start (api): %s", exc)


async def send_faq_list(message: Message, locale: str) -> None:
    await message.answer(
        t(locale, "faq_intro"),
        reply_markup=faq_list_keyboard(locale),
        parse_mode=ParseMode.HTML,
    )


@dp.errors()
async def on_error(event: ErrorEvent) -> bool:
    exc = event.exception
    update = event.update
    update_id = getattr(update, "update_id", None)
    chat_id = None
    try:
        msg = getattr(update, "message", None) or getattr(update, "callback_query", None)
        if msg is not None:
            chat = getattr(msg, "chat", None) or getattr(getattr(msg, "message", None), "chat", None)
            chat_id = getattr(chat, "id", None)
    except Exception:  # noqa: BLE001
        chat_id = None

    if isinstance(exc, TelegramNetworkError):
        logger.warning("Telegram network error update=%s chat=%s: %s", update_id, chat_id, exc)
        return True

    if isinstance(exc, TelegramAPIError):
        logger.error("Telegram API error update=%s chat=%s: %s", update_id, chat_id, exc)
        return True

    if isinstance(exc, httpx.HTTPStatusError):
        logger.error(
            "Backend HTTP %s on update=%s chat=%s: %s",
            exc.response.status_code,
            update_id,
            chat_id,
            exc,
        )
        return True

    if isinstance(exc, httpx.RequestError):
        logger.warning(
            "Backend unreachable on update=%s chat=%s (%s): %s",
            update_id,
            chat_id,
            exc.__class__.__name__,
            exc,
        )
        return True

    logger.exception("Unhandled bot error update=%s chat=%s", update_id, chat_id, exc_info=exc)
    return True


@dp.message(CommandStart())
async def cmd_start(message: Message) -> None:
    if message.from_user is None:
        return
    first_name, last_name, locale, is_blocked = await sync_user_profile(
        message, referral_from_message(message)
    )
    await send_start(
        message,
        locale=locale,
        first_name=first_name,
        last_name=last_name,
        is_blocked=is_blocked,
    )


@dp.message(Command("help"))
async def cmd_help(message: Message) -> None:
    if message.from_user is None:
        return
    locale = user_locale(message.from_user)
    keyboard = help_keyboard(locale)
    try:
        await message.answer(
            t(locale, "help"),
            reply_markup=keyboard,
            parse_mode=ParseMode.HTML,
        )
    except TelegramAPIError as exc:
        logger.error("Failed to answer /help: %s", exc)


@dp.message(Command("faq"))
async def cmd_faq(message: Message) -> None:
    if message.from_user is None:
        return
    locale = user_locale(message.from_user)
    try:
        await send_faq_list(message, locale)
    except TelegramAPIError as exc:
        logger.error("Failed to answer /faq: %s", exc)


@dp.callback_query(F.data == "faq:list")
async def on_faq_list_callback(callback: CallbackQuery) -> None:
    locale = user_locale(callback.from_user)
    try:
        await callback.answer()
        if callback.message is not None:
            await send_faq_list(callback.message, locale)
    except TelegramAPIError as exc:
        logger.error("Failed to show FAQ list: %s", exc)


@dp.callback_query(F.data.startswith("faq:"))
async def on_faq_item_callback(callback: CallbackQuery) -> None:
    if callback.data == "faq:list":
        return

    item_id = callback.data.removeprefix("faq:")
    if item_id not in FAQ_ITEM_IDS:
        await callback.answer()
        return

    locale = user_locale(callback.from_user)
    try:
        await callback.answer()
        if callback.message is not None:
            await callback.message.answer(
                faq_answer_text(locale, item_id),
                reply_markup=faq_answer_keyboard(locale),
                parse_mode=ParseMode.HTML,
            )
    except TelegramAPIError as exc:
        logger.error("Failed to answer FAQ item: %s", exc)


@dp.message(F.web_app_data)
async def on_webapp_data(message: Message) -> None:
    return


async def load_config(client: httpx.AsyncClient) -> dict:
    last_error: Exception | None = None
    for attempt in range(1, BACKEND_MAX_ATTEMPTS + 1):
        try:
            return await fetch_config(client)
        except httpx.HTTPStatusError as exc:
            logger.error(
                "Config fetch HTTP %s from %s — check INTERNAL_SERVICE_TOKEN matches backend .env",
                exc.response.status_code,
                API_BASE,
            )
            raise
        except httpx.RequestError as exc:
            last_error = exc
            if attempt < BACKEND_MAX_ATTEMPTS:
                logger.warning(
                    "Backend not reachable at %s (%s: %s) — retry %s/%s",
                    API_BASE,
                    exc.__class__.__name__,
                    exc,
                    attempt,
                    BACKEND_MAX_ATTEMPTS,
                )
                await asyncio.sleep(BACKEND_RETRY_SECONDS)
            else:
                break
    assert last_error is not None
    logger.error(
        "Backend still unreachable at %s after %s attempts.",
        API_BASE,
        BACKEND_MAX_ATTEMPTS,
    )
    raise last_error


async def wait_for_telegram(bot: Bot) -> User:
    last_error: Exception | None = None
    for attempt in range(1, TELEGRAM_MAX_ATTEMPTS + 1):
        try:
            return await bot.get_me()
        except TelegramNetworkError as exc:
            last_error = exc
            logger.warning(
                "Telegram unreachable (%s) — retry %s/%s in %ss",
                exc.__class__.__name__,
                attempt,
                TELEGRAM_MAX_ATTEMPTS,
                TELEGRAM_RETRY_SECONDS,
            )
            if attempt < TELEGRAM_MAX_ATTEMPTS:
                await asyncio.sleep(TELEGRAM_RETRY_SECONDS)
        except TelegramAPIError as exc:
            logger.error("Telegram API rejected get_me: %s", exc)
            raise
    assert last_error is not None
    raise last_error


async def watch_config_changes(bot: Bot) -> None:
    async with httpx.AsyncClient(timeout=10.0) as client:
        while True:
            await asyncio.sleep(CONFIG_POLL_SECONDS)
            try:
                cfg = await fetch_config(client)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Config poll failed: %s", exc)
                continue
            if not cfg.get("runnable"):
                logger.info("Bot disabled in admin — stopping.")
                await bot.session.close()
                sys.exit(0)
            apply_config_runtime(cfg)
            version = int(cfg.get("config_version") or 0)
            token = cfg.get("bot_token") or ""
            if version != RUNTIME["config_version"] or token != RUNTIME["bot_token"]:
                logger.info("Admin config changed (token/version) — restarting.")
                await bot.session.close()
                sys.exit(0)


async def bootstrap() -> None:
    async with httpx.AsyncClient(timeout=10.0) as client:
        cfg = await load_config(client)

    if not cfg.get("runnable") or not cfg.get("bot_token"):
        logger.info("Bot is off. Set a token in Django admin and press Start.")
        return

    bot_token = cfg["bot_token"]
    RUNTIME["bot_token"] = bot_token
    RUNTIME["config_version"] = int(cfg.get("config_version") or 0)
    apply_config_runtime(cfg)
    logger.info("Starting Telegram bot (WebApp origin: %s)", webapp_origin())

    bot = Bot(bot_token)
    watcher: asyncio.Task | None = None
    try:
        me = await wait_for_telegram(bot)
        username = me.username or ""
        async with httpx.AsyncClient(timeout=10.0) as client:
            try:
                await report_username(client, username)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to persist bot username: %s", exc)

        watcher = asyncio.create_task(watch_config_changes(bot), name="watch_config_changes")
        await dp.start_polling(bot)
    except TelegramNetworkError:
        logger.error(
            "Telegram still unreachable after %s attempts (DNS/network).",
            TELEGRAM_MAX_ATTEMPTS,
        )
        raise SystemExit(1) from None
    finally:
        if watcher is not None and not watcher.done():
            watcher.cancel()
            try:
                await watcher
            except asyncio.CancelledError:
                pass
        await bot.session.close()


if __name__ == "__main__":
    from logging_filters import RedactSensitiveFilter

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s"))
    handler.addFilter(RedactSensitiveFilter())
    root.handlers.clear()
    root.addHandler(handler)
    try:
        asyncio.run(bootstrap())
    except KeyboardInterrupt:
        logger.info("Bot stopped by signal")
    except SystemExit:
        raise
    except Exception:
        logger.exception("Bot crashed")
        raise SystemExit(1) from None
