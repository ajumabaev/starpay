from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery
from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from sqlalchemy import select, func, text
from datetime import datetime, timedelta
from bot.utils.time_utils import get_local_time, format_local_time
import aiohttp
import logging

from bot.config import config
from bot.database.core import async_session_factory
from bot.database.models import Order, User, Transaction
from bot.services.fragment import fragment_service
from bot.services.p2p import get_humo_listener
from bot.services.queue import queue_length, active_locks_count, enqueue_order, remove_from_queue, reset_attempts
from bot.services.cleaner import MessageCleaner
from bot.services.config_store import get_config_value, set_config_value
from bot.services.subscription import SubscriptionService
from bot.states import AdminConfigState, AdminHumoAuthState, AdminUsersState, AdminOrdersState, AdminTransactionsState
from aiogram.fsm.context import FSMContext
from aiogram.utils.keyboard import InlineKeyboardBuilder
from bot.services.p2p import get_humo_listener
import asyncio
import sentry_sdk
from bot.services.config_store import get_config_value, set_config_value
from bot.locales.texts import get_text
from bot.utils.msg import format_number
from bot.utils.pagination import Paginator, get_pagination_buttons

logger = logging.getLogger(__name__)

router = Router()

def is_admin(user_id: int) -> bool:
    try:
        return user_id in config.ADMIN_IDS
    except Exception:
        return False

def _parse_restricted_users(raw: str | None) -> set[int]:
    if not raw:
        return set()
    parts = [p.strip() for p in str(raw).split(",") if p.strip()]
    ids: set[int] = set()
    for p in parts:
        if p.isdigit():
            ids.add(int(p))
    return ids

async def _clear_sub_cache(bot: Bot, redis):
    """Utility to clear subscription cache when REQUIRED_CHANNELS changes."""
    sub_service = SubscriptionService(bot, redis)
    await sub_service.clear_cache()

_PANEL_STATUS_CACHE = None
_PANEL_STATUS_TS = 0
_PANEL_STATUS_TTL = 15

async def _build_config_panel(bot: Bot, cleaner: MessageCleaner, lang: str = "en") -> tuple[str, "InlineKeyboardMarkup"]:
    import time
    global _PANEL_STATUS_CACHE, _PANEL_STATUS_TS
    now = time.time()
    if _PANEL_STATUS_CACHE and now - _PANEL_STATUS_TS < _PANEL_STATUS_TTL:
        panel_text, markup = _PANEL_STATUS_CACHE
        return panel_text, markup

    status_key = "admin.status_operational"
    try:
        tw = await get_config_value("TECHNICAL_WORK_ENABLED")
        tech = str(tw).strip().lower() in ("1","true","yes","on") if tw is not None else False
    except Exception as e:
        logger.exception(f"Failed to read TECHNICAL_WORK_ENABLED: {e}")
        tech = False

    if tech:
        status_key = "admin.status_maintenance"
    else:
        async def check_redis():
            try:
                await cleaner.redis.ping()
                return True
            except Exception:
                return False

        async def check_db():
            try:
                async with async_session_factory() as session:
                    await session.execute(text("SELECT 1"))
                return True
            except Exception:
                return False

        async def check_frag():
            res = await fragment_service.health_check()
            return bool(res.get("ok"))

        async def check_bot():
            # Minimal overhead - bot info is usually cached in the Bot object
            try:
                await bot.get_me()
                return True
            except Exception:
                return False

        redis_ok, db_ok, frag_ok, bot_ok = await asyncio.gather(
            check_redis(), check_db(), check_frag(), check_bot()
        )
        
        listener = get_humo_listener()
        listener_ok = bool(listener and getattr(listener, "_started", False))
        
        if not (redis_ok and db_ok and frag_ok and listener_ok and bot_ok):
            status_key = "admin.status_critical"
        else:
            qlen = await queue_length(cleaner.redis)
            if qlen >= 5:
                status_key = "admin.status_degraded"
    
    status = get_text(lang, status_key)
    env_val = (await get_config_value("ENVIRONMENT")) or config.ENVIRONMENT or "Production"
    env_label = get_text(lang, f"admin.env_{env_val.lower()}")
    
    sentry_status = "✅ Active" if sentry_sdk.Hub.current.client else "❌ Disabled"
    
    panel_text = (
        get_text(lang, "admin.control_panel_header") + "\n\n" +
        get_text(lang, "admin.control_panel_status", status=status) + "\n" +
        get_text(lang, "admin.control_panel_env", env=env_label) + "\n" +
        f"•   Sentry Monitoring:  <code>{sentry_status}</code>\n\n" +
        get_text(lang, "admin.control_panel_footer")
    )
    builder = InlineKeyboardBuilder()
    builder.button(text=get_text(lang, "admin.panel_category_fragment"), callback_data="config_cookies_menu")
    builder.button(text=get_text(lang, "admin.panel_category_payment"), callback_data="config_p2p_menu")
    builder.button(text=get_text(lang, "admin.panel_category_general"), callback_data="config_general_menu")
    builder.button(text=get_text(lang, "admin.panel_category_environment"), callback_data="config_env_menu")
    builder.button(text=get_text(lang, "admin.panel_category_management"), callback_data="config_mgmt_menu")
    builder.adjust(1)
    
    res = (panel_text, builder.as_markup())
    _PANEL_STATUS_CACHE = res
    _PANEL_STATUS_TS = now
    return res

async def get_ton_uzs_rate() -> float | None:
    url = "https://api.coingecko.com/api/v3/simple/price?ids=the-open-network&vs_currencies=uzs"
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=10) as r:
                data = await r.json()
                return float(data.get("the-open-network", {}).get("uzs"))
    except Exception:
        return None


async def _test_db_connection():
    async with async_session_factory() as session:
        await session.execute(text("SELECT 1"))


async def _test_ton_interface():
    from bot.services.ton import ton_service
    bal = await ton_service.check_balance()
    float(bal)


async def _test_p2p_listener():
    listener = get_humo_listener()
    if not listener:
        raise RuntimeError("admin.test_p2p_unavailable")


async def _test_order_flow(bot: Bot, redis, admin_id: int):
    from bot.services.ton import ton_service
    from bot.services.fulfillment import fulfill_order

    async with async_session_factory() as session:
        user = await session.get(User, admin_id)
        if not user:
            user = User(
                id=admin_id,
                username=None,
                full_name=None
            )
            session.add(user)
            await session.flush()
        order = Order(
            user_id=user.id,
            recipient_username=user.username or "test_order",
            stars_amount=1,
            price_amount=0.0,
            currency="UZS",
            status="paid"
        )
        session.add(order)
        await session.commit()
        await session.refresh(order)
        order_id = order.id

    orig_buy = fragment_service.buy_stars
    orig_check_balance = ton_service.check_balance

    async def fake_buy(recipient: str, amount: int, show_sender: bool = False):
        return True, "TEST_TX_HASH", None

    async def fake_check_balance():
        return 1_000_000.0

    fragment_service.buy_stars = fake_buy
    ton_service.check_balance = fake_check_balance

    class _SilentBot:
        def __init__(self, real_bot: Bot):
            self._real_bot = real_bot
        async def send_message(self, *args, **kwargs):
            return None

    silent_bot = _SilentBot(bot)

    try:
        await fulfill_order(silent_bot, redis, order_id)
        async with async_session_factory() as session:
            tx = await session.execute(
                select(Transaction).where(Transaction.order_id == order_id)
            )
            for t in tx.scalars().all():
                await session.delete(t)
            ord_obj = await session.get(Order, order_id)
            if ord_obj:
                await session.delete(ord_obj)
            await session.commit()
    finally:
        fragment_service.buy_stars = orig_buy
        ton_service.check_balance = orig_check_balance

async def _test_sentry_integration():
    if not sentry_sdk.Hub.current.client:
        raise RuntimeError("Sentry is not configured")
    try:
        # Send a test message to Sentry
        sentry_sdk.capture_message("Sentry Test Signal from /test command")
        # Trigger a test exception in a handled block
        raise ValueError("Sentry Integration Test Exception")
    except Exception as e:
        sentry_sdk.capture_exception(e)

@router.message(Command("health"))
async def health(message: Message, bot: Bot, cleaner: MessageCleaner, lang: str = "en"):
    if not is_admin(message.from_user.id):
        return
    # Fragment
    frag = await fragment_service.health_check()
    frag_txt = get_text(lang, "admin.status_ok" if frag.get("ok") else "admin.status_error")
    # TON wallet
    balance = frag.get("balance_ton") if frag.get("ok") else None
    addr = frag.get("address") if frag.get("ok") else ""
    # HUMO listener and P2P config
    try:
        last4 = await get_config_value("HUMO_CARD_LAST_DIGITS")
        session_str = await get_config_value("HUMO_SESSION_STRING")
    except Exception:
        last4 = None
        session_str = None
    listener = get_humo_listener()
    listener_started = False
    try:
        listener_started = bool(listener and getattr(listener, "_started", False))
    except Exception:
        listener_started = False
    # DB
    db_ok = True
    try:
        async with async_session_factory() as session:
            await session.execute(text("SELECT 1"))
    except Exception as e:
        db_ok = False
    # Queue
    qlen = await queue_length(cleaner.redis)
    locks = await active_locks_count(cleaner.redis)
    # Bot API
    try:
        info = await bot.get_webhook_info()
        bot_ok = True
    except Exception as e:
        bot_ok = False
        
    lines = [
        get_text(lang, "admin.health_header"),
        "",
        get_text(lang, "admin.health_infra_header"),
        get_text(lang, "admin.health_fragment", status=frag_txt),
        (
            get_text(lang, "admin.health_liquidity_node_ok", address=addr, balance=balance)
            if frag.get("ok")
            else get_text(lang, "admin.health_liquidity_node_offline")
        ),
        get_text(lang, "admin.health_db", status=get_text(lang, "admin.health_db_connected" if db_ok else "admin.health_db_disconnected")),
        get_text(lang, "admin.health_bot", status=get_text(lang, "admin.health_bot_ok" if bot_ok else "admin.health_bot_error")),
        f"•   Sentry Monitoring:  <code>{'Active ✅' if sentry_sdk.Hub.current.client else 'Disabled ❌'}</code>",
        "",
        get_text(lang, "admin.health_p2p_header"),
        get_text(lang, "admin.health_listener", status=get_text(lang, "admin.health_p2p_active" if listener_started else "admin.health_p2p_inactive")),
        get_text(lang, "admin.health_session", status=get_text(lang, "admin.health_session_valid" if (session_str and listener_started) else "admin.health_session_missing")),
        get_text(lang, "admin.health_last4", status=get_text(lang, "admin.health_last4_configured" if last4 else "admin.health_last4_notset")),
        "",
        get_text(lang, "admin.health_queue_header"),
        get_text(lang, "admin.health_queue_load", count=qlen),
        get_text(lang, "admin.health_active_locks", count=locks),
    ]
    await message.answer("\n".join(lines))


@router.message(Command("test"))
async def test_cmd(message: Message, bot: Bot, cleaner: MessageCleaner, lang: str = "en"):
    if not is_admin(message.from_user.id):
        return
    cooldown_key = f"admin:test:cooldown:{message.from_user.id}"
    try:
        exists = await cleaner.redis.get(cooldown_key)
        if exists:
            await message.answer(get_text(lang, "admin.test_rate_limited"))
            return
        await cleaner.redis.set(cooldown_key, "1", ex=60)
    except Exception as e:
        logger.exception(f"Admin test cooldown error: {e}")
    results: list[str] = []

    async def run_step(label_key: str, fn, *args, **kwargs):
        label = get_text(lang, label_key)
        try:
            await fn(*args, **kwargs)
            results.append(get_text(lang, "admin.test_ok", label=label))
        except Exception as e:
            err = str(e)
            if err.startswith("error.") or err.startswith("admin."):
                localized_err = get_text(lang, err)
                if not localized_err.startswith("MISSING:"):
                    err = localized_err
            results.append(get_text(lang, "admin.test_fail", label=label, error=err))

    await run_step("admin.test_label_redis", cleaner.redis.ping)
    await run_step("admin.test_label_db", _test_db_connection)
    await run_step("admin.test_label_fragment", fragment_service.health_check)
    await run_step("admin.test_label_queue", queue_length, cleaner.redis)
    await run_step("admin.test_label_ton", _test_ton_interface)
    await run_step("admin.test_label_p2p", _test_p2p_listener)
    await run_step("admin.test_label_sentry", _test_sentry_integration)
    await run_step("admin.test_label_order_flow", _test_order_flow, bot, cleaner.redis, message.from_user.id)

    header = get_text(lang, "admin.test_header")
    text = header + "\n\n" + "\n".join(results)
    await message.answer(text)

