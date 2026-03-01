import asyncio
import logging
import uuid
import sentry_sdk
from sentry_sdk.integrations.logging import LoggingIntegration
from aiogram import Bot, Dispatcher
from aiogram.enums import ParseMode
from aiogram.fsm.storage.redis import RedisStorage
from aiogram.client.default import DefaultBotProperties
import redis.asyncio as redis

from bot.config import config
from bot.database.core import init_db
from bot.services.cleaner import MessageCleaner
from bot.services.subscription import SubscriptionService
from bot.middlewares.tracker import MessageTrackerMiddleware
from bot.middlewares.subscription import SubscriptionMiddleware
import bot.database.models
from bot.services.queue import QUEUE_KEY
from bot.services.fulfillment import fulfill_order
from bot.services.p2p import HumoListener, expire_old_reservations, set_humo_listener
from bot.middlewares.readiness import ReadinessMiddleware
from bot.middlewares.throttling import ThrottlingMiddleware
import httpx
import json
from bot.services.config_store import get_config_value, set_config_value

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

async def bootstrap_config_defaults():
    from bot.config import config
    defaults: dict[str, str] = {
        "TON_MIN_BALANCE": str(config.TON_MIN_BALANCE),
        "STAR_MIN": str(config.STAR_MIN),
        "STAR_MAX": str(config.STAR_MAX),
        "PRICE_PER_STAR_UZS": str(config.PRICE_PER_STAR_UZS),
        "P2P_TTL_SECONDS": str(config.P2P_TTL_SECONDS),
        "MAX_DAILY_TRANSACTIONS": str(config.MAX_DAILY_TRANSACTIONS),
        "P2P_NIGHT_SILENCE_ENABLED": "true" if config.P2P_NIGHT_SILENCE_ENABLED else "false",
        "P2P_NIGHT_SILENCE_FROM": str(config.P2P_NIGHT_SILENCE_FROM),
        "P2P_NIGHT_SILENCE_TO": str(config.P2P_NIGHT_SILENCE_TO),
        "ENVIRONMENT": str(config.ENVIRONMENT),
        "REQUIRED_CHANNELS": ",".join(str(x) for x in config.REQUIRED_CHANNELS) if config.REQUIRED_CHANNELS else "",
        "TECHNICAL_WORK_ENABLED": "false",
        "ORDER_TTL_SECONDS": str(config.ORDER_TTL_SECONDS),
        "ENABLE_CLEARING": "true" if config.ENABLE_CLEARING else "false",
    }
    for key, value in defaults.items():
        try:
            cur = await get_config_value(key)
            if cur is None:
                await set_config_value(key, value)
        except Exception as e:
            logger.exception(f"Failed to bootstrap default for {key}: {e}")

    # Bootstrap HUMO card from env into DB, and derive last4
    try:
        humo_number_env = config.HUMO_CARD_NUMBER
        if humo_number_env:
            current = await get_config_value("HUMO_CARD_NUMBER")
            if current is None:
                await set_config_value("HUMO_CARD_NUMBER", str(humo_number_env))
            import re
            digits = re.sub(r"\D", "", str(humo_number_env))
            if len(digits) >= 4:
                last4 = digits[-4:]
                current_last4 = await get_config_value("HUMO_CARD_LAST_DIGITS")
                if current_last4 is None:
                    await set_config_value("HUMO_CARD_LAST_DIGITS", last4)
        # Bootstrap HUMO session from env into DB if present
        humo_session_env = config.HUMO_SESSION_STRING
        if humo_session_env:
            current_session = await get_config_value("HUMO_SESSION_STRING")
            if current_session is None:
                await set_config_value("HUMO_SESSION_STRING", str(humo_session_env))
    except Exception as e:
        logger.exception(f"Failed to bootstrap HUMO card defaults: {e}")


