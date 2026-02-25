import logging
import asyncio
from datetime import datetime
from aiogram.types import Message
from sqlalchemy import select, func, and_
from bot.locales.texts import get_text
from bot.config import config
from bot.services.config_store import get_config_value
from bot.keyboards.reply import payment_kb
from bot.services.p2p import reserve_unique_amount, is_night_silence_now
from bot.database.models import Order, PaymentReservation
from bot.utils.msg import send_transient

logger = logging.getLogger(__name__)

async def show_payment_instructions(message: Message, session, order: Order, lang: str, cleaner):
    """
    Utility to show payment instructions with all necessary checks.
    Returns True if instructions shown, False if error shown.
    """
    if await is_night_silence_now(session=session):
        quiet_from = (await get_config_value("P2P_NIGHT_SILENCE_FROM", session=session)) or str(config.P2P_NIGHT_SILENCE_FROM)
        quiet_to = (await get_config_value("P2P_NIGHT_SILENCE_TO", session=session)) or str(config.P2P_NIGHT_SILENCE_TO)
        await send_transient(
            message,
            cleaner,
            get_text(lang, "buy.night_silence", from_time=quiet_from, to_time=quiet_to),
            parse_mode="HTML"
        )
        return False

    # Daily hard limit
    start_day = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    paid_today_q = await session.execute(
        select(func.count()).select_from(Order).where(
            and_(Order.created_at >= start_day, Order.status.in_(["paid", "completed"]))
        )
    )
    paid_count = paid_today_q.scalar() or 0
    max_daily_str = await get_config_value("MAX_DAILY_TRANSACTIONS", session=session)
    max_daily = int(max_daily_str) if max_daily_str and max_daily_str.isdigit() else int(config.MAX_DAILY_TRANSACTIONS)
    if paid_count >= max_daily:
        await send_transient(
            message,
            cleaner,
            get_text(lang, "buy.daily_limit_exhausted"),
            parse_mode="HTML"
        )
        return False

    try:
        per_star_str = await get_config_value("PRICE_PER_STAR_UZS", session=session)
        try:
            per_star_current = int(per_star_str) if per_star_str else int(config.PRICE_PER_STAR_UZS)
        except Exception:
            per_star_current = int(config.PRICE_PER_STAR_UZS)
        if order.stars_amount and per_star_current > 0:
            expected_price = int(order.stars_amount * per_star_current)
            current_price = int(round(order.price_amount or 0))
            if current_price != expected_price:
                pris = await session.execute(
                    select(PaymentReservation).where(
                        PaymentReservation.order_id == order.id,
                        PaymentReservation.status == "reserved",
                    )
                )
                for pr in pris.scalars().all():
                    pr.status = "expired"
                order.price_amount = expected_price
                await session.commit()
    except Exception as e:
        logger.exception(f"Failed to re-sync order {order.id} price: {e}")

    existing_q = await session.execute(
        select(
            PaymentReservation.assigned_amount_uzs,
            PaymentReservation.order_id,
            Order.status,
        )
        .join(Order, PaymentReservation.order_id == Order.id)
        .where(
            and_(
                Order.user_id == message.from_user.id,
                PaymentReservation.status == "reserved",
            )
        )
        .limit(1)
    )
    existing = existing_q.first()

    if existing:
        assigned = int(existing[0])
        existing_order_id = int(existing[1])
        existing_status = str(existing[2] or "")
        if existing_order_id != order.id and existing_status not in ("cancelled", "failed"):
            await send_transient(
                message,
                cleaner,
                get_text(
                    lang,
                    "buy.other_operation_in_progress",
                    id=existing_order_id,
                    status=get_text(lang, f"orders.{existing_status}") if existing_status else "",
                )
            )
            return False
    else:
        # Generate unique payment amount
        base = int(round(order.price_amount))
        if base <= 0:
            await send_transient(message, cleaner, get_text(lang, "buy.invalid_base_amount"))
            return False
        assigned = await reserve_unique_amount(order.id, base)
        order.status = "awaiting_payment"
        await session.commit()

    # Get card info
    number = (await get_config_value("HUMO_CARD_NUMBER")) or (config.HUMO_CARD_NUMBER or "")
    last4 = (await get_config_value("HUMO_CARD_LAST_DIGITS")) or (config.HUMO_CARD_LAST_DIGITS or "")
    
    if not last4 and number:
        import re
        digits = re.sub(r"\D", "", str(number))
        if len(digits) >= 4:
            last4 = digits[-4:]
            
    card = number or ("**** **** **** " + (last4 or "XXXX"))
    
    from bot.utils.msg import send_section, format_number
    from bot.services.cleaner import MessageCleaner
    
    text = get_text(lang, "buy.payment_instructions", amount=format_number(assigned), card=card)
    # We can't easily get cleaner here without passing it.
    
    # Let's return text and kb and let the handler call send_section.
    return text, payment_kb(lang)
