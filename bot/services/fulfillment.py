import logging
import asyncio
from typing import Optional
from aiogram import Bot
from redis.asyncio import Redis
from sqlalchemy import select
from bot.database.core import async_session_factory
from bot.database.models import Order, Transaction, User
from bot.locales.texts import get_text
from bot.services.fragment import (
    fragment_service,
    InsufficientBalanceError,
    AuthenticationError,
)
from bot.services.ton import ton_service
from bot.services.admin import notify_admins
from bot.services.queue import (
    acquire_lock, release_lock, increment_attempt,
    is_completed, mark_completed, QUEUE_KEY, get_attempts
)
from bot.config import config
from bot.services.config_store import get_config_value

logger = logging.getLogger(__name__)

async def fulfill_order(bot: Bot, redis: Redis, order_id: int):
    if await is_completed(redis, order_id):
        return
    got_lock = await acquire_lock(redis, order_id, ttl=120)
    if not got_lock:
        return
    try:
        async with async_session_factory() as session:
            order = await session.get(Order, order_id)
            if not order:
                return
            if order.status in ("completed", "failed", "cancelled"):
                await mark_completed(redis, order_id)
                return
            existing_tx = (await session.execute(
                select(Transaction).where(Transaction.order_id == order.id, Transaction.status == "succeeded")
            )).scalars().first()
            if existing_tx:
                order.status = "completed"
                await session.commit()
                await mark_completed(redis, order_id)
                return
            # Blocker: artificial technical work or fragment unhealthy => do not send real money
            tw = await get_config_value("TECHNICAL_WORK_ENABLED", session=session)
            tech_block = str(tw).strip().lower() in ("1", "true", "yes", "on") if tw is not None else False
            frag_ok = False
            try:
                hc = await fragment_service.health_check()
                frag_ok = bool(hc.get("ok"))
            except Exception:
                frag_ok = False
            if tech_block or not frag_ok:
                attempts_now = await get_attempts(redis, order_id)
                if attempts_now == 0:
                    try:
                        user_res = await session.execute(select(User.language_code).where(User.id == order.user_id))
                        u_lang = user_res.scalar() or "en"
                        await bot.send_message(
                            chat_id=order.user_id,
                            text=get_text(u_lang, "fulfillment.tech_work_queue"),
                            parse_mode="HTML"
                        )
                    except Exception as e:
                        logger.exception(f"Failed to send tech work queue notification for order {order_id}: {e}")
                await asyncio.sleep(config.RETRY_BACKOFF_SECONDS)
                await redis.lpush(QUEUE_KEY, order_id)
                return
            balance = await ton_service.check_balance()
            min_bal_str = await get_config_value("TON_MIN_BALANCE", session=session)
            min_bal = float(min_bal_str) if min_bal_str else float(config.TON_MIN_BALANCE)
            if balance < min_bal:
                await notify_admins(bot, "admin.low_ton_balance", balance=balance, min_balance=min_bal, id=order.id)
                await asyncio.sleep(config.RETRY_BACKOFF_SECONDS)
                await redis.lpush(QUEUE_KEY, order_id)
                return
            try:
                success, tx_hash, err = await fragment_service.buy_stars(order.recipient_username, order.stars_amount)
            except Exception as e:
                success, tx_hash, err = False, None, str(e)
            if success:
                tx = Transaction(
                    order_id=order.id,
                    provider_payment_id=tx_hash or "",
                    amount=order.price_amount,
                    status="succeeded"
                )
                session.add(tx)
                order.status = "completed"
                await session.commit()
                # Fetch user language for success notification
                user_res = await session.execute(select(User.language_code).where(User.id == order.user_id))
                u_lang = user_res.scalar() or "en"
                await bot.send_message(
                    chat_id=order.user_id,
                    text=get_text(u_lang, "fulfillment.completed", id=order.id, amount=order.stars_amount, recipient=order.recipient_username),
                    parse_mode="HTML"
                )
                await mark_completed(redis, order_id)
                return
            err_lower = (err or "").lower()
            is_insufficient = "insufficientbalance" in err_lower or "insufficient" in err_lower
            is_auth_error = "authenticationerror" in err_lower or "access denied" in err_lower
            is_user_not_found = "usernotfounderror" in err_lower or "user not found" in err_lower
            is_invalid_amount = "invalidamounterror" in err_lower or "invalid amount" in err_lower
            # Insufficient balance on Fragment wallet → fail the order and notify user + admins
            if is_insufficient:
                order.status = "failed"
                await session.commit()
                # Notify user about failure
                user_res = await session.execute(select(User.language_code).where(User.id == order.user_id))
                u_lang = user_res.scalar() or "en"
                await bot.send_message(
                    chat_id=order.user_id,
                    text=get_text(u_lang, "fulfillment.failed"),
                    parse_mode="HTML"
                )
                # Notify admins with reason
                await notify_admins(bot, "admin.order_failed_retries", id=order.id, err=err or "insufficient_balance")
                await mark_completed(redis, order_id)
                return
            # Auth error → alert admin immediately, re-queue so it retries after cookies are fixed
            # --- Находим блок обработки ошибок (примерно после 100-й строки) ---

            # Обработка Auth Error (Access Denied / Cookies expired)
            if is_auth_error:
                order.attempts = (order.attempts or 0) + 1
                await session.commit()
                
                await notify_admins(bot, "admin.fragment_auth_error", id=order.id, err=err)
                
                if order.attempts >= config.MAX_FULFILL_RETRIES:
                    order.status = "failed"
                    await session.commit()
                    await mark_completed(redis, order_id)
                    return
                
                await asyncio.sleep(config.RETRY_BACKOFF_SECONDS)
                await redis.lpush(QUEUE_KEY, order_id)
                return

            order.attempts = (order.attempts or 0) + 1
            await session.commit()

            attempts_total = order.attempts
            max_retries = config.MAX_FULFILL_RETRIES

            if attempts_total >= max_retries:
                order.status = "failed"
                await session.commit()
                await mark_completed(redis, order_id)
                return
                return
                
            if is_user_not_found or is_invalid_amount:
                order.status = "failed"
                await session.commit()
                user_res = await session.execute(select(User.language_code).where(User.id == order.user_id))
                u_lang = user_res.scalar() or "en"
                await bot.send_message(
                    chat_id=order.user_id,
                    text=get_text(u_lang, "fulfillment.failed"),
                    parse_mode="HTML"
                )
                await notify_admins(bot, "admin.order_failed_retries", id=order.id, err=err)
                await mark_completed(redis, order_id)
                return
            attempts = await increment_attempt(redis, order_id)
            max_retries = config.MAX_FULFILL_RETRIES
            if attempts >= max_retries:
                order.status = "failed"
                await session.commit()
                # Fetch user language for failure notification
                user_res = await session.execute(select(User.language_code).where(User.id == order.user_id))
                u_lang = user_res.scalar() or "en"
                await bot.send_message(
                    chat_id=order.user_id,
                    text=get_text(u_lang, "fulfillment.failed"),
                    parse_mode="HTML"
                )
                await notify_admins(bot, "admin.order_failed_retries", id=order.id, err=err)
                await mark_completed(redis, order_id)
                return
            backoff = config.RETRY_BACKOFF_SECONDS * attempts
            await asyncio.sleep(backoff)
            await redis.lpush(QUEUE_KEY, order_id)
            return
    finally:
        await release_lock(redis, order_id)