@router.message(Command("balance"))
async def balance_cmd(message: Message, cleaner: MessageCleaner, lang: str = "en"):
    if not is_admin(message.from_user.id):
        return
    frag = await fragment_service.health_check()
    if not frag.get("ok"):
        await message.answer(get_text(lang, "admin.balance_error", error=frag.get("error")))
        return
    bal = frag.get("balance_ton") or 0.0
    addr = frag.get("address") or ""
    rate_raw = await cleaner.redis.get("ton:rate:last")
    try:
        rate = float(rate_raw) if rate_raw else None
    except Exception:
        rate = None
    if rate is None:
        rate = await get_ton_uzs_rate()
    est_uzs = bal * rate if rate else None
    async with async_session_factory() as session:
        last_week = get_local_time() - timedelta(days=7)
        res = await session.execute(
            select(func.avg(Order.price_amount)).where(
                Order.created_at >= last_week,
                Order.status.in_(["paid","completed"])
            )
        )
        avg_order_uzs = res.scalar() or 1.0
    forecast = int((est_uzs / avg_order_uzs)) if (est_uzs and avg_order_uzs) else None

    bal_str = f"{bal:,.5f}".replace(",", " ").rstrip("0").rstrip(".")
    rate_str = f"{rate:,.2f}".replace(",", " ") if rate is not None else None
    forecast_str = format_number(forecast) if forecast is not None else None
    lines = [
        get_text(lang, "admin.balance_header") + "\n",
        get_text(lang, "admin.balance_operational_header"),
        get_text(lang, "admin.balance_address", address=addr),
        get_text(lang, "admin.balance_available", balance=bal_str),
        "",
        get_text(lang, "admin.balance_market_header"),
        (
            get_text(lang, "admin.balance_rate", rate=rate_str)
            if rate_str is not None
            else get_text(lang, "admin.balance_rate_na")
        ),
        "",
        get_text(lang, "admin.balance_supply_header"),
        (
            get_text(lang, "admin.balance_forecast", forecast=forecast_str)
            if forecast_str is not None
            else get_text(lang, "admin.balance_forecast_na")
        ),
    ]
    kb = InlineKeyboardBuilder()
    kb.button(text=get_text(lang, "admin.balance_topup_btn"), callback_data="balance_topup")
    kb.adjust(1)
    await message.answer("\n".join(lines), reply_markup=kb.as_markup())

@router.callback_query(F.data == "balance_topup")
async def balance_topup(callback: CallbackQuery, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer()
    frag = await fragment_service.health_check()
    if not frag.get("ok") or not frag.get("address_full"):
        await callback.message.answer(get_text(lang, "admin.balance_wallet_unavailable"))
        return
    addr = frag.get("address_full")
    text = get_text(lang, "admin.balance_node_funding_header") + "\n\n" + get_text(
        lang, "admin.balance_node_funding_body", address=addr
    )
    kb = InlineKeyboardBuilder()
    kb.button(text=get_text(lang, "admin.balance_wallet_btn"), url=f"ton://transfer/{addr}")
    kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="balance_back")
    kb.adjust(1)
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb.as_markup())
    await callback.answer()

