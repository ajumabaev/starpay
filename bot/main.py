import asyncio
import logging
import os
import sys

import httpx
from aiogram import Bot, Dispatcher, F
from aiogram.exceptions import TelegramAPIError, TelegramNetworkError
from aiogram.filters import CommandStart
from aiogram.types import ErrorEvent, InlineKeyboardButton, InlineKeyboardMarkup, Message, User, WebAppInfo

from i18n import normalize_locale, t, welcome_text

logger = logging.getLogger("starpay.bot")
logging.getLogger("httpx").setLevel(logging.WARNING)

API_BASE = os.getenv("API_INTERNAL_URL", "http://backend:8000/api").rstrip("/")
INTERNAL_SERVICE_TOKEN = os.getenv("INTERNAL_SERVICE_TOKEN", "")
# Fallback only — live WebApp URL comes from backend /internal/bot-config (PUBLIC_ORIGIN).
PUBLIC_ORIGIN_FALLBACK = os.getenv("PUBLIC_ORIGIN", "http://127.0.0.1").rstrip("/")
BACKEND_RETRY_SECONDS = 2
BACKEND_MAX_ATTEMPTS = 15
CONFIG_POLL_SECONDS = 5
TELEGRAM_RETRY_SECONDS = 5
TELEGRAM_MAX_ATTEMPTS = 36  # ~3 minutes of DNS/network blips

RUNTIME = {
    "config_version": 0,
    "bot_token": "",
    "webapp_url": PUBLIC_ORIGIN_FALLBACK,
}

dp = Dispatcher()


def webapp_url() -> str:
    return (RUNTIME.get("webapp_url") or PUBLIC_ORIGIN_FALLBACK).rstrip("/")


def apply_config_runtime(cfg: dict) -> None:
    """Apply pollable fields. WebApp URL updates live; token/version changes restart."""
    url = (cfg.get("webapp_url") or "").strip().rstrip("/")
    if url and url != RUNTIME.get("webapp_url"):
        logger.info("WebApp URL updated from backend: %s -> %s", RUNTIME.get("webapp_url"), url)
        RUNTIME["webapp_url"] = url
    elif url:
        RUNTIME["webapp_url"] = url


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
    """Persist language/name (and timezone later if available) before sending /start UI."""
    response = await client.post(
        f"{API_BASE}/internal/bot-user-touch",
        headers=_internal_headers(),
        json={
            "telegram_id": telegram_id,
            "first_name": first_name,
            "last_name": last_name,
            "telegram_username": telegram_username or None,
            "language_code": language_code,
            "referral_code": referral_code or None,
        },
    )
    response.raise_for_status()
    return response.json()


@dp.errors()
async def on_error(event: ErrorEvent) -> bool:
    """Swallow handler failures so one bad update does not kill polling."""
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
        logger.warning(
            "Telegram network error update=%s chat=%s: %s",
            update_id,
            chat_id,
            exc,
        )
        return True

    if isinstance(exc, TelegramAPIError):
        logger.error(
            "Telegram API error update=%s chat=%s: %s",
            update_id,
            chat_id,
            exc,
        )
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

    logger.exception(
        "Unhandled bot error update=%s chat=%s",
        update_id,
        chat_id,
        exc_info=exc,
    )
    return True


@dp.message(CommandStart())
async def cmd_start(message: Message) -> None:
    user = message.from_user
    if user is None:
        return

    args = ""
    if message.text and " " in message.text:
        args = message.text.split(" ", 1)[1]
    referral_code = args.strip()

    first_name = user.first_name or ""
    last_name = user.last_name or ""
    telegram_username = user.username or ""
    language_code = user.language_code or ""
    # UI language follows Telegram client language (en/ru/uz).
    locale = normalize_locale(language_code)

    # Collect missing profile data first (locale from Telegram; timezone arrives via WebApp).
    async with httpx.AsyncClient(timeout=10.0) as client:
        try:
            profile = await touch_user(
                client,
                telegram_id=user.id,
                first_name=first_name,
                last_name=last_name,
                telegram_username=telegram_username,
                language_code=language_code,
                referral_code=referral_code,
            )
            first_name = profile.get("first_name") or first_name
            last_name = profile.get("last_name") or last_name
        except httpx.HTTPStatusError as exc:
            logger.warning(
                "bot-user-touch HTTP %s, using Telegram payload only",
                exc.response.status_code,
            )
        except httpx.RequestError as exc:
            logger.warning(
                "bot-user-touch backend unreachable (%s), using Telegram payload only",
                exc.__class__.__name__,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("bot-user-touch failed, using Telegram payload only: %s", exc)

    url = webapp_url()
    if not url:
        await message.answer(t(locale, "not_configured"))
        return

    text = welcome_text(locale=locale, first_name=first_name, last_name=last_name)
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=t(locale, "open_app"), web_app=WebAppInfo(url=url))]]
    )
    try:
        await message.answer(text, reply_markup=keyboard)
    except TelegramNetworkError as exc:
        logger.warning("Failed to answer /start (network): %s", exc)
    except TelegramAPIError as exc:
        logger.error("Failed to answer /start (api): %s", exc)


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
        "Backend still unreachable at %s after %s attempts. "
        "Bot must share Docker network with backend (expected starpay_default).",
        API_BASE,
        BACKEND_MAX_ATTEMPTS,
    )
    raise last_error


async def wait_for_telegram(bot: Bot) -> User:
    """Retry get_me through transient DNS / TLS / connectivity failures."""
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
        logger.info(
            "Bot is off. Set a token in Django admin and press Start."
        )
        return

    bot_token = cfg["bot_token"]
    RUNTIME["bot_token"] = bot_token
    RUNTIME["config_version"] = int(cfg.get("config_version") or 0)
    apply_config_runtime(cfg)
    logger.info("Starting Telegram bot (WebApp URL: %s)", webapp_url())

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
            "Telegram still unreachable after %s attempts (DNS/network). "
            "Exiting so the container can retry.",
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
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
    )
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