async def main():
    logger.info("Starting bot...")

    if config.SENTRY_DSN:
        sentry_sdk.init(
            dsn=config.SENTRY_DSN,
            environment=config.ENVIRONMENT,
            integrations=[LoggingIntegration(level=logging.INFO, event_level=logging.ERROR)],
            traces_sample_rate=0.1,
        )
        logger.info("Sentry monitoring initialized")

    redis_client = redis.from_url(
        config.redis_url, 
        health_check_interval=30, 
        retry_on_timeout=True
    )
    storage = RedisStorage(redis=redis_client)
    
    cleaner = MessageCleaner(redis_client)
    
    bot = Bot(token=config.BOT_TOKEN.get_secret_value(), default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher(storage=storage)

    subscription_service = SubscriptionService(bot, redis_client)
    # Inject globally so it's available in chat_member handlers without middleware blocking
    dp["subscription_service"] = subscription_service

    from bot.middlewares.i18n import I18nMiddleware
    dp.message.middleware(ThrottlingMiddleware(redis_client))
    dp.callback_query.middleware(ThrottlingMiddleware(redis_client))
    
    dp.message.middleware(I18nMiddleware())
    dp.callback_query.middleware(I18nMiddleware())
    dp.message.middleware(ReadinessMiddleware(redis_client, bot))
    dp.callback_query.middleware(ReadinessMiddleware(redis_client, bot))
    
    dp.message.middleware(MessageTrackerMiddleware(cleaner))
    dp.callback_query.middleware(MessageTrackerMiddleware(cleaner)) # Ensure callbacks also have cleaner if needed
    
    dp.message.middleware(SubscriptionMiddleware(subscription_service))
    dp.callback_query.middleware(SubscriptionMiddleware(subscription_service))

    await init_db()
    await bootstrap_config_defaults()

    try:
        clearing_raw = await get_config_value("ENABLE_CLEARING")
        if clearing_raw is not None:
            v = str(clearing_raw).strip().lower()
            cleaner.enabled = v in ("1", "true", "yes", "on")
        else:
            cleaner.enabled = bool(config.ENABLE_CLEARING)
    except Exception as e:
        logger.exception(f"Failed to initialize message cleaner toggle: {e}")

    from bot.handlers import start, faq, common, buy, orders, language, settings, admin, fallback
    dp.include_router(start.router)
    dp.include_router(language.router) # Language check might be triggered from start
    dp.include_router(settings.router)
    dp.include_router(buy.router)
    dp.include_router(orders.router)
    dp.include_router(faq.router)
    dp.include_router(common.router)
    dp.include_router(admin.router)
    dp.include_router(fallback.router) # Catch-all handler MUST be last

    async def fulfillment_worker():
        semaphore = asyncio.Semaphore(config.MAX_CONCURRENT_ORDERS)
        
        async def process_item(order_id):
            async with semaphore:
                try:
                    await fulfill_order(bot, redis_client, order_id)
                except Exception as e:
                    logger.exception(f"Fulfillment task error for order {order_id}: {e}")

        while True:
            try:
                item = await redis_client.brpop(QUEUE_KEY, timeout=5)
                if not item:
                    await asyncio.sleep(1)
                    continue
                _, order_id_bytes = item
                order_id = int(order_id_bytes)
                
                # Fire and forget task, managed by semaphore
                asyncio.create_task(process_item(order_id))
            except Exception as e:
                logger.exception(f"Fulfillment worker error: {e}")
                await asyncio.sleep(2)

    humo_listener = HumoListener(bot, redis_client)
    set_humo_listener(humo_listener)
    await humo_listener.start()

    async def ton_rate_monitor_worker():
        key = "ton:rate:last"
        while True:
            try:
                async with httpx.AsyncClient(timeout=15) as client:
                    cg_uzs = await client.get(
                        "https://api.coingecko.com/api/v3/simple/price",
                        params={"ids": "the-open-network", "vs_currencies": "uzs"},
                    )
                    data_uzs = cg_uzs.json() if cg_uzs.status_code == 200 else {}
                    raw = (data_uzs.get("the-open-network") or {}).get("uzs")
                    ton_uzs = float(raw) if raw is not None else None
                    if ton_uzs is None:
                        await asyncio.sleep(3600)
                        continue
                prev_raw = await redis_client.get(key)
                prev = float(prev_raw) if prev_raw else None
                await redis_client.set(key, str(ton_uzs))
                if prev:
                    change = abs(ton_uzs - prev) / prev
                    if change > 0.10:
                        from bot.config import config
                        from bot.services.admin import notify_admins
                        per_star_raw = await get_config_value("PRICE_PER_STAR_UZS")
                        if per_star_raw and str(per_star_raw).isdigit():
                            per_star = int(per_star_raw)
                        else:
                            per_star = int(config.PRICE_PER_STAR_UZS)
                        uzs_100 = per_star * 100
                        ton_for_100 = uzs_100 / ton_uzs if ton_uzs > 0 else 0.0
                        await notify_admins(
                            bot,
                            "admin.ton_rate_changed",
                            price=f"{ton_for_100:.4f}",
                        )
            except Exception as e:
                logger.exception(f"TON rate monitor error: {e}")
            await asyncio.sleep(3600)

    async def ton_wallet_monitor_worker():
        key = "ton:wallet:last"
        from bot.services.fragment import fragment_service
        from bot.services.admin import notify_admins
        while True:
            try:
                frag = await fragment_service.health_check()
                if not frag.get("ok"):
                    await asyncio.sleep(600)
                    continue
                bal_raw = frag.get("balance_ton")
                if bal_raw is None:
                    await asyncio.sleep(600)
                    continue
                try:
                    bal = float(bal_raw)
                except Exception:
                    await asyncio.sleep(600)
                    continue
                prev_raw = await redis_client.get(key)
                prev = float(prev_raw) if prev_raw else None
                await redis_client.set(key, str(bal))
                if prev is not None and bal > prev:
                    diff = bal - prev
                    await notify_admins(bot, "admin.ton_wallet_topped_up", balance=f"{bal:.4f}", diff=f"{diff:.4f}")
            except Exception as e:
                logger.exception(f"TON wallet monitor error: {e}")
            await asyncio.sleep(600)

    await bot.delete_webhook(drop_pending_updates=True)

    instance_id = str(uuid.uuid4())

    async def acquire_leader(ttl: int = 30) -> bool:
        return await redis_client.set("bot:leader", instance_id, ex=ttl, nx=True) is True

    async def renew_leader(ttl: int = 30):
        while True:
            try:
                current = await redis_client.get("bot:leader")
                if current is None or current.decode() != instance_id:
                    return
                await redis_client.expire("bot:leader", ttl)
            except Exception as e:
                logger.exception(f"Leader renewal error: {e}")
                return
            await asyncio.sleep(ttl / 2)

    is_leader = await acquire_leader()
    leader_task = asyncio.create_task(renew_leader()) if is_leader else None

    worker_task = asyncio.create_task(fulfillment_worker()) if is_leader else None
    async def p2p_expiration_worker():
        while True:
            try:
                await expire_old_reservations()
            except Exception as e:
                logger.exception(f"P2P expiration worker error: {e}")
            await asyncio.sleep(60)
    expire_task = asyncio.create_task(p2p_expiration_worker()) if is_leader else None
    ton_monitor_task = asyncio.create_task(ton_rate_monitor_worker()) if is_leader else None
    ton_wallet_task = asyncio.create_task(ton_wallet_monitor_worker()) if is_leader else None

    async def order_expiration_worker():
        from bot.database.core import async_session_factory
        from bot.database.models import Order, User
        from bot.services.config_store import get_config_value
        from bot.locales.texts import get_text
        from sqlalchemy import select, and_, update
        import datetime
        from bot.config import config as _cfg
        key_prefix = "order:ttl_warned:"
        while True:
            try:
                ttl_raw = await get_config_value("ORDER_TTL_SECONDS")
                try:
                    ttl = int(ttl_raw) if ttl_raw and ttl_raw.isdigit() else int(_cfg.ORDER_TTL_SECONDS)
                except Exception:
                    ttl = int(_cfg.ORDER_TTL_SECONDS)
                now = datetime.datetime.utcnow()
                cutoff = now - datetime.timedelta(seconds=ttl)
                warn_before = min(ttl // 2, 900)
                warn_from = now - datetime.timedelta(seconds=ttl - warn_before)
                async with async_session_factory() as session:
                    await session.execute(
                        update(Order)
                        .where(
                            and_(
                                Order.status.in_(["pending", "paid"]),
                                Order.attempts >= 3
                            )
                        )
                        .values(status="failed")
                    )
                    
                    res = await session.execute(
                        select(Order).where(
                            and_(
                                Order.status.in_(["pending", "awaiting_payment", "paid"]),
                                Order.created_at < cutoff,
                                Order.attempts < 3
                            )
                        )
                    )
                    expired = res.scalars().all()
                    if expired:
                        from bot.database.models import PaymentReservation
                        ids = [o.id for o in expired]
                        pris_res = await session.execute(
                            select(PaymentReservation).where(
                                and_(
                                    PaymentReservation.order_id.in_(ids),
                                    PaymentReservation.status == "reserved",
                                )
                            )
                        )
                        for pr in pris_res.scalars().all():
                            pr.status = "expired"
                        for order in expired:
                            order.status = "expired"
                        await session.commit()
                    res_warn = await session.execute(
                        select(Order, User).join(User, Order.user_id == User.id).where(
                            and_(
                                Order.status.in_(["pending", "awaiting_payment", "paid"]),
                                Order.created_at >= warn_from,
                                Order.created_at < cutoff,
                            )
                        )
                    )
                    for order, user in res_warn.all():
                        warn_key = key_prefix + str(order.id)
                        already = await redis_client.get(warn_key)
                        if already:
                            continue
                        u_lang = user.language_code or "en"
                        try:
                            await bot.send_message(
                                chat_id=user.id,
                                text=get_text(u_lang, "orders.expiry_warning", id=order.id),
                                parse_mode="HTML",
                            )
                        except Exception as e:
                            logger.exception(f"Failed to send order expiry warning for order {order.id}: {e}")
                        await redis_client.set(warn_key, "1", ex=ttl)
            except Exception as e:
                logger.exception(f"Order TTL worker error: {e}")
            await asyncio.sleep(60)

    order_ttl_task = asyncio.create_task(order_expiration_worker()) if is_leader else None
    try:
        # Enable 'chat_member' updates to support Smart Subscription Detection
        await dp.start_polling(bot, allowed_updates=["message", "callback_query", "chat_member", "my_chat_member", "inline_query"])
    finally:
        if worker_task:
            worker_task.cancel()
        await humo_listener.stop()
        if expire_task:
            expire_task.cancel()
        if ton_monitor_task:
            ton_monitor_task.cancel()
        if ton_wallet_task:
            ton_wallet_task.cancel()
        if order_ttl_task:
            order_ttl_task.cancel()
        if leader_task:
            leader_task.cancel()
        if is_leader:
            try:
                current = await redis_client.get("bot:leader")
                if current is not None and current.decode() == instance_id:
                    await redis_client.delete("bot:leader")
            except Exception as e:
                logger.exception(f"Failed to release leader lock: {e}")

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Bot stopped")