@router.callback_query(F.data == "balance_back")
async def balance_back(callback: CallbackQuery, cleaner: MessageCleaner, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer()
    frag = await fragment_service.health_check()
    if not frag.get("ok"):
        await callback.message.edit_text(get_text(lang, "admin.balance_error", error=frag.get("error")))
        return
    bal = frag.get("balance_ton") or 0.0
    addr_masked = frag.get("address") or ""
    rate_raw = await cleaner.redis.get("ton:rate:last")
    try:
        rate = float(rate_raw) if rate_raw else None
    except Exception:
        rate = None
    if rate is None:
        rate = await get_ton_uzs_rate()
    est_uzs = bal * rate if rate else None
    async with async_session_factory() as session:
        last_week = get_local_time() - timedelta(days=7)
        res = await session.execute(
            select(func.avg(Order.price_amount)).where(
                Order.created_at >= last_week,
                Order.status.in_(["paid","completed"])
            )
        )
        avg_order_uzs = res.scalar() or 1.0
    forecast = int((est_uzs / avg_order_uzs)) if (est_uzs and avg_order_uzs) else None

    bal_str = f"{bal:,.5f}".replace(",", " ").rstrip("0").rstrip(".")
    rate_str = f"{rate:,.2f}".replace(",", " ") if rate is not None else None
    forecast_str = format_number(forecast) if forecast is not None else None
    lines = [
        get_text(lang, "admin.balance_header") + "\n",
        get_text(lang, "admin.balance_operational_header"),
        get_text(lang, "admin.balance_address", address=addr_masked),
        get_text(lang, "admin.balance_available", balance=bal_str),
        "",
        get_text(lang, "admin.balance_market_header"),
        (
            get_text(lang, "admin.balance_rate", rate=rate_str)
            if rate_str is not None
            else get_text(lang, "admin.balance_rate_na")
        ),
        "",
        get_text(lang, "admin.balance_supply_header"),
        (
            get_text(lang, "admin.balance_forecast", forecast=forecast_str)
            if forecast_str is not None
            else get_text(lang, "admin.balance_forecast_na")
        ),
    ]
    kb = InlineKeyboardBuilder()
    kb.button(text=get_text(lang, "admin.balance_topup_btn"), callback_data="balance_topup")
    kb.adjust(1)
    await callback.message.edit_text("\n".join(lines), reply_markup=kb.as_markup())
    await callback.answer()

@router.message(Command("commands"))
async def commands_cmd(message: Message, lang: str = "en"):
    if not is_admin(message.from_user.id):
        return
    text = get_text(lang, "admin.commands")
    await message.answer(text)

@router.callback_query(F.data == "commands_health")
async def commands_health_cb(callback: CallbackQuery, bot: Bot, cleaner: MessageCleaner):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer()
    await health(callback.message, bot, cleaner)

@router.callback_query(F.data == "commands_stats")
async def commands_stats_cb(callback: CallbackQuery):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer()
    # Reuse stats handler on the same message context
    await stats_cmd(callback.message)

@router.callback_query(F.data == "commands_balance")
async def commands_balance_cb(callback: CallbackQuery, cleaner: MessageCleaner):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer()
    await balance_cmd(callback.message, cleaner)

@router.callback_query(F.data == "commands_config")
async def commands_config_cb(callback: CallbackQuery, state: FSMContext, bot: Bot, cleaner: MessageCleaner, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer()
    await config_cmd(callback.message, state, bot, cleaner, lang)
@router.message(Command("stats"))
async def stats_cmd(message: Message, lang: str = "en"):
    if not is_admin(message.from_user.id):
        return
    now = get_local_time()
    day_ago = now - timedelta(days=1)
    week_ago = now - timedelta(days=7)
    async with async_session_factory() as session:
        # Today
        today_res = await session.execute(
            select(func.coalesce(func.sum(Order.stars_amount), 0), func.coalesce(func.sum(Order.price_amount), 0.0))
            .where(Order.created_at >= day_ago, Order.status == "completed")
        )
        stars_day, usd_day = today_res.first()
        # Week
        week_res = await session.execute(
            select(func.coalesce(func.sum(Order.stars_amount), 0), func.coalesce(func.sum(Order.price_amount), 0.0))
            .where(Order.created_at >= week_ago, Order.status == "completed")
        )
        stars_week, usd_week = week_res.first()
    rate = await get_ton_uzs_rate()
    tons_day = usd_day / rate if rate else None
    tons_week = usd_week / rate if rate else None

    text = (
        get_text(lang, "admin.stats_header") + "\n\n" +
        get_text(lang, "admin.stats_daily_header") + "\n" +
        get_text(lang, "admin.stats_volume", count=stars_day) + "\n" +
        get_text(lang, "admin.stats_revenue", amount=format_number(usd_day)) + "\n" +
        get_text(lang, "admin.stats_equivalent", amount=f"{tons_day:.4f}") + "\n\n" +
        get_text(lang, "admin.stats_weekly_header") + "\n" +
        get_text(lang, "admin.stats_volume", count=stars_week) + "\n" +
        get_text(lang, "admin.stats_revenue", amount=format_number(usd_week)) + "\n" +
        get_text(lang, "admin.stats_equivalent", amount=f"{tons_week:.4f}") + "\n"
    )
    await message.answer(text)

@router.message(Command("config"))
async def config_cmd(message: Message, state: FSMContext, bot: Bot, cleaner: MessageCleaner, lang: str = "en"):
    if not is_admin(message.from_user.id):
        return
    panel_text, markup = await _build_config_panel(bot, cleaner, lang)
    await state.clear()
    await message.answer(panel_text, reply_markup=markup)

@router.callback_query(F.data == "config_cookies_menu")
async def config_cookies_menu(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer()
    await _send_config_cookies_menu(callback.message, lang, edit=True)


async def _send_config_cookies_menu(message: Message, lang: str, edit: bool = False):
    """Build and send/edit the Fragment cookies menu."""
    # Parallel fetch using asyncio.gather for speed
    keys = ["FRAGMENT_HASH", "FRAGMENT_STEL_SSID", "FRAGMENT_STEL_TOKEN", "FRAGMENT_STEL_DT", "FRAGMENT_STEL_TON_TOKEN"]
    values = await asyncio.gather(*(get_config_value(k) for k in keys))
    hash_v, stel_ssid, stel_token, stel_dt, stel_ton_token = values

    def mask_token(v):
        if not v:
            return "not set"
        s = str(v)
        return f"{s[:4]}...{s[-4:]}" if len(s) > 8 else "***"

    not_set = "not set"
    masked_hash = mask_token(hash_v)
    masked_stel_ssid = mask_token(stel_ssid)
    masked_stel_token = mask_token(stel_token)
    masked_stel_ton_token = mask_token(stel_ton_token)

    text = (
        get_text(lang, "admin.fragment_integration_header") + "\n\n"
        + f"•   {get_text(lang, 'admin.field_validation_hash')}:  <code>{masked_hash}</code>\n"
        + f"•   {get_text(lang, 'admin.field_network_service_id')}:  <code>{masked_stel_ssid}</code>\n"
        + f"•   {get_text(lang, 'admin.field_auth_token')}:  <code>{masked_stel_token}</code>\n"
        + f"•   {get_text(lang, 'admin.field_handshake_ts')}:  <code>{stel_dt or not_set}</code>\n"
        + f"•   {get_text(lang, 'admin.field_ton_interface')}:  <code>{masked_stel_ton_token}</code>\n\n"
        + get_text(lang, "admin.fragment_integration_footer")
    )
    kb = InlineKeyboardBuilder()
    kb.button(text=get_text(lang, "admin.field_validation_hash"), callback_data="config_set_hash")
    kb.button(text=get_text(lang, "admin.field_network_service_id"), callback_data="config_cookie_stel_ssid")
    kb.button(text=get_text(lang, "admin.field_auth_token"), callback_data="config_cookie_stel_token")
    kb.button(text=get_text(lang, "admin.field_handshake_ts"), callback_data="config_cookie_stel_dt")
    kb.button(text=get_text(lang, "admin.field_ton_interface"), callback_data="config_cookie_stel_ton_token")
    kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="config_back_main")
    kb.adjust(1)
    if edit:
        await message.edit_text(text, reply_markup=kb.as_markup())
    else:
        await message.answer(text, reply_markup=kb.as_markup())

@router.callback_query(F.data == "config_general_tech_work")
async def toggle_tech_work(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer(get_text(lang, "admin.config_flag_toggled"))
    cur = await get_config_value("TECHNICAL_WORK_ENABLED")
    v = str(cur).strip().lower() if cur is not None else "false"
    new_val = "false"
    if v in ("0", "false", "no", "off", ""):
        new_val = "true"
    await set_config_value("TECHNICAL_WORK_ENABLED", new_val)
    await config_general_menu(callback, state, lang)

@router.callback_query(F.data == "config_general_clearing")
async def toggle_clearing(callback: CallbackQuery, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer(get_text(lang, "admin.config_flag_toggled"))
    cur = await get_config_value("ENABLE_CLEARING")
    if cur is None:
        v = "true" if config.ENABLE_CLEARING else "false"
    else:
        v = str(cur).strip().lower()
    new_val = "false"
    if v in ("0", "false", "no", "off", ""):
        new_val = "true"
    await set_config_value("ENABLE_CLEARING", new_val)
    cleaner.enabled = new_val.lower() in ("1", "true", "yes", "on")
    await config_general_menu(callback, state, lang)

@router.callback_query(F.data == "config_p2p_silence_enabled")
async def toggle_p2p_silence(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer(get_text(lang, "admin.config_flag_toggled"))
    cur = await get_config_value("P2P_NIGHT_SILENCE_ENABLED")
    v = str(cur).strip().lower() if cur is not None else "false"
    new_val = "false"
    if v in ("0", "false", "no", "off", ""):
        new_val = "true"
    await set_config_value("P2P_NIGHT_SILENCE_ENABLED", new_val)
    await config_p2p_menu(callback, state, lang)

@router.callback_query(F.data == "config_env_menu")
async def config_env_menu(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer()
    kb = InlineKeyboardBuilder()
    cur_env = (await get_config_value("ENVIRONMENT")) or config.ENVIRONMENT or "Production"
    cur_env_l = str(cur_env).strip().lower()
    for env in ("Production","Development","Testing","Local"):
        env_key = f"admin.env_{env.lower()}"
        env_label = get_text(lang, env_key)
        button_text = f"{env_label}  ✅" if env.lower() == cur_env_l else env_label
        kb.button(text=button_text, callback_data=f"config_set_env_{env.lower()}")
    kb.button(text=get_text(lang, "admin.env_back_btn"), callback_data="config_back_main")
    kb.adjust(1)
    text = get_text(lang, "admin.env_header")
    await callback.message.edit_text(text, reply_markup=kb.as_markup())

@router.callback_query(F.data.in_({"config_set_env_production","config_set_env_development","config_set_env_testing","config_set_env_local"}))
async def config_set_env(callback: CallbackQuery, state: FSMContext, bot: Bot, cleaner: MessageCleaner, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    mapping = {
        "config_set_env_production": "Production",
        "config_set_env_development": "Development",
        "config_set_env_testing": "Testing",
        "config_set_env_local": "Local",
    }
    target = mapping.get(callback.data, "Production")
    await set_config_value("ENVIRONMENT", target)
    await callback.answer(get_text(lang, "admin.env_set", env=target), show_alert=True)
    await config_env_menu(callback, state, lang)

@router.callback_query(F.data == "config_back_main")
async def config_back_main(callback: CallbackQuery, state: FSMContext, bot: Bot, cleaner: MessageCleaner, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer()
    await state.clear()
    panel_text, markup = await _build_config_panel(bot, cleaner, lang)
    await callback.message.edit_text(panel_text, reply_markup=markup)


async def _send_mgmt_menu(message: Message, lang: str, edit: bool = False):
    kb = InlineKeyboardBuilder()
    kb.button(text=get_text(lang, "admin.mgmt_menu_users_btn"), callback_data="config_users_menu")
    kb.button(text=get_text(lang, "admin.mgmt_menu_orders_btn"), callback_data="config_orders_menu")
    kb.button(text=get_text(lang, "admin.mgmt_menu_transactions_btn"), callback_data="config_transactions_menu")
    kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="config_back_main")
    kb.adjust(1)
    text = get_text(lang, "admin.mgmt_menu_header")
    if edit:
        await message.edit_text(text, reply_markup=kb.as_markup())
    else:
        await message.answer(text, reply_markup=kb.as_markup())


@router.callback_query(F.data == "config_mgmt_menu")
async def config_mgmt_menu(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer()
    await _send_mgmt_menu(callback.message, lang, edit=True)

@router.callback_query(F.data == "config_p2p_menu")
async def config_p2p_menu(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer()
    await _send_config_p2p_menu(callback.message, lang, edit=True)


async def _send_config_p2p_menu(message: Message, lang: str, edit: bool = False):
    """Build and send/edit the P2P config menu."""
    # Parallel fetch for maximum speed
    keys = [
        "HUMO_CARD_NUMBER", "P2P_TTL_SECONDS", "MAX_DAILY_TRANSACTIONS",
        "P2P_NIGHT_SILENCE_ENABLED", "P2P_NIGHT_SILENCE_FROM", "P2P_NIGHT_SILENCE_TO"
    ]
    values = await asyncio.gather(*(get_config_value(k) for k in keys))
    (card_number, ttl_seconds_raw, max_daily_raw, 
     silence_enabled_raw, silence_from, silence_to) = values

    def mask_card(v):
        if not v:
            return "not set"
        digits = "".join(ch for ch in str(v) if ch.isalnum())
        return f"{digits[:4]}...{digits[-4:]}" if len(digits) >= 8 else "***"

    def ttl_human(v):
        if not v:
            return "not set"
        try:
            s = int(v)
            if s % 3600 == 0:
                return f"{s // 3600}h"
            if s % 60 == 0:
                return f"{s // 60}m"
            return f"{s}s"
        except Exception:
            return str(v)

    masked_card = mask_card(card_number)

    from bot.config import config
    ttl_effective = ttl_seconds_raw if ttl_seconds_raw is not None else str(config.P2P_TTL_SECONDS)
    ttl_short = ttl_human(ttl_effective)

    daily_effective = max_daily_raw if max_daily_raw is not None else str(config.MAX_DAILY_TRANSACTIONS)
    daily_velocity = daily_effective

    enabled = False
    if silence_enabled_raw is not None:
        v = str(silence_enabled_raw).strip().lower()
        enabled = v in ("1", "true", "yes", "on")
    else:
        enabled = bool(config.P2P_NIGHT_SILENCE_ENABLED)
    night_ops = "enabled" if enabled else "disabled"
    night_ops_sign = "✅" if enabled else "❌"

    from_s = silence_from or str(config.P2P_NIGHT_SILENCE_FROM)
    to_s = silence_to or str(config.P2P_NIGHT_SILENCE_TO)
    silent_window = f"{from_s} — {to_s}"
    kb = InlineKeyboardBuilder()
    kb.button(text=get_text(lang, "admin.field_card_number"), callback_data="config_p2p_number")
    kb.button(text=get_text(lang, "admin.field_ttl_settlement"), callback_data="config_p2p_ttl")
    kb.button(text=get_text(lang, "admin.field_daily_velocity"), callback_data="config_p2p_max_daily")
    kb.button(text=f"{get_text(lang, 'admin.field_night_ops')}  {night_ops_sign}", callback_data="config_p2p_silence_enabled")
    kb.button(text=get_text(lang, "admin.field_silence_start"), callback_data="config_p2p_silence_from")
    kb.button(text=get_text(lang, "admin.field_silence_end"), callback_data="config_p2p_silence_to")
    kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="config_back_main")
    kb.adjust(1)
    text = (
        get_text(lang, "admin.p2p_header")
        + "\n\n"
        + get_text(lang, "admin.p2p_card_number", card=masked_card)
        + "\n"
        + get_text(lang, "admin.p2p_ttl", ttl=ttl_short)
        + "\n"
        + get_text(lang, "admin.p2p_daily_velocity", daily=daily_velocity)
        + "\n"
        + get_text(lang, "admin.p2p_night_ops", status=night_ops)
        + "\n"
        + get_text(lang, "admin.p2p_silent_window", window=silent_window)
        + "\n\n"
        + get_text(lang, "admin.p2p_footer")
    )
    if edit:
        await message.edit_text(text, reply_markup=kb.as_markup())
    else:
        await message.answer(text, reply_markup=kb.as_markup())

@router.callback_query(F.data == "config_general_menu")
async def config_general_menu(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await _send_config_general_menu(callback.message, lang, edit=True)
    await callback.answer()


async def _send_config_general_menu(message: Message, lang: str, edit: bool = False):
    """Build and send/edit the General config menu. edit=True uses edit_text, else answer."""
    # Parallel fetch for maximum speed
    keys = [
        "TON_MIN_BALANCE", "REQUIRED_CHANNELS", "TECHNICAL_WORK_ENABLED",
        "PRICE_PER_STAR_UZS", "STAR_MIN", "STAR_MAX", "ORDER_TTL_SECONDS", "ENABLE_CLEARING"
    ]
    values = await asyncio.gather(*(get_config_value(k) for k in keys))
    (min_balance_raw, req_channels_raw, tech_raw, price_raw, 
     min_stars_raw, max_stars_raw, order_ttl_raw, clearing_raw) = values

    from bot.config import config
    try:
        min_balance = float(min_balance_raw) if min_balance_raw is not None else float(config.TON_MIN_BALANCE)
    except Exception:
        min_balance = float(config.TON_MIN_BALANCE)

    min_stars_val = int(min_stars_raw) if min_stars_raw is not None else int(config.STAR_MIN)
    max_stars_val = int(max_stars_raw) if max_stars_raw is not None else int(config.STAR_MAX)
    min_stars = format_number(min_stars_val)
    max_stars = format_number(max_stars_val)

    channels_str = str(req_channels_raw or "").strip()
    channels = [x.strip() for x in channels_str.split(",") if x.strip()]
    channels_count = len(channels)
    v = str(tech_raw).strip().lower() if tech_raw is not None else "false"
    tech_status = "enabled" if v in ("1", "true", "yes", "on") else "disabled"
    tech_status_sign = "✅" if tech_status == "enabled" else "❌"

    if clearing_raw is not None:
        cv = str(clearing_raw).strip().lower()
        clearing_enabled = cv in ("1", "true", "yes", "on")
    else:
        clearing_enabled = bool(config.ENABLE_CLEARING)
    clearing_status = "enabled" if clearing_enabled else "disabled"
    clearing_status_sign = "✅" if clearing_enabled else "❌"

    if price_raw is not None:
        try:
            price_val = int(price_raw)
        except Exception:
            price_val = int(config.PRICE_PER_STAR_UZS)
    else:
        price_val = int(config.PRICE_PER_STAR_UZS)
    price = str(price_val)
    try:
        from bot.config import config as _cfg
        order_ttl_val = int(order_ttl_raw) if order_ttl_raw is not None else int(_cfg.ORDER_TTL_SECONDS)
    except Exception:
        from bot.config import config as _cfg
        order_ttl_val = int(_cfg.ORDER_TTL_SECONDS)
    order_ttl_hours = order_ttl_val // 3600
    kb = InlineKeyboardBuilder()
    kb.button(text=get_text(lang, "admin.field_liquidity_threshold"), callback_data="config_general_ton_min_balance")
    kb.button(text=get_text(lang, "admin.field_traffic_control"), callback_data="config_required_channels_menu")
    kb.button(text=f"{get_text(lang, 'admin.field_technical_work')}  {tech_status_sign}", callback_data="config_general_tech_work")
    kb.button(text=f"{get_text(lang, 'admin.field_message_cleaner')}  {clearing_status_sign}", callback_data="config_general_clearing")
    kb.button(text=get_text(lang, "admin.field_star_valuation"), callback_data="config_general_price_per_star")
    kb.button(text=get_text(lang, "admin.field_min_stars"), callback_data="config_general_min_stars")
    kb.button(text=get_text(lang, "admin.field_max_stars"), callback_data="config_general_max_stars")
    kb.button(text=get_text(lang, "admin.field_order_ttl"), callback_data="config_general_order_ttl")
    kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="config_back_main")
    kb.adjust(1)
    text = (
        get_text(lang, "admin.config_general_header")
        + "\n\n"
        + get_text(lang, "admin.config_general_liquidity", min_balance=min_balance)
        + "\n"
        + get_text(lang, "admin.config_general_traffic", channels_count=channels_count)
        + "\n"
        + get_text(lang, "admin.config_general_tech", status=tech_status)
        + "\n"
        + get_text(lang, "admin.config_general_clearing", status=clearing_status)
        + "\n"
        + get_text(lang, "admin.config_general_price", price=format_number(price))
        + "\n"
        + get_text(lang, "admin.config_general_min_stars", min=min_stars)
        + "\n"
        + get_text(lang, "admin.config_general_max_stars", max=max_stars)
        + "\n"
        + get_text(lang, "admin.config_general_order_ttl", hours=order_ttl_hours)
        + "\n\n"
        + get_text(lang, "admin.config_general_footer")
    )
    if edit:
        await message.edit_text(text, reply_markup=kb.as_markup())
    else:
        await message.answer(text, reply_markup=kb.as_markup())


def _parse_required_channels(raw):
    if not raw:
        return []
    result = []
    for x in str(raw).split(","):
        t = x.strip()
        if not t:
            continue
        result.append(t)
    return result


async def _send_required_channels_menu(message: Message, lang: str, edit: bool = False, page: int = 1):
    raw = await get_config_value("REQUIRED_CHANNELS")
    channels = _parse_required_channels(raw)
    kb = InlineKeyboardBuilder()
    if channels:
        items = list(enumerate(channels))
        paginator = Paginator(items, page, per_page=5)
        for idx, ch in paginator.get_page_items():
            kb.button(text=str(ch), callback_data=f"config_required_channel_view_{idx}")
        kb.adjust(1)
        if paginator.total_pages > 1:
            nav_row = get_pagination_buttons(page, paginator.total_pages, "required_channels_page")
            kb.row(*nav_row)
    kb.button(text=get_text(lang, "admin.required_channels_add_btn"), callback_data="config_required_channels_add")
    kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="config_general_menu")
    kb.adjust(1)
    text = get_text(lang, "admin.required_channels_header", count=len(channels))
    if edit:
        await message.edit_text(text, reply_markup=kb.as_markup())
    else:
        await message.answer(text, reply_markup=kb.as_markup())


async def _send_required_channel_detail(message: Message, bot: Bot, lang: str, index: int, edit: bool = True):
    raw = await get_config_value("REQUIRED_CHANNELS")
    channels = _parse_required_channels(raw)
    if index < 0 or index >= len(channels):
        await message.answer(get_text(lang, "admin.config_invalid_state"))
        return
    value = channels[index]
    display = value
    status = get_text(lang, "admin.required_channels_status_invalid")
    try:
        target = int(value) if str(value).lstrip("-").isdigit() else value
        chat = await bot.get_chat(target)
        display = chat.title or chat.username or str(chat.id)
    except Exception as e:
        logger.exception(f"Failed to build required channel detail for value '{value}': {e}")
    else:
        try:
            bot_user = await bot.get_me()
            member = await bot.get_chat_member(chat.id, bot_user.id)
            is_admin = member.status in ("administrator", "creator")
        except Exception as e:
            logger.exception(f"Failed to check bot admin status in channel {chat.id}: {e}")
            is_admin = False
        status_key = "admin.required_channels_status_admin" if is_admin else "admin.required_channels_status_not_admin"
        status = get_text(lang, status_key)
    kb = InlineKeyboardBuilder()
    kb.button(text=get_text(lang, "admin.required_channels_update_btn"), callback_data=f"config_required_channel_update_{index}")
    kb.button(text=get_text(lang, "admin.required_channels_delete_btn"), callback_data=f"config_required_channel_delete_{index}")
    kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="config_required_channels_menu")
    kb.adjust(1)
    text = get_text(lang, "admin.required_channels_detail", value=display, status=status)
    if edit:
        await message.edit_text(text, reply_markup=kb.as_markup())
    else:
        await message.answer(text, reply_markup=kb.as_markup())


@router.callback_query(F.data == "config_required_channels_menu")
async def config_required_channels_menu(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer()
    await _send_required_channels_menu(callback.message, lang, edit=True, page=1)


@router.callback_query(F.data.startswith("required_channels_page_"))
async def change_required_channels_page(callback: CallbackQuery, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer()
    parts = callback.data.split("_")
    try:
        page = int(parts[-1])
    except Exception:
        page = 1
    await _send_required_channels_menu(callback.message, lang, edit=True, page=page)
    await cleaner.add(callback.message.chat.id, callback.message.message_id)


@router.callback_query(F.data == "config_required_channels_add")
async def config_required_channels_add(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer()
    await state.update_data(required_channels_action="add", return_to="required_channels")
    await state.set_state(AdminConfigState.waiting_value)
    kb = InlineKeyboardBuilder()
    kb.button(text=get_text(lang, "admin.config_cancel_btn"), callback_data="config_cancel")
    kb.adjust(1)
    text = get_text(lang, "admin.required_channels_prompt_add")
    await callback.message.edit_text(text, reply_markup=kb.as_markup())


@router.callback_query(F.data.startswith("config_required_channel_view_"))
async def config_required_channel_view(callback: CallbackQuery, state: FSMContext, bot: Bot, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer()
    try:
        index = int(callback.data.split("_")[-1])
    except Exception:
        return
    await _send_required_channel_detail(callback.message, bot, lang, index, edit=True)


@router.callback_query(F.data.regexp(r"^config_required_channel_update_\d+$"))
async def config_required_channel_update(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer()
    try:
        index = int(callback.data.split("_")[-1])
    except Exception:
        return
    await state.update_data(required_channels_action="update", required_channels_index=index, return_to="required_channels")
    await state.set_state(AdminConfigState.waiting_value)
    kb = InlineKeyboardBuilder()
    kb.button(text=get_text(lang, "admin.config_cancel_btn"), callback_data="config_cancel")
    kb.adjust(1)
    text = get_text(lang, "admin.required_channels_prompt_update")
    await callback.message.edit_text(text, reply_markup=kb.as_markup())


@router.callback_query(F.data.startswith("config_required_channel_update_yes_"))
async def config_required_channel_update_yes(callback: CallbackQuery, state: FSMContext, bot: Bot, cleaner: MessageCleaner, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer()
    try:
        index = int(callback.data.split("_")[-1])
    except Exception:
        return
    data = await state.get_data()
    canonical = data.get("required_channels_pending_new")
    raw = await get_config_value("REQUIRED_CHANNELS")
    channels = _parse_required_channels(raw)
    if canonical and 0 <= index < len(channels):
        channels[index] = canonical
        new_raw = ",".join(channels)
        await set_config_value("REQUIRED_CHANNELS", new_raw)
        await _clear_sub_cache(bot, cleaner.redis)
    await state.clear()
    await _send_required_channel_detail(callback.message, bot, lang, index, edit=True)


@router.callback_query(F.data.startswith("config_required_channel_update_cancel_"))
async def config_required_channel_update_cancel(callback: CallbackQuery, state: FSMContext, bot: Bot, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer()
    try:
        index = int(callback.data.split("_")[-1])
    except Exception:
        return
    await state.clear()
    await _send_required_channel_detail(callback.message, bot, lang, index, edit=True)


@router.callback_query(F.data.regexp(r"^config_required_channel_delete_\d+$"))
async def config_required_channel_delete(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer()
    try:
        index = int(callback.data.split("_")[-1])
    except Exception:
        return
    raw = await get_config_value("REQUIRED_CHANNELS")
    channels = _parse_required_channels(raw)
    if not (0 <= index < len(channels)):
        return
    value = channels[index]
    kb = InlineKeyboardBuilder()
    kb.button(
        text=get_text(lang, "admin.required_channels_delete_confirm_yes"),
        callback_data=f"config_required_channel_delete_yes_{index}",
    )
    kb.button(
        text=get_text(lang, "admin.config_cancel_btn"),
        callback_data=f"config_required_channel_delete_cancel_{index}",
    )
    kb.adjust(1)
    text = get_text(lang, "admin.required_channels_delete_confirm", value=value)
    try:
        await callback.message.edit_text(text, reply_markup=kb.as_markup())
    except TelegramBadRequest as e:
        if "message is not modified" not in str(e):
            raise


@router.callback_query(F.data.startswith("config_required_channel_delete_yes_"))
async def config_required_channel_delete_yes(callback: CallbackQuery, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer()
    try:
        index = int(callback.data.split("_")[-1])
    except Exception:
        return
    raw = await get_config_value("REQUIRED_CHANNELS")
    channels = _parse_required_channels(raw)
    if 0 <= index < len(channels):
        value = channels[index]
        channels = [c for c in channels if c != value]
        new_raw = ",".join(channels)
        await set_config_value("REQUIRED_CHANNELS", new_raw)
        await _clear_sub_cache(callback.message.bot, cleaner.redis)
    await _send_required_channels_menu(callback.message, lang, edit=True, page=1)


@router.callback_query(F.data.startswith("config_required_channel_delete_cancel_"))
async def config_required_channel_delete_cancel(callback: CallbackQuery, state: FSMContext, bot: Bot, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    try:
        index = int(callback.data.split("_")[-1])
    except Exception:
        await callback.answer()
        return
    await _send_required_channel_detail(callback.message, bot, lang, index)
    await callback.answer()


async def _send_orders_menu(message: Message, lang: str, edit: bool = False):
    kb = InlineKeyboardBuilder()
    kb.button(text=get_text(lang, "admin.orders_menu_all_btn"), callback_data="config_orders_list")
    kb.button(text=get_text(lang, "admin.orders_menu_search_btn"), callback_data="config_orders_search")
    kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="config_mgmt_menu")
    kb.adjust(1)
    text = get_text(lang, "admin.orders_menu_header")
    if edit:
        await message.edit_text(text, reply_markup=kb.as_markup())
    else:
        await message.answer(text, reply_markup=kb.as_markup())


@router.callback_query(F.data == "config_orders_menu")
async def config_orders_menu(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await _send_orders_menu(callback.message, lang, edit=True)
    await callback.answer()


async def _send_transactions_menu(message: Message, lang: str, edit: bool = False):
    kb = InlineKeyboardBuilder()
    kb.button(text=get_text(lang, "admin.transactions_menu_all_btn"), callback_data="config_transactions_list")
    kb.button(text=get_text(lang, "admin.transactions_menu_search_btn"), callback_data="config_transactions_search")
    kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="config_mgmt_menu")
    kb.adjust(1)
    text = get_text(lang, "admin.transactions_menu_header")
    if edit:
        await message.edit_text(text, reply_markup=kb.as_markup())
    else:
        await message.answer(text, reply_markup=kb.as_markup())


@router.callback_query(F.data == "config_transactions_menu")
async def config_transactions_menu(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await _send_transactions_menu(callback.message, lang, edit=True)
    await callback.answer()


@router.callback_query(F.data == "config_transactions_search")
async def config_transactions_search(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await state.set_state(AdminTransactionsState.waiting_search)
    kb = InlineKeyboardBuilder()
    kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="config_transactions_menu")
    kb.adjust(1)
    await callback.message.edit_text(
        get_text(lang, "admin.transactions_search_prompt"),
        reply_markup=kb.as_markup()
    )
    await callback.answer()


async def _send_orders_list(message: Message, lang: str, page: int = 1, edit: bool = False, user_id: int | None = None):
    per_page = 10
    async with async_session_factory() as session:
        count_stmt = select(func.count(Order.id))
        if user_id is not None:
            count_stmt = count_stmt.where(Order.user_id == user_id)
        total = (await session.execute(count_stmt)).scalar() or 0
        if total == 0:
            kb = InlineKeyboardBuilder()
            if user_id is not None:
                kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data=f"config_user_detail_{user_id}")
            else:
                kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="config_orders_menu")
            kb.adjust(1)
            text = get_text(lang, "admin.orders_list_empty")
            if edit:
                await message.edit_text(text, reply_markup=kb.as_markup())
            else:
                await message.answer(text, reply_markup=kb.as_markup())
            return
        total_pages = (total + per_page - 1) // per_page
        if page < 1 or page > total_pages:
            page = 1
        offset = (page - 1) * per_page
        stmt = select(Order).order_by(Order.created_at.desc()).limit(per_page).offset(offset)
        if user_id is not None:
            stmt = stmt.where(Order.user_id == user_id)
        result = await session.execute(stmt)
        orders = result.scalars().all()
        kb = InlineKeyboardBuilder()
        for order in orders:
            status_label = get_text(lang, f"orders.{order.status}")
            btn_text = f"#{order.id} | {status_label} | {order.stars_amount}⭐"
            kb.button(text=btn_text, callback_data=f"config_order_detail_{order.id}")
        kb.adjust(1)
        if total_pages > 1:
            nav_row = get_pagination_buttons(page, total_pages, "config_orders_page")
            kb.row(*nav_row)
        if user_id is not None:
            kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data=f"config_user_detail_{user_id}")
        else:
            kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="config_orders_menu")
        kb.adjust(1)
        text = get_text(lang, "admin.orders_list_title", total=total)
        if edit:
            await message.edit_text(text, reply_markup=kb.as_markup())
        else:
            await message.answer(text, reply_markup=kb.as_markup())


@router.callback_query(F.data == "config_orders_list")
async def config_orders_list(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await _send_orders_list(callback.message, lang, edit=True, page=1)
    await callback.answer()


async def _send_transactions_list(message: Message, lang: str, page: int = 1, edit: bool = False, order_id: int | None = None):
    per_page = 10
    async with async_session_factory() as session:
        count_stmt = select(func.count(Transaction.id))
        if order_id is not None:
            count_stmt = count_stmt.where(Transaction.order_id == order_id)
        total = (await session.execute(count_stmt)).scalar() or 0
        kb = InlineKeyboardBuilder()
        if total == 0:
            if order_id is not None:
                kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data=f"config_order_detail_{order_id}")
            else:
                kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="config_transactions_menu")
            kb.adjust(1)
            text = get_text(lang, "admin.transactions_list_empty")
            if edit:
                await message.edit_text(text, reply_markup=kb.as_markup())
            else:
                await message.answer(text, reply_markup=kb.as_markup())
            return
        total_pages = (total + per_page - 1) // per_page
        if page < 1 or page > total_pages:
            page = 1
        offset = (page - 1) * per_page
        stmt = select(Transaction).order_by(Transaction.created_at.desc()).limit(per_page).offset(offset)
        if order_id is not None:
            stmt = stmt.where(Transaction.order_id == order_id)
        result = await session.execute(stmt)
        txs = result.scalars().all()
        for tx in txs:
            status_label = tx.status
            btn_text = f"#{tx.id} | order #{tx.order_id} | {format_number(tx.amount)} UZS | {status_label}"
            if order_id is not None:
                cb = f"config_transaction_detail_order_{order_id}_{tx.id}"
            else:
                cb = f"config_transaction_detail_tx_{tx.id}"
            kb.button(text=btn_text, callback_data=cb)
        kb.adjust(1)
        if total_pages > 1:
            nav_row = get_pagination_buttons(page, total_pages, "config_transactions_page")
            kb.row(*nav_row)
        if order_id is not None:
            kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data=f"config_order_detail_{order_id}")
        else:
            kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="config_transactions_menu")
        kb.adjust(1)
        text = get_text(lang, "admin.transactions_list_title", total=total)
        if edit:
            await message.edit_text(text, reply_markup=kb.as_markup())
        else:
            await message.answer(text, reply_markup=kb.as_markup())


@router.callback_query(F.data == "config_transactions_list")
async def config_transactions_list(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await _send_transactions_list(callback.message, lang, edit=True, page=1)
    await callback.answer()


@router.callback_query(F.data.startswith("config_transactions_page_"))
async def change_transactions_page(callback: CallbackQuery, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    try:
        page = int(callback.data.split("_")[-1])
    except Exception:
        page = 1
    await _send_transactions_list(callback.message, lang, edit=True, page=page)
    await cleaner.add(callback.message.chat.id, callback.message.message_id)
    await callback.answer()


@router.message(AdminTransactionsState.waiting_search)
async def transactions_search_receive(message: Message, state: FSMContext, lang: str = "en"):
    if not is_admin(message.from_user.id):
        return
    query = (message.text or "").strip()
    if not query:
        kb = InlineKeyboardBuilder()
        kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="config_transactions_menu")
        kb.adjust(1)
        await message.answer(get_text(lang, "admin.transactions_not_found"), reply_markup=kb.as_markup())
        await state.clear()
        return
    async with async_session_factory() as session:
        tx: Transaction | None = None
        if query.isdigit():
            tx = await session.get(Transaction, int(query))
            if not tx:
                res = await session.execute(
                    select(Transaction)
                    .where(Transaction.order_id == int(query))
                    .order_by(Transaction.created_at.desc())
                    .limit(1)
                )
                tx = res.scalars().first()
    if not tx:
        kb = InlineKeyboardBuilder()
        kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="config_transactions_menu")
        kb.adjust(1)
        await message.answer(get_text(lang, "admin.transactions_not_found"), reply_markup=kb.as_markup())
        await state.clear()
        return
    await state.clear()
    await _send_transaction_detail(message, lang, tx.id, origin="transactions", edit=False)


@router.callback_query(F.data.startswith("config_orders_page_"))
async def change_orders_page(callback: CallbackQuery, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    try:
        page = int(callback.data.split("_")[-1])
    except Exception:
        page = 1
    await _send_orders_list(callback.message, lang, edit=True, page=page)
    await cleaner.add(callback.message.chat.id, callback.message.message_id)
    await callback.answer()


async def _send_order_detail(message: Message, lang: str, order_id: int, edit: bool = True):
    async with async_session_factory() as session:
        order = await session.get(Order, order_id)
        if not order:
            text = get_text(lang, "admin.orders_not_found")
            if edit:
                await message.edit_text(text)
            else:
                await message.answer(text)
            return
        user = await session.get(User, order.user_id)
    username = user.username or "-" if user else "-"
    status_label = get_text(lang, f"orders.{order.status}")
    text = get_text(
        lang,
        "admin.orders_detail_admin",
        id=order.id,
        user_id=order.user_id,
        username=username,
        status=status_label,
        recipient=order.recipient_username,
        amount=order.stars_amount,
        price=format_number(order.price_amount),
        currency=order.currency,
        created=order.created_at.strftime("%Y-%m-%d %H:%M:%S"),
    )
    kb = InlineKeyboardBuilder()
    kb.button(text=get_text(lang, "admin.orders_retry_btn"), callback_data=f"config_order_retry_{order.id}")
    kb.button(text=get_text(lang, "admin.orders_cancel_btn"), callback_data=f"config_order_cancel_{order.id}")
    kb.button(text=get_text(lang, "admin.orders_refund_btn"), callback_data=f"config_order_refund_{order.id}")
    kb.button(text=get_text(lang, "admin.order_transactions_btn"), callback_data=f"config_order_transactions_{order.id}")
    kb.adjust(2)
    kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="config_orders_menu")
    kb.adjust(1)
    if edit:
        await message.edit_text(text, reply_markup=kb.as_markup())
    else:
        await message.answer(text, reply_markup=kb.as_markup())


@router.callback_query(F.data.startswith("config_order_detail_"))
async def config_order_detail(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    try:
        order_id = int(callback.data.split("_")[-1])
    except Exception:
        await callback.answer()
        return
    await _send_order_detail(callback.message, lang, order_id, edit=True)
    await callback.answer()


@router.callback_query(F.data.startswith("config_order_transactions_"))
async def config_order_transactions(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    try:
        order_id = int(callback.data.split("_")[-1])
    except Exception:
        await callback.answer()
        return
    await _send_transactions_list(callback.message, lang, edit=True, page=1, order_id=order_id)
    await callback.answer()


@router.callback_query(F.data.startswith("config_transaction_detail_tx_"))
async def config_transaction_detail_tx(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    try:
        tx_id = int(callback.data.split("_")[-1])
    except Exception:
        await callback.answer()
        return
    await _send_transaction_detail(callback.message, lang, tx_id, origin="transactions")
    await callback.answer()


@router.callback_query(F.data.startswith("config_transaction_detail_order_"))
async def config_transaction_detail_order(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    try:
        parts = callback.data.split("_")
        order_id = int(parts[-2])
        tx_id = int(parts[-1])
    except Exception:
        await callback.answer()
        return
    await _send_transaction_detail(callback.message, lang, tx_id, origin="order", order_id=order_id)
    await callback.answer()


async def _send_transaction_detail(message: Message, lang: str, tx_id: int, origin: str = "transactions", order_id: int | None = None, edit: bool = True):
    async with async_session_factory() as session:
        tx = await session.get(Transaction, tx_id)
        if not tx:
            text = get_text(lang, "admin.transactions_not_found")
            kb = InlineKeyboardBuilder()
            if origin == "order" and order_id:
                kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data=f"config_order_detail_{order_id}")
            else:
                kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="config_transactions_menu")
            kb.adjust(1)
            if edit:
                await message.edit_text(text, reply_markup=kb.as_markup())
            else:
                await message.answer(text, reply_markup=kb.as_markup())
            return
    text = get_text(
        lang,
        "admin.transactions_detail_admin",
        id=tx.id,
        order_id=tx.order_id,
        amount=format_number(tx.amount),
        status=tx.status,
        provider_id=tx.provider_payment_id or "-",
        created=tx.created_at.strftime("%Y-%m-%d %H:%M:%S"),
    )
    kb = InlineKeyboardBuilder()
    if origin == "transactions":
        kb.button(text=get_text(lang, "admin.transaction_order_btn"), callback_data=f"config_order_detail_{tx.order_id}")
        kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="config_transactions_menu")
    else:
        # Origin from order context: Back should return to order detail
        kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data=f"config_order_detail_{tx.order_id}")
    kb.adjust(1)
    if edit:
        await message.edit_text(text, reply_markup=kb.as_markup())
    else:
        await message.answer(text, reply_markup=kb.as_markup())


@router.callback_query(F.data.startswith("config_order_retry_"))
async def config_order_retry(callback: CallbackQuery, cleaner: MessageCleaner, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    try:
        order_id = int(callback.data.split("_")[-1])
    except Exception:
        await callback.answer()
        return
    async with async_session_factory() as session:
        order = await session.get(Order, order_id)
        if not order:
            await callback.answer(get_text(lang, "admin.retry_not_found"), show_alert=True)
            return
        order.status = "paid"
        await session.commit()
    await reset_attempts(cleaner.redis, order_id)
    await enqueue_order(cleaner.redis, order_id)
    await _send_order_detail(callback.message, lang, order_id, edit=True)
    await callback.answer(get_text(lang, "admin.retry_requeued", id=order_id), show_alert=True)


@router.callback_query(F.data.startswith("config_order_cancel_"))
async def config_order_cancel(callback: CallbackQuery, cleaner: MessageCleaner, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    try:
        order_id = int(callback.data.split("_")[-1])
    except Exception:
        await callback.answer()
        return
    async with async_session_factory() as session:
        order = await session.get(Order, order_id)
        if not order:
            await callback.answer(get_text(lang, "admin.cancel_not_found"), show_alert=True)
            return
        from bot.database.models import PaymentReservation
        pris = await session.execute(
            select(PaymentReservation).where(
                PaymentReservation.order_id == order.id,
                PaymentReservation.status == "reserved",
            )
        )
        for pr in pris.scalars().all():
            pr.status = "expired"
        order.status = "cancelled"
        await session.commit()
    removed = await remove_from_queue(cleaner.redis, order_id)
    await _send_order_detail(callback.message, lang, order_id, edit=True)
    await callback.answer(get_text(lang, "admin.cancel_done", id=order_id, removed=removed), show_alert=True)


@router.callback_query(F.data.startswith("config_order_refund_"))
async def config_order_refund(callback: CallbackQuery, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer(get_text(lang, "admin.refund_not_implemented"), show_alert=True)

@router.callback_query(F.data.in_({
    "config_set_hash",
    "config_cookie_stel_ssid", "config_cookie_stel_token", "config_cookie_stel_dt", "config_cookie_stel_ton_token",
    "config_p2p_number","config_p2p_ttl","config_p2p_max_daily","config_p2p_silence_from","config_p2p_silence_to",
    "config_general_ton_min_balance","config_general_price_per_star","config_general_min_stars","config_general_max_stars","config_general_order_ttl"
}))
async def config_choose_field(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    mapping = {
        "config_set_hash": "FRAGMENT_HASH",
        "config_cookie_stel_ssid": "FRAGMENT_STEL_SSID",
        "config_cookie_stel_token": "FRAGMENT_STEL_TOKEN",
        "config_cookie_stel_dt": "FRAGMENT_STEL_DT",
        "config_cookie_stel_ton_token": "FRAGMENT_STEL_TON_TOKEN",
        "config_p2p_number": "HUMO_CARD_NUMBER",
        "config_p2p_ttl": "P2P_TTL_SECONDS",
        "config_p2p_max_daily": "MAX_DAILY_TRANSACTIONS",
        "config_p2p_silence_from": "P2P_NIGHT_SILENCE_FROM",
        "config_p2p_silence_to": "P2P_NIGHT_SILENCE_TO",
        "config_general_ton_min_balance": "TON_MIN_BALANCE",
        "config_general_tech_work": "TECHNICAL_WORK_ENABLED",
        "config_general_price_per_star": ("PRICE_PER_STAR_UZS", "general"),
        "config_general_min_stars": ("STAR_MIN", "general"),
        "config_general_max_stars": ("STAR_MAX", "general"),
        "config_general_order_ttl": ("ORDER_TTL_SECONDS", "general")
    }
    key_info = mapping.get(callback.data)
    if not key_info:
        await callback.answer(get_text(lang, "admin.invalid_field"), show_alert=True)
        return
    
    key = key_info[0] if isinstance(key_info, tuple) else key_info
    return_to = key_info[1] if isinstance(key_info, tuple) else None
        
    # Track return destination for contextual cancel behavior
    if key.startswith("FRAGMENT_"):
        return_to = "fragment"
    elif key.startswith("HUMO_") or key.startswith("P2P_") or key in {"MAX_DAILY_TRANSACTIONS"}:
        return_to = "p2p"
    else:
        return_to = "general"
        
    await state.update_data(edit_key=key, return_to=return_to)
    await state.set_state(AdminConfigState.waiting_value)
    kb = InlineKeyboardBuilder()
    kb.button(text=get_text(lang, "admin.config_cancel_btn"), callback_data="config_cancel")
    kb.adjust(1)
    
    clean_key = key.lower().replace('fragment_', '').replace('humo_', '').replace('p2p_', '').replace('ton_', 'liquidity_').replace('required_', 'traffic_').replace('price_per_star_uzs', 'star_valuation')
    provisioning_key = f"admin.provisioning_{clean_key}"
    field_label = get_text(lang, f"admin.field_{clean_key}")
    
    if "MISSING" in field_label or "MISSING" in get_text(lang, provisioning_key):
        # Fallback for keys not explicitly defined in provisioning
        text = get_text(lang, "admin.provisioning_generic_desc", label=key, field=key)
    else:
        text = get_text(lang, "admin.provisioning_header", field=field_label) + "\n\n" + get_text(lang, provisioning_key)
    
    disable_preview = key == "FRAGMENT_HASH"
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb.as_markup(), disable_web_page_preview=disable_preview)
    await callback.answer()

@router.message(AdminConfigState.waiting_value)
async def config_receive_value(message: Message, state: FSMContext, bot: Bot, cleaner: MessageCleaner, lang: str = "en"):
    if not is_admin(message.from_user.id):
        return
    data = await state.get_data()
    rc_action = data.get("required_channels_action")
    if rc_action:
        raw_input = (message.text or "").strip()
        if not raw_input:
            await message.answer(get_text(lang, "admin.required_channels_invalid"))
            return
        value = raw_input
        if value.startswith("http"):
            import urllib.parse as _urlparse
            try:
                parsed = _urlparse.urlparse(value)
                host = (parsed.netloc or "").lower()
                path = (parsed.path or "").strip("/")
                if "t.me" in host or "telegram.me" in host:
                    if path:
                        value = path.split("/", 1)[0]
                elif parsed.scheme == "tg":
                    qs = _urlparse.parse_qs(parsed.query or "")
                    domain = qs.get("domain", [None])[0]
                    if domain:
                        value = domain
            except Exception as e:
                logger.exception(f"Failed to parse required channel URL '{value}': {e}")
        if value.startswith("@"):
            value = value.lstrip("@")
        query_value = value
        if not query_value.lstrip("-").isdigit() and not query_value.startswith("@"):
            query_value = "@" + query_value
        try:
            chat = await bot.get_chat(query_value)
            canonical = str(chat.id)
        except Exception:
            await message.answer(get_text(lang, "admin.required_channels_invalid"))
            return

        raw_cfg = await get_config_value("REQUIRED_CHANNELS")
        channels = _parse_required_channels(raw_cfg)
        detail_index = None
        if rc_action == "add":
            if canonical not in channels:
                channels.append(canonical)
                detail_index = len(channels) - 1
            else:
                detail_index = channels.index(canonical)
            new_val = ",".join(channels)
            await set_config_value("REQUIRED_CHANNELS", new_val)
            # Clear subscription cache
            await _clear_sub_cache(bot, cleaner.redis)
            await state.clear()
            await _send_required_channel_detail(message, bot, lang, detail_index, edit=False)
            return
        elif rc_action == "update":
            idx = data.get("required_channels_index")
            try:
                idx = int(idx)
            except Exception:
                await message.answer(get_text(lang, "admin.config_invalid_state"))
                await state.clear()
                return
            if not (0 <= idx < len(channels)):
                await message.answer(get_text(lang, "admin.config_invalid_state"))
                await state.clear()
                return
            old_value = channels[idx]
            if old_value == canonical:
                await message.answer(get_text(lang, "admin.required_channels_update_same"))
                kb = InlineKeyboardBuilder()
                kb.button(text=get_text(lang, "admin.config_cancel_btn"), callback_data="config_cancel")
                kb.adjust(1)
                await message.answer(get_text(lang, "admin.required_channels_prompt_update"), reply_markup=kb.as_markup())
                return
            if canonical in channels:
                await message.answer(get_text(lang, "admin.required_channels_update_duplicate"))
                kb = InlineKeyboardBuilder()
                kb.button(text=get_text(lang, "admin.config_cancel_btn"), callback_data="config_cancel")
                kb.adjust(1)
                await message.answer(get_text(lang, "admin.required_channels_prompt_update"), reply_markup=kb.as_markup())
                return
            await state.update_data(required_channels_pending_new=canonical, required_channels_index=idx)
            kb = InlineKeyboardBuilder()
            kb.button(
                text=get_text(lang, "admin.required_channels_update_confirm_yes"),
                callback_data=f"config_required_channel_update_yes_{idx}",
            )
            kb.button(
                text=get_text(lang, "admin.config_cancel_btn"),
                callback_data=f"config_required_channel_update_cancel_{idx}",
            )
            kb.adjust(1)
            text = get_text(
                lang,
                "admin.required_channels_update_confirm",
                old=old_value,
                new=canonical,
            )
            await message.answer(text, reply_markup=kb.as_markup())
            return
    key = data.get("edit_key")
    allowed = {
        "FRAGMENT_HASH", "FRAGMENT_STEL_SSID", "FRAGMENT_STEL_TOKEN", "FRAGMENT_STEL_DT", "FRAGMENT_STEL_TON_TOKEN",
        "HUMO_CARD_NUMBER","P2P_TTL_SECONDS","MAX_DAILY_TRANSACTIONS","TECHNICAL_WORK_ENABLED","P2P_NIGHT_SILENCE_FROM","P2P_NIGHT_SILENCE_TO",
        "TON_MIN_BALANCE","REQUIRED_CHANNELS","PRICE_PER_STAR_UZS", "STAR_MIN", "STAR_MAX","ORDER_TTL_SECONDS"
    }
    if key not in allowed:
        await message.answer(get_text(lang, "admin.config_invalid_state"))
        await state.clear()
        return
    raw = message.text.strip()
    # Type validation / normalization
    try:
        if key in ("P2P_TTL_SECONDS","MAX_DAILY_TRANSACTIONS","PRICE_PER_STAR_UZS", "STAR_MIN", "STAR_MAX","ORDER_TTL_SECONDS"):
            iv = int(raw)
            if iv <= 0: raise ValueError("error.must_be_positive")
            value = str(iv)
        elif key in ("P2P_NIGHT_SILENCE_ENABLED","TECHNICAL_WORK_ENABLED"):
            v = raw.strip().lower()
            value = "true" if v in ("1","true","yes","on") else "false"
        elif key in ("P2P_NIGHT_SILENCE_FROM","P2P_NIGHT_SILENCE_TO"):
            hh, mm = [int(x) for x in raw.split(":")]
            if not (0 <= hh < 24 and 0 <= mm < 60): raise ValueError("error.invalid_time")
            value = f"{hh:02d}:{mm:02d}"
        elif key == "TON_MIN_BALANCE":
            fv = float(raw)
            if fv < 0: raise ValueError("error.must_be_non_negative")
            value = str(fv)
        else:
            value = raw
        await set_config_value(key, value)
        # Clear subscription cache if REQUIRED_CHANNELS was modified
        if key == "REQUIRED_CHANNELS":
            await _clear_sub_cache(bot, cleaner.redis)
    except Exception as e:
        err_msg = str(e)
        localized_err = get_text(lang, err_msg) if "error." in err_msg else err_msg
        await message.answer(get_text(lang, "admin.config_invalid_value", error=localized_err))
        return
    status_line = ""
    # Skip automatic external requests for FRAGMENT_HASH to avoid hitting fragment.com/api on open/save
    if key != "FRAGMENT_HASH":
        try:
            await fragment_service.close()
            hc = await fragment_service.health_check()
            status_line = (
                get_text(lang, "admin.config_fragment_ok")
                if hc.get("ok")
                else get_text(lang, "admin.config_fragment_error", error=hc.get("error"))
            )
        except Exception as e:
            status_line = get_text(lang, "admin.config_fragment_init_error", error=e)
    # Auto-derive HUMO_CARD_LAST_DIGITS from HUMO_CARD_NUMBER
        if key == "HUMO_CARD_NUMBER":
            import re
            digits = re.sub(r"\D", "", value)
            if len(digits) >= 4:
                last4 = digits[-4:]
                try:
                    await set_config_value("HUMO_CARD_LAST_DIGITS", last4)
                except Exception as e:
                    logger.exception(f"Failed to derive HUMO_CARD_LAST_DIGITS from HUMO_CARD_NUMBER: {e}")
    if key == "FRAGMENT_HASH":
        masked = (value[:6] + "..." + value[-6:]) if len(value) > 12 else value
    else:
        masked = (value[:4] + "..." + value[-4:]) if len(value) > 10 else "***"
    # Attempt to (re)start HUMO listener after relevant changes
        if key in {"HUMO_CARD_NUMBER", "HUMO_CARD_LAST_DIGITS", "HUMO_SESSION_STRING"}:
            try:
                listener = get_humo_listener()
                if listener:
                    await listener.start()
            except Exception as e:
                logger.exception(f"Failed to start HUMO listener after config change for key {key}: {e}")
    # Contextual return to the originating section
    return_to = (await state.get_data()).get("return_to")
    await state.clear()
    # After a text message we cannot edit_text, so we send a new message (edit=False)
    if return_to == "fragment":
        await _send_config_cookies_menu(message, lang, edit=False)
    elif return_to == "p2p":
        await _send_config_p2p_menu(message, lang, edit=False)
    elif return_to == "general":
        await _send_config_general_menu(message, lang, edit=False)
    else:
        await message.answer(get_text(lang, "admin.config_saved", key=key, value=masked, status_line=status_line))

@router.callback_query(F.data == "config_users_menu")
async def config_users_menu(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await _send_users_menu(callback.message, lang, edit=True)
    await callback.answer()


async def _send_users_menu(message: Message, lang: str, edit: bool = False):
    kb = InlineKeyboardBuilder()
    kb.button(text=get_text(lang, "admin.users_menu_all_btn"), callback_data="config_users_list")
    kb.button(text=get_text(lang, "admin.users_menu_search_btn"), callback_data="config_users_search")
    kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="config_mgmt_menu")
    kb.adjust(1)
    text = get_text(lang, "admin.users_menu_header")
    if edit:
        await message.edit_text(text, reply_markup=kb.as_markup())
    else:
        await message.answer(text, reply_markup=kb.as_markup())


async def _send_users_list(message: Message, lang: str, page: int = 1, edit: bool = False):
    per_page = 10
    async with async_session_factory() as session:
        total = (await session.execute(select(func.count(User.id)))).scalar() or 0
        if total == 0:
            kb = InlineKeyboardBuilder()
            kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="config_users_menu")
            kb.adjust(1)
            text = get_text(lang, "admin.users_list_empty")
            if edit:
                await message.edit_text(text, reply_markup=kb.as_markup())
            else:
                await message.answer(text, reply_markup=kb.as_markup())
            return
        total_pages = (total + per_page - 1) // per_page
        if page < 1 or page > total_pages:
            page = 1
        offset = (page - 1) * per_page
        stmt = select(User).order_by(User.id.desc()).limit(per_page).offset(offset)
        result = await session.execute(stmt)
        users = result.scalars().all()
    kb = InlineKeyboardBuilder()
    for user in users:
        uname = user.username or "-"
        btn_text = f"{user.id} | @{uname}"
        kb.button(text=btn_text, callback_data=f"config_user_detail_{user.id}")
    kb.adjust(1)
    if total_pages > 1:
        nav_row = get_pagination_buttons(page, total_pages, "config_users_page")
        kb.row(*nav_row)
    kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="config_users_menu")
    kb.adjust(1)
    text = get_text(lang, "admin.users_list_title", total=total)
    if edit:
        await message.edit_text(text, reply_markup=kb.as_markup())
    else:
        await message.answer(text, reply_markup=kb.as_markup())


@router.callback_query(F.data == "config_users_list")
async def config_users_list(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await _send_users_list(callback.message, lang, edit=True, page=1)
    await callback.answer()


@router.callback_query(F.data.startswith("config_users_page_"))
async def change_users_page(callback: CallbackQuery, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    try:
        page = int(callback.data.split("_")[-1])
    except Exception:
        page = 1
    await _send_users_list(callback.message, lang, edit=True, page=page)
    await cleaner.add(callback.message.chat.id, callback.message.message_id)
    await callback.answer()


async def _get_user_restriction_status(user_id: int) -> tuple[bool, set[int]]:
    raw = await get_config_value("RESTRICTED_USERS")
    ids = _parse_restricted_users(raw)
    return user_id in ids, ids


async def _send_user_detail(message: Message, lang: str, user_id: int, edit: bool = True):
    async with async_session_factory() as session:
        user = await session.get(User, user_id)
        if not user:
            text = get_text(lang, "admin.users_not_found")
            if edit:
                await message.edit_text(text)
            else:
                await message.answer(text)
            return
        orders_count = (await session.execute(select(func.count(Order.id)).where(Order.user_id == user.id))).scalar() or 0
    restricted, _ = await _get_user_restriction_status(user_id)
    status_key = "admin.user_status_restricted" if restricted else "admin.user_status_active"
    status_label = get_text(lang, status_key)
    username = user.username or "-"
    full_name = user.full_name or "-"
    lang_code = user.language_code or "-"
    joined = "-"
    try:
        if getattr(user, "joined_at", None):
            joined = user.joined_at.strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        joined = "-"
    text = get_text(
        lang,
        "admin.user_detail_admin",
        id=user.id,
        username=username,
        full_name=full_name,
        language=lang_code,
        status=status_label,
        joined=joined,
        orders_count=orders_count,
    )
    kb = InlineKeyboardBuilder()
    kb.button(text=get_text(lang, "admin.user_orders_btn"), callback_data=f"config_user_orders_{user.id}")
    if restricted:
        kb.button(text=get_text(lang, "admin.user_unrestrict_btn"), callback_data=f"config_user_unrestrict_{user.id}")
    else:
        kb.button(text=get_text(lang, "admin.user_restrict_btn"), callback_data=f"config_user_restrict_{user.id}")
    kb.adjust(2)
    kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="config_users_menu")
    kb.adjust(1)
    if edit:
        await message.edit_text(text, reply_markup=kb.as_markup())
    else:
        await message.answer(text, reply_markup=kb.as_markup())


@router.callback_query(F.data.startswith("config_user_detail_"))
async def config_user_detail(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    try:
        user_id = int(callback.data.split("_")[-1])
    except Exception:
        await callback.answer()
        return
    await _send_user_detail(callback.message, lang, user_id, edit=True)
    await callback.answer()


@router.callback_query(F.data.startswith("config_user_orders_"))
async def config_user_orders(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    try:
        user_id = int(callback.data.split("_")[-1])
    except Exception:
        await callback.answer()
        return
    await _send_orders_list(callback.message, lang, edit=True, page=1, user_id=user_id)
    await callback.answer()


async def _set_user_restricted(user_id: int, restrict: bool):
    raw = await get_config_value("RESTRICTED_USERS")
    ids = _parse_restricted_users(raw)
    if restrict:
        ids.add(user_id)
    else:
        ids.discard(user_id)
    new_raw = ",".join(str(i) for i in sorted(ids)) if ids else ""
    await set_config_value("RESTRICTED_USERS", new_raw)


@router.callback_query(F.data.startswith("config_user_restrict_"))
async def config_user_restrict(callback: CallbackQuery, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    try:
        user_id = int(callback.data.split("_")[-1])
    except Exception:
        await callback.answer()
        return
    await _set_user_restricted(user_id, True)
    await _send_user_detail(callback.message, lang, user_id, edit=True)
    await callback.answer(get_text(lang, "admin.user_restricted"), show_alert=True)


@router.callback_query(F.data.startswith("config_user_unrestrict_"))
async def config_user_unrestrict(callback: CallbackQuery, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    try:
        user_id = int(callback.data.split("_")[-1])
    except Exception:
        await callback.answer()
        return
    await _set_user_restricted(user_id, False)
    await _send_user_detail(callback.message, lang, user_id, edit=True)
    await callback.answer(get_text(lang, "admin.user_unrestricted"), show_alert=True)


@router.callback_query(F.data == "config_users_search")
async def config_users_search(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await state.set_state(AdminUsersState.waiting_search)
    await state.update_data(return_to="users")
    kb = InlineKeyboardBuilder()
    kb.button(text=get_text(lang, "admin.config_cancel_btn"), callback_data="config_cancel")
    kb.adjust(1)
    await callback.message.edit_text(get_text(lang, "admin.users_search_prompt"), reply_markup=kb.as_markup())
    await callback.answer()


@router.message(AdminUsersState.waiting_search)
async def users_search_receive(message: Message, state: FSMContext, lang: str = "en"):
    if not is_admin(message.from_user.id):
        return
    query = (message.text or "").strip()
    if not query:
        kb = InlineKeyboardBuilder()
        kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="config_users_menu")
        kb.adjust(1)
        await message.answer(get_text(lang, "admin.users_not_found"), reply_markup=kb.as_markup())
        await state.clear()
        return
    async with async_session_factory() as session:
        user: User | None = None
        if query.isdigit():
            user = await session.get(User, int(query))
        else:
            uname = query.lstrip("@").lower()
            result = await session.execute(select(User).where(func.lower(User.username) == uname))
            user = result.scalars().first()
    if not user:
        kb = InlineKeyboardBuilder()
        kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="config_users_menu")
        kb.adjust(1)
        await message.answer(get_text(lang, "admin.users_not_found"), reply_markup=kb.as_markup())
        await state.clear()
        return
    await _send_user_detail(message, lang, user.id, edit=False)


@router.callback_query(F.data == "config_orders_search")
async def config_orders_search(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await state.set_state(AdminOrdersState.waiting_search)
    await state.update_data(return_to="orders")
    kb = InlineKeyboardBuilder()
    kb.button(text=get_text(lang, "admin.config_cancel_btn"), callback_data="config_cancel")
    kb.adjust(1)
    await callback.message.edit_text(get_text(lang, "admin.orders_search_prompt"), reply_markup=kb.as_markup())
    await callback.answer()


@router.message(AdminOrdersState.waiting_search)
async def orders_search_receive(message: Message, state: FSMContext, lang: str = "en"):
    if not is_admin(message.from_user.id):
        return
    query = (message.text or "").strip()
    if not query:
        kb = InlineKeyboardBuilder()
        kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="config_orders_menu")
        kb.adjust(1)
        await message.answer(get_text(lang, "admin.orders_not_found"), reply_markup=kb.as_markup())
        await state.clear()
        return
    async with async_session_factory() as session:
        order: Order | None = None
        if query.isdigit():
            order = await session.get(Order, int(query))
        else:
            uname = query.lstrip("@").lower()
            result = await session.execute(
                select(Order)
                .join(User, User.id == Order.user_id)
                .where(func.lower(User.username) == uname)
                .order_by(Order.created_at.desc())
                .limit(1)
            )
            order = result.scalars().first()
    if not order:
        kb = InlineKeyboardBuilder()
        kb.button(text=get_text(lang, "admin.balance_back_btn"), callback_data="config_orders_menu")
        kb.adjust(1)
        await message.answer(get_text(lang, "admin.orders_not_found"), reply_markup=kb.as_markup())
        await state.clear()
        return
    await _send_order_detail(message, lang, order.id, edit=False)


@router.callback_query(F.data == "config_cancel")
async def config_cancel(callback: CallbackQuery, state: FSMContext, bot: Bot, cleaner: MessageCleaner, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    data = await state.get_data()
    return_to = data.get("return_to")
    await state.clear()
    if return_to == "fragment":
        await config_cookies_menu(callback, state, lang)
    elif return_to == "p2p":
        await config_p2p_menu(callback, state, lang)
    elif return_to == "general":
        await config_general_menu(callback, state, lang)
    elif return_to == "required_channels":
        await config_required_channels_menu(callback, state, lang)
    elif return_to == "users":
        await config_users_menu(callback, state, lang)
    elif return_to == "orders":
        await config_orders_menu(callback, state, lang)
    else:
        panel_text, markup = await _build_config_panel(bot, cleaner, lang)
        await callback.message.edit_text(panel_text, reply_markup=markup)
    await callback.answer(get_text(lang, "admin.config_cancelled"))

@router.message(Command("retry"))
async def retry_cmd(message: Message, bot: Bot, cleaner: MessageCleaner, lang: str = "en"):
    if not is_admin(message.from_user.id):
        return

    args = message.text.split()
    if len(args) < 2 or not args[1].isdigit():
        await message.answer(get_text(lang, "admin.order_retry_instructions"))
        return

    order_id = int(args[1])
    
    async with async_session_factory() as session:
        result = await session.execute(select(Order).where(Order.id == order_id))
        order = result.scalar_one_or_none()

        if not order:
            await message.answer(get_text(lang, "admin.order_not_found"))
            return

        if order.status == "completed":
            await message.answer(get_text(lang, "admin.order_already_completed"))
            return

        current_attempts = getattr(order, 'attempts', 0)
        if current_attempts >= 3:
            await message.answer(get_text(lang, "admin.order_retry_limit", id=order_id))
            return

        try:
            order.attempts = current_attempts + 1
            await session.commit()

            success = await enqueue_order(cleaner.redis, order.id)

            if success:
                await message.answer(get_text(lang, "admin.order_retry_success", id=order_id))
            else:
                raise Exception("The queue system rejected the request")

        except Exception as e:
            await session.rollback()
            error_msg = str(e)
            
            await message.answer(
                get_text(lang, "admin.order_retry_failed", id=order_id, attempt=order.attempts, error=error_msg)
            )
            
            if order.attempts >= 3:
                order.status = "failed"
                await session.commit()
                await message.answer(get_text(lang, "admin.order_final_fail_admin", id=order_id))
                return

@router.message(Command("send"))
async def manual_send_command(message: Message, bot: Bot, cleaner: MessageCleaner, lang: str = "en"):
    if not is_admin(message.from_user.id):
        return

    args = message.text.split()
    if len(args) < 2 or not args[1].isdigit():
        await message.answer(get_text(lang, "admin.manual_send_instruction"))
        return

    order_id = int(args[1])
    
    async with async_session_factory() as session:
        result = await session.execute(select(Order).where(Order.id == order_id))
        order = result.scalar_one_or_none()

        if not order:
            await message.answer(get_text(lang, "admin.order_not_found"))
            return

        if order.status in ["completed", "cancelled"]:
            await message.answer(f"❌ Заказ #{order_id} имеет статус {order.status}. Ручная отправка невозможна.")
            return

        builder = InlineKeyboardBuilder()
        builder.button(
            text="✅ Completed", 
            callback_data=f"admin_manual_confirm:{order_id}"
        )
        builder.button(
            text="❌ Cancel", 
            callback_data="admin_cancel_op"
        )
        builder.adjust(1)

        await message.answer(
            f"❓ <b>Подтверждение ручной отправки</b>\n\n"
            f"Заказ: #{order_id}\n"
            f"Статус: {order.status}\n"
            f"Сумма: {order.stars_amount} ⭐\n\n"
            f"Вы уверены, что хотите принудительно отправить этот заказ через Fragment?",
            reply_markup=builder.as_markup(),
            parse_mode="HTML"
        )

@router.callback_query(F.data == "admin_cancel_op")
async def cancel_operation(callback: CallbackQuery):
    await callback.message.delete()
    await callback.answer("Операция отменена")

@router.callback_query(F.data.startswith("admin_manual_confirm:"))
async def process_manual_send(callback: CallbackQuery, bot: Bot, cleaner: MessageCleaner, lang: str = "en"):
    from bot.utils.time_utils import get_local_time
    from bot.services.queue import mark_completed
    from sqlalchemy import select
    from bot.database.models import Order, User
    
    order_id = int(callback.data.split(":")[1])

    async with async_session_factory() as session:
        result = await session.execute(select(Order).where(Order.id == order_id))
        order = result.scalar_one_or_none()

        if not order:
            await callback.answer("❌ Заказ не найден.", show_alert=True)
            return

        try:
            # 1. Меняем статус
            order.status = "completed"
            order.completed_at = get_local_time()
            await session.commit()
            
            # 2. Убираем из очереди Redis
            if cleaner.redis:
                await mark_completed(cleaner.redis, order_id)

            # 3. Отвечаем админу
            await callback.message.edit_text(
                f"✅ <b>Заказ #{order_id} подтвержден вручную.</b>\n"
                f"Статус обновлен, закупка пропущена."
            )
            
            # 4. Уведомляем юзера
            try:
                user_res = await session.execute(select(User).where(User.id == order.user_id))
                user = user_res.scalar()
                u_lang = user.language_code if user else "en"
                
                await bot.send_message(
                    chat_id=order.user_id,
                    text=get_text(u_lang, "fulfillment.completed", 
                                  id=order.id, 
                                  amount=order.stars_amount, 
                                  recipient=order.recipient_username),
                    parse_mode="HTML"
                )
            except Exception as e:
                logger.error(f"User notify error: {e}")

        except Exception as e:
            await session.rollback()
            logger.error(f"Manual confirm error: {e}")
            await callback.message.edit_text(f"❌ Ошибка: {str(e)}")

@router.message(Command("cancel"))
async def cancel_cmd(message: Message, bot: Bot, cleaner: MessageCleaner, lang: str = "en"):
    if not is_admin(message.from_user.id):
        return
    
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip().isdigit():
        await message.answer(get_text(lang, "admin.cancel_usage"))
        return
        
    order_id = int(parts[1].strip())
    
    async with async_session_factory() as session:
        order = await session.get(Order, order_id)
        
        if not order:
            await message.answer(get_text(lang, "admin.cancel_not_found"))
            return

        if order.status == "completed":
            await message.answer(get_text(lang, "admin.cancel_order_already_in_process"))
            return

        if order.status == "cancelled":
            await message.answer(get_text(lang, "admin.cancel_order_already_cancelled"))
            return

        from bot.database.models import PaymentReservation
        pris = await session.execute(
            select(PaymentReservation).where(
                PaymentReservation.order_id == order.id,
                PaymentReservation.status == "reserved",
            )
        )
        for pr in pris.scalars().all():
            pr.status = "expired"
        
        order.status = "cancelled"
        if hasattr(order, 'attempts'):
            order.attempts = 0
            
        await session.commit()

    removed = await remove_from_queue(cleaner.redis, order_id)
    
    await message.answer(get_text(lang, "admin.cancel_done", id=order_id, removed=removed))
    
    try:
        await bot.send_message(
            order.user_id, 
            get_text(lang, "admin.cancel_user_inform", id=str(order_id))
        )
    except Exception:
        pass

@router.message(Command("auth"))
async def auth_cmd(message: Message, state: FSMContext, lang: str = "en"):
    if not is_admin(message.from_user.id):
        return
    kb = InlineKeyboardBuilder()
    kb.button(text=get_text(lang, "admin.auth_card"), callback_data="auth_card")
    kb.button(text=get_text(lang, "admin.auth_fragment"), callback_data="auth_fragment")
    kb.adjust(2)
    await message.answer(get_text(lang, "admin.auth_header"), reply_markup=kb.as_markup())

@router.callback_query(F.data == "auth_card")
async def auth_card_cb(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    listener = get_humo_listener()
    session_str = await get_config_value("HUMO_SESSION_STRING")
    listener_started = bool(listener and getattr(listener, "_started", False))
    session_ok = bool(session_str and listener_started)
    if session_ok:
        kb = InlineKeyboardBuilder()
        kb.button(text=get_text(lang, "admin.auth_userbot_continue"), callback_data="auth_card_continue")
        kb.button(text=get_text(lang, "admin.auth_userbot_cancel"), callback_data="auth_card_cancel")
        kb.adjust(2)
        await callback.message.edit_text(
            get_text(lang, "admin.auth_userbot_active"),
            reply_markup=kb.as_markup()
        )
        await callback.answer()
        return
    text = get_text(lang, "admin.userbot_unauthorized") + "\n\n" + get_text(lang, "admin.auth_phone_prompt")
    await state.set_state(AdminHumoAuthState.waiting_phone)
    await callback.message.edit_text(text)
    await callback.answer()

@router.callback_query(F.data == "auth_card_continue")
async def auth_card_continue(callback: CallbackQuery, state: FSMContext, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await state.set_state(AdminHumoAuthState.waiting_phone)
    await callback.message.answer(get_text(lang, "admin.auth_phone_prompt"))
    await callback.answer()

@router.callback_query(F.data == "auth_card_cancel")
async def auth_card_cancel(callback: CallbackQuery, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer(get_text(lang, "admin.config_cancelled"))

@router.callback_query(F.data == "auth_fragment")
async def auth_fragment_cb(callback: CallbackQuery, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    frag = await fragment_service.health_check()
    if frag.get("ok"):
        kb = InlineKeyboardBuilder()
        kb.button(text=get_text(lang, "admin.auth_fragment_continue"), callback_data="auth_fragment_continue")
        kb.button(text=get_text(lang, "admin.auth_fragment_cancel"), callback_data="auth_fragment_cancel")
        kb.adjust(2)
        await callback.message.edit_text(
            get_text(lang, "admin.auth_fragment_operational"),
            reply_markup=kb.as_markup()
        )
        await callback.answer()
    else:
        await callback.message.edit_text(get_text(lang, "admin.fragment_auth_error", id=0, err=frag.get("error")))
        await callback.answer()

@router.callback_query(F.data == "auth_fragment_continue")
async def auth_fragment_continue(callback: CallbackQuery, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer(get_text(lang, "admin.auth_fragment_help"))

@router.callback_query(F.data == "auth_fragment_cancel")
async def auth_fragment_cancel(callback: CallbackQuery, lang: str = "en"):
    if not is_admin(callback.from_user.id):
        await callback.answer()
        return
    await callback.answer(get_text(lang, "admin.config_cancelled"))

@router.message(AdminHumoAuthState.waiting_phone)
async def humo_auth_phone(message: Message, state: FSMContext, lang: str = "en"):
    if not is_admin(message.from_user.id):
        return
    phone = message.text.strip()
    listener = get_humo_listener()
    if not listener:
        await message.answer(get_text(lang, "admin.auth_listener_unavailable"))
        await state.clear()
        return
    try:
        await listener.authorize_new_session(phone)
        await state.update_data(phone=phone)
        await state.set_state(AdminHumoAuthState.waiting_code)
        await message.answer(get_text(lang, "admin.auth_code_sent"))
    except Exception as e:
        await state.clear()
        err_msg = str(e)
        localized_err = get_text(lang, err_msg) if "error." in err_msg else err_msg
        await message.answer(get_text(lang, "admin.auth_failed_send_code", error=localized_err))

@router.message(AdminHumoAuthState.waiting_code)
async def humo_auth_code(message: Message, state: FSMContext, lang: str = "en"):
    if not is_admin(message.from_user.id):
        return
    data = await state.get_data()
    phone = data.get("phone")
    code = message.text.strip()
    listener = get_humo_listener()
    if not listener:
        await message.answer(get_text(lang, "admin.auth_listener_unavailable"))
        await state.clear()
        return
    try:
        result = await listener.complete_auth_code(phone, code)
        if result == "PASSWORD_REQUIRED":
            await state.set_state(AdminHumoAuthState.waiting_password)
            await message.answer(get_text(lang, "admin.auth_2fa_prompt"))
        else:
            await state.clear()
            masked = result[:6] + "..." + result[-6:]
            await message.answer(
                get_text(lang, "admin.auth_userbot_authorized", session=masked)
            )
    except Exception as e:
        await state.clear()
        err_msg = str(e)
        localized_err = get_text(lang, err_msg) if "error." in err_msg else err_msg
        await message.answer(get_text(lang, "admin.auth_failed_complete", error=localized_err))

@router.message(AdminHumoAuthState.waiting_password)
async def humo_auth_password(message: Message, state: FSMContext, lang: str = "en"):
    if not is_admin(message.from_user.id):
        return
    data = await state.get_data()
    phone = data.get("phone")
    password = message.text
    listener = get_humo_listener()
    if not listener:
        await message.answer(get_text(lang, "admin.auth_listener_unavailable"))
        await state.clear()
        return
    try:
        new_session = await listener.complete_auth_password(phone, password)
        await state.clear()
        masked = new_session[:6] + "..." + new_session[-6:]
        await message.answer(
            get_text(lang, "admin.auth_userbot_2fa_authorized", session=masked)
        )
    except Exception as e:
        await state.clear()
        err_msg = str(e)
        localized_err = get_text(lang, err_msg) if "error." in err_msg else err_msg
        await message.answer(get_text(lang, "admin.auth_failed_verify", error=localized_err))
