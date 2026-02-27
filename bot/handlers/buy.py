from aiogram import Router, F
from aiogram.filters import Command, StateFilter
from aiogram.types import Message, CallbackQuery, ReplyKeyboardRemove
from aiogram.fsm.context import FSMContext
from bot.states import BuyStarsState
from bot.keyboards.reply import (
    request_user_kb, main_menu_kb, buy_recipient_kb, 
    buy_amount_kb, buy_custom_amount_kb, buy_confirm_kb, cancel_home_kb, order_detail_kb,
    cancel_confirm_kb, payment_kb
)
from bot.utils.payment import show_payment_instructions
from bot.database.core import async_session_factory
from bot.database.models import User, Order
from bot.services.cleaner import MessageCleaner
from bot.utils.msg import send_section, send_transient, format_number, generate_steps, purge_after_batch
from sqlalchemy import select
from bot.locales.texts import get_text, get_all_variants
from bot.keyboards.inline import amount_options_kb
from bot.services.fragment import fragment_service
from bot.database.models import Transaction, PaymentReservation
from bot.services.queue import enqueue_order
from redis.asyncio import Redis
from bot.config import config
from bot.services.p2p import reserve_unique_amount, is_night_silence_now
from bot.services.config_store import get_config_value
from sqlalchemy import and_, func
from datetime import datetime, timedelta
import logging
import re

router = Router()
logger = logging.getLogger(__name__)

def _parse_restricted_users(raw: str | None) -> set[int]:
    if not raw:
        return set()
    parts = [p.strip() for p in str(raw).split(",") if p.strip()]
    ids: set[int] = set()
    for p in parts:
        if p.isdigit():
            ids.add(int(p))
    return ids

@router.message(Command("buy"))
async def cmd_buy(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    """Command shortcut for Buy Stars section"""
    await state.clear()
    user = message.from_user
    try:
        block_key = f"spam:new_orders:block:{user.id}"
        blocked = await cleaner.redis.get(block_key)
        if blocked:
            await send_transient(message, cleaner, get_text(lang, "buy.too_many_new_orders"))
            return
    except Exception as e:
        logger.exception(f"Failed to check new orders block for user {user.id}: {e}")
    # Gate: prevent new order if user has an unpaid order
    async with async_session_factory() as session:
        res = await session.execute(
            select(Order).where(
                Order.user_id == user.id, 
                Order.status.in_(["pending", "awaiting_payment"])
            ).order_by(Order.created_at.desc())
        )
        existing = res.scalars().first()
        if existing:
            await send_section(
                message,
                cleaner,
                get_text(
                    lang,
                    "buy.operation_in_progress",
                    id=existing.id,
                    status=get_text(lang, "orders.active")
                ),
                reply_markup=cancel_home_kb(lang),
                parse_mode="HTML",
                section="buy_error",
                force_purge=True,
                keep_source_message=False
            )
            return
    await state.update_data(recipient=user.username, recipient_id=user.id)
    # Add parse_mode="HTML" to send_section call for recipient default message
    await send_section(
        message, 
        cleaner,
        get_text(lang, "buy.recipient_default", user=user.username),
        reply_markup=buy_recipient_kb(lang, show_me_btn=False),
        parse_mode="HTML",
        section="buy_cmd",  # Different section name to trigger purge
        force_purge=True,
        keep_source_message=True
    )
    await state.set_state(BuyStarsState.choose_recipient)

@router.message(F.text.in_(get_all_variants("menu.buy")))
async def start_buy_flow(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    await state.clear()
    user = message.from_user
    try:
        block_key = f"spam:new_orders:block:{user.id}"
        blocked = await cleaner.redis.get(block_key)
        if blocked:
            await send_transient(message, cleaner, get_text(lang, "buy.too_many_new_orders"))
            return
    except Exception as e:
        logger.exception(f"Failed to check new orders block for user {user.id}: {e}")
    # Gate: prevent new order if user has an unpaid order
    async with async_session_factory() as session:
        res = await session.execute(
            select(Order).where(
                Order.user_id == user.id, 
                Order.status.in_(["pending", "awaiting_payment"])
            ).order_by(Order.created_at.desc())
        )
        existing = res.scalars().first()
        if existing:
            await send_section(
                message,
                cleaner,
                get_text(
                    lang,
                    "buy.operation_in_progress",
                    id=existing.id,
                    status=get_text(lang, "orders.active")
                ),
                reply_markup=cancel_home_kb(lang),
                parse_mode="HTML",
                section="buy_error",
                force_purge=True,
                keep_source_message=False
            )
            return
    await state.update_data(recipient=user.username, recipient_id=user.id)
    
    await send_section(
        message, 
        cleaner,
        get_text(lang, "buy.recipient_default", user=user.username),
        reply_markup=buy_recipient_kb(lang, show_me_btn=False),
        parse_mode="HTML",
        section="buy",
        force_purge=True,
        keep_source_message=True  # Keep command/button message
    )
    await state.set_state(BuyStarsState.choose_recipient)

@router.message(BuyStarsState.choose_recipient, F.text.in_(get_all_variants("buy.select_me")))
async def select_yourself_btn(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    user = message.from_user
    if not user.username:
        await state.update_data(recipient_id=user.id)
        await send_section(
            message,
            cleaner,
            get_text(lang, "buy.recipient_username_not_found_manual"), 
            reply_markup=cancel_home_kb(lang),
            parse_mode="HTML",
            section="buy",
            force_purge=True
        )
        await state.set_state(BuyStarsState.enter_recipient_manual)
        return
    await state.update_data(recipient=user.username, recipient_id=user.id)
    await send_section(
        message,
        cleaner,
        get_text(lang, "buy.recipient_default", user=user.username),
        reply_markup=buy_recipient_kb(lang, show_me_btn=False),
        parse_mode="HTML",
        section="buy",
        force_purge=True,
        keep_source_message=False
    )

@router.message(F.user_shared)
async def on_user_shared(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    shared_user_id = message.user_shared.user_id
    username = None

    try:
        user_chat = await message.bot.get_chat(shared_user_id)
        username = user_chat.username
    except Exception as e:
        logger.warning(f"Couldn't get username for ID {shared_user_id}: {e}")
    if not username:
        await state.update_data(recipient_id=shared_user_id)
        await send_section(
            message,
            cleaner,
            get_text(lang, "buy.recipient_username_not_found_manual"),
            reply_markup=cancel_home_kb(lang),
            parse_mode="HTML",
            section="buy",
            force_purge=True
        )
        await state.set_state(BuyStarsState.enter_recipient_manual)
        return

    await state.update_data(recipient=username, recipient_id=shared_user_id)
    
    is_me = (shared_user_id == message.from_user.id)
    
    await send_section(
        message,
        cleaner,
        get_text(lang, "buy.recipient_selected", user=username),
        reply_markup=buy_recipient_kb(lang, show_me_btn=not is_me),
        parse_mode="HTML",
        section="buy",
        force_purge=True,
        keep_source_message=False
    )

@router.message(BuyStarsState.enter_recipient_manual, F.text.in_(get_all_variants("common.home")))
async def manual_cancel_to_main(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    await state.clear()
    await send_section(
        message, cleaner, get_text(lang, "start.welcome", user=message.from_user.username),
        reply_markup=main_menu_kb(lang),
        parse_mode="HTML",
        section="main", 
        force_purge=True
    )

@router.message(BuyStarsState.enter_recipient_manual)
async def manual_username_input(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    username = message.text.replace("@", "").strip()
    
    if not re.fullmatch(r"^[a-zA-Z0-9_]{3,32}$", username):
        await send_transient(
            message, 
            cleaner, 
            get_text(lang, "buy.recipient_username_error"),
        )
        return

    await state.update_data(recipient=username)
    
    await send_section(
        message,
        cleaner,
        get_text(lang, "buy.recipient_selected", user=username),
        reply_markup=buy_recipient_kb(lang, show_me_btn=True),
        parse_mode="HTML",
        section="buy",
        force_purge=True
    )
    await state.set_state(BuyStarsState.choose_recipient)

@router.message(BuyStarsState.choose_recipient, F.text.in_(get_all_variants("buy.continue")))
async def continue_to_amount(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    data = await state.get_data()
    recipient = data.get('recipient')
    
    min_stars_raw = await get_config_value("STAR_MIN")
    max_stars_raw = await get_config_value("STAR_MAX")
    min_stars = int(min_stars_raw) if min_stars_raw else 50
    max_stars = int(max_stars_raw) if max_stars_raw else 3000
    steps = generate_steps(min_stars, max_stars)

    sent = await send_section(
        message,
        cleaner,
        get_text(lang, "buy.select_amount", user=recipient, min=format_number(min_stars), max=format_number(max_stars)),
        reply_markup=buy_amount_kb(lang),
        parse_mode="HTML",
        section="buy",
        force_purge=True,
        keep_source_message=False,
        defer_purge=True
    )

    msg = await message.answer(
        get_text(lang, "buy.choose_package"),
        reply_markup=amount_options_kb(steps=steps, page=1)
    )
    await cleaner.add(message.chat.id, msg.message_id)
    await purge_after_batch(message, cleaner, sent.message_id, keep_source_message=False, extra_exclude_ids=[msg.message_id])

    await state.set_state(BuyStarsState.choose_amount)

@router.callback_query(BuyStarsState.choose_amount, F.data.startswith("buy_page_"))
async def change_amount_page(callback: CallbackQuery, cleaner: MessageCleaner):
    await callback.answer()
    page = int(callback.data.split("_")[2])
    min_stars_raw = await get_config_value("STAR_MIN")
    max_stars_raw = await get_config_value("STAR_MAX")
    min_stars = int(min_stars_raw) if min_stars_raw else 50
    max_stars = int(max_stars_raw) if max_stars_raw else 3000
    steps = generate_steps(min_stars, max_stars)
    await callback.message.edit_reply_markup(reply_markup=amount_options_kb(steps=steps, page=page))
    await cleaner.add(callback.message.chat.id, callback.message.message_id)

@router.callback_query(BuyStarsState.choose_amount, F.data.startswith("buy_amount_"))
async def select_amount_inline(callback: CallbackQuery, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    await callback.answer()
    amount = int(callback.data.split("_")[2])
    await state.update_data(amount=amount)
    
    await show_confirmation(callback.message, state, cleaner, lang)

@router.message(BuyStarsState.choose_amount, F.text.in_(get_all_variants("buy.custom_amount")))
async def custom_amount_btn(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    data = await state.get_data()
    recipient = data.get('recipient')
    
    min_stars_raw = await get_config_value("STAR_MIN")
    max_stars_raw = await get_config_value("STAR_MAX")
    min_stars = int(min_stars_raw) if min_stars_raw else 50
    max_stars = int(max_stars_raw) if max_stars_raw else 10000

    await send_section(
        message,
        cleaner,
        get_text(lang, "buy.enter_custom", user=recipient, min=format_number(min_stars), max=format_number(max_stars)), 
        reply_markup=buy_custom_amount_kb(lang),
        parse_mode="HTML",
        section="buy",
        force_purge=True,
        keep_source_message=False
    )
    await state.set_state(BuyStarsState.enter_amount)

@router.message(BuyStarsState.enter_amount, F.text.in_(get_all_variants("common.back")))
async def back_from_custom_amount(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    data = await state.get_data()
    recipient = data.get('recipient')
    
    min_stars_raw = await get_config_value("STAR_MIN")
    max_stars_raw = await get_config_value("STAR_MAX")
    min_stars = int(min_stars_raw) if min_stars_raw else 50
    max_stars = int(max_stars_raw) if max_stars_raw else 3000
    steps = generate_steps(min_stars, max_stars)

    sent = await send_section(
        message, 
        cleaner,
        get_text(lang, "buy.select_amount", user=recipient, min=format_number(min_stars), max=format_number(max_stars)),
        reply_markup=buy_amount_kb(lang),
        parse_mode="HTML",
        section="buy",
        force_purge=True,
        keep_source_message=False,
        defer_purge=True
    )
    
    msg = await message.answer(
        get_text(lang, "buy.choose_package"),
        reply_markup=amount_options_kb(steps=steps, page=1)
    )
    await cleaner.add(message.chat.id, msg.message_id)
    await purge_after_batch(message, cleaner, sent.message_id, keep_source_message=False, extra_exclude_ids=[msg.message_id])
    
    await state.set_state(BuyStarsState.choose_amount)

@router.message(BuyStarsState.enter_amount)
async def enter_amount_text(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    min_stars_raw = await get_config_value("STAR_MIN")
    max_stars_raw = await get_config_value("STAR_MAX")
    min_stars = int(min_stars_raw) if min_stars_raw else 50
    max_stars = int(max_stars_raw) if max_stars_raw else 3000

    try:
        amount = int(message.text)
        if amount < min_stars or amount > max_stars:
            raise ValueError
    except ValueError:
        await send_transient(message, cleaner, get_text(lang, "buy.invalid_amount", min=format_number(min_stars), max=format_number(max_stars)))
        return

    await state.update_data(amount=amount)
    await show_confirmation(message, state, cleaner, lang)

async def show_confirmation(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    data = await state.get_data()
    recipient = data['recipient']
    amount = data['amount']
    # Price per 1 Star in UZS from DB, fallback to config default
    from bot.config import config
    per_star_str = await get_config_value("PRICE_PER_STAR_UZS")
    try:
        per_star = int(per_star_str) if per_star_str else int(config.PRICE_PER_STAR_UZS)
    except Exception:
        per_star = int(config.PRICE_PER_STAR_UZS)
    price = int(amount * per_star)

    await state.update_data(price=price)
    
    text = get_text(lang, "buy.confirm_title", recipient=recipient, amount=amount, price=format_number(price))
    
    await send_section(
        message,
        cleaner,
        text,
        reply_markup=buy_confirm_kb(lang),
        parse_mode="HTML",
        section="buy",
        force_purge=True,
        keep_source_message=False
    )
    await state.set_state(BuyStarsState.confirm_order)

@router.message(BuyStarsState.confirm_order, F.text.in_(get_all_variants("buy.confirm_btn")))
async def confirm_order(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    data = await state.get_data()
    
    async with async_session_factory() as session:
        result = await session.execute(select(User).where(User.id == message.from_user.id))
        user = result.scalars().first()
        if not user:
            user = User(
                id=message.from_user.id,
                username=message.from_user.username,
                full_name=message.from_user.full_name,
                language_code=None
            )
            session.add(user)
            await session.flush()
        raw_restricted = await get_config_value("RESTRICTED_USERS", session=session)
        restricted_ids = _parse_restricted_users(raw_restricted)
        if message.from_user.id in restricted_ids:
            await send_transient(message, cleaner, get_text(lang, "buy.restricted_user"))
            return

        order = Order(
            user_id=user.id,
            recipient_username=data['recipient'],
            stars_amount=data['amount'],
            price_amount=data['price'],
            currency="UZS"
        )
        session.add(order)
        await session.commit()
        await session.refresh(order)
        try:
            key = f"spam:new_orders:{message.from_user.id}"
            cur = await cleaner.redis.incr(key)
            await cleaner.redis.expire(key, 600)
            if cur and int(cur) >= 3:
                await send_transient(message, cleaner, get_text(lang, "buy.creating_orders_too_often"))
                block_key = f"spam:new_orders:block:{message.from_user.id}"
                await cleaner.redis.set(block_key, "1", ex=600)
        except Exception as e:
            logger.exception(f"Failed to update new orders spam counters for user {message.from_user.id}: {e}")
        
        from bot.config import config as _cfg
        ttl_raw = await get_config_value("ORDER_TTL_SECONDS", session=session)
        try:
            ttl = int(ttl_raw) if ttl_raw and ttl_raw.isdigit() else int(_cfg.ORDER_TTL_SECONDS)
        except Exception:
            ttl = int(_cfg.ORDER_TTL_SECONDS)
        from datetime import timedelta
        expires_at = (order.created_at or order.created_at).replace(microsecond=0) + timedelta(seconds=ttl)

        text = get_text(
            lang,
            "buy.order_created",
            id=order.id,
            status=get_text(lang, f"orders.{order.status}"),
            recipient=data['recipient'],
            amount=data['amount'],
            price=format_number(data['price']),
            date=order.created_at.strftime("%Y-%m-%d %H:%M:%S"),
            expires=expires_at.strftime("%Y-%m-%d %H:%M:%S")
        )
        if order.status in ("pending", "awaiting_payment"):
            text += get_text(lang, "orders.detail_footer")

        await send_section(
            message,
            cleaner,
            text,
            reply_markup=order_detail_kb(order.status, lang, show_back=False, show_home=True),
            parse_mode="HTML",
            section="buy",
            force_purge=True,
            keep_source_message=False
        )
    # Keep state active for actions (Pay/Cancel)
    await state.update_data(created_order_id=order.id)
    await state.set_state(BuyStarsState.order_created)

@router.message(BuyStarsState.order_created, F.text.in_(get_all_variants("buy.cancel_order")))
async def cancel_created_order_prompt(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    """
    Shows a confirmation prompt before cancelling the newly created order.
    """
    await send_section(
        message,
        cleaner,
        get_text(lang, "orders.cancel_warning"),
        reply_markup=cancel_confirm_kb(lang),
        parse_mode="HTML",
        section="buy",
        force_purge=False,
        keep_source_message=False
    )

@router.message(BuyStarsState.order_created, F.text.in_(get_all_variants("common.yes")))
async def cancel_yes_buy(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    data = await state.get_data()
    order_id = data.get('created_order_id')
    
    async with async_session_factory() as session:
        # Secure: Ensure order belongs to user
        result = await session.execute(
            select(Order).where(Order.id == order_id, Order.user_id == message.from_user.id)
        )
        order = result.scalars().first()
        
        if order and order.status == "pending":
            from bot.database.models import PaymentReservation
            pris = await session.execute(
                select(PaymentReservation).where(PaymentReservation.order_id == order.id, PaymentReservation.status == "reserved")
            )
            for pr in pris.scalars().all():
                pr.status = "expired"
            order.status = "cancelled"
            await session.commit()
            # Consolidated response: Cancellation message + Home button
            await send_section(
                message, 
                cleaner,
                get_text(lang, "buy.order_cancelled"),
                reply_markup=cancel_home_kb(lang),
                parse_mode="HTML",
                section="buy_cancelled",
                force_purge=True,
                keep_source_message=True
            )
        else:
             await state.update_data(payment_instructions_shown=True)
             await send_section(
                 message,
                 cleaner,
                 get_text(lang, "buy.cannot_cancel"),
                 reply_markup=payment_kb(lang),
                 parse_mode="HTML",
                 section="buy_error",
                 force_purge=True,
                 keep_source_message=False
             )

@router.message(BuyStarsState.order_created, F.text.in_(get_all_variants("common.no")))
async def cancel_no_buy(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    data = await state.get_data()
    order_id = data.get('created_order_id')
    
    if not order_id:
        await send_transient(message, cleaner, get_text(lang, "orders.not_found"))
        return

    async with async_session_factory() as session:
        result = await session.execute(
            select(Order).where(Order.id == order_id, Order.user_id == message.from_user.id)
        )
        order = result.scalars().first()
        
        if not order:
            await send_transient(message, cleaner, get_text(lang, "orders.not_found"))
            return

        text = get_text(lang, "buy.order_created", id=order.id, status=get_text(lang, f"orders.{order.status}"), recipient=order.recipient_username, amount=order.stars_amount, price=format_number(order.price_amount), date=order.created_at.strftime("%Y-%m-%d %H:%M:%S"))
        if order.status in ("pending", "awaiting_payment"):
            text += get_text(lang, "orders.detail_footer")

        await send_section(
            message,
            cleaner,
            text,
            reply_markup=order_detail_kb(order.status, lang, show_back=False, show_home=True),
            parse_mode="HTML",
            section="buy",
            force_purge=True,
            keep_source_message=False
        )

@router.message(StateFilter(BuyStarsState), F.text.in_(get_all_variants("common.cancel")))
async def cancel_flow_text(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    await state.clear()
    await send_section(
        message,
        cleaner,
        get_text(lang, "buy.cancelled"),
        reply_markup=cancel_home_kb(lang),
        parse_mode="HTML",
        section="cancelled",
        force_purge=True,
        keep_source_message=True
    )
             
@router.message(BuyStarsState.order_created, F.text.in_(get_all_variants("buy.pay_now")))
async def pay_created_order(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    data = await state.get_data()
    order_id = data.get('created_order_id')
    if not order_id:
        await send_transient(message, cleaner, get_text(lang, "orders.not_found"))
        return
    await send_transient(message, cleaner, get_text(lang, "buy.payment_processing"))
    async with async_session_factory() as session:
        result = await session.execute(
            select(Order).where(Order.id == order_id, Order.user_id == message.from_user.id)
        )
        order = result.scalars().first()
        if not order or order.status not in ("pending", "awaiting_payment"):
            await state.update_data(payment_instructions_shown=True)
            await send_section(
                message,
                cleaner,
                get_text(lang, "buy.cannot_cancel"),
                reply_markup=payment_kb(lang),
                parse_mode="HTML",
                section="buy_error",
                force_purge=True,
                keep_source_message=False
            )
            return
        result = await show_payment_instructions(message, session, order, lang, cleaner)
        if not result:
            return
        text, kb = result

    await state.update_data(payment_instructions_shown=True)
    
    await send_section(
        message,
        cleaner,
        text,
        reply_markup=kb,
        parse_mode="HTML",
        section="payment",
        force_purge=True,
        keep_source_message=False
    )
@router.message(BuyStarsState.order_created, F.text.in_(get_all_variants("common.back")))
async def back_from_payment_buy(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    data = await state.get_data()
    if not data.get("payment_instructions_shown"):
        # If not in payment mode, "Back" shouldn't really be here but just in case
        return

    await state.update_data(payment_instructions_shown=False)
    order_id = data.get('created_order_id')
    
    async with async_session_factory() as session:
        result = await session.execute(
            select(Order).where(Order.id == order_id, Order.user_id == message.from_user.id)
        )
        order = result.scalars().first()
        if not order:
            await send_transient(message, cleaner, get_text(lang, "orders.not_found"))
            return

        text = get_text(lang, "buy.order_created", id=order.id, status=get_text(lang, f"orders.{order.status}"), recipient=order.recipient_username, amount=order.stars_amount, price=format_number(order.price_amount), date=order.created_at.strftime("%Y-%m-%d %H:%M:%S"))
        if order.status in ("pending", "awaiting_payment"):
            text += get_text(lang, "orders.detail_footer")

        await send_section(
            message,
            cleaner,
            text,
            reply_markup=order_detail_kb(order.status, lang, show_back=False, show_home=True),
            parse_mode="HTML",
            section="buy",
            force_purge=True,
            keep_source_message=False
        )

@router.message(BuyStarsState.confirm_order, F.text.in_(get_all_variants("common.back")))
async def back_to_amount(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    data = await state.get_data()
    recipient = data.get('recipient')
    
    min_stars_raw = await get_config_value("STAR_MIN")
    max_stars_raw = await get_config_value("STAR_MAX")
    min_stars = int(min_stars_raw) if min_stars_raw else 50
    max_stars = int(max_stars_raw) if max_stars_raw else 3000
    steps = generate_steps(min_stars, max_stars)

    sent = await send_section(
        message, 
        cleaner,
        get_text(lang, "buy.select_amount", user=recipient, min=format_number(min_stars), max=format_number(max_stars)),
        reply_markup=buy_amount_kb(lang),
        parse_mode="HTML",
        section="buy",
        force_purge=True,
        keep_source_message=False,
        defer_purge=True
    )
    
    msg = await message.answer(
        get_text(lang, "buy.choose_package"),
        reply_markup=amount_options_kb(steps=steps, page=1)
    )
    await cleaner.add(message.chat.id, msg.message_id)
    await purge_after_batch(message, cleaner, sent.message_id, keep_source_message=False, extra_exclude_ids=[msg.message_id])
    
    await state.set_state(BuyStarsState.choose_amount)

@router.message(BuyStarsState.choose_amount, F.text.in_(get_all_variants("common.back")))
async def back_to_recipient(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    data = await state.get_data()
    user = message.from_user
    recipient_id = data.get('recipient_id', user.id)
    is_me = (recipient_id == user.id)
    
    await send_section(
        message,
        cleaner,
        get_text(lang, "buy.recipient_selected", user=data.get('recipient')),
        reply_markup=buy_recipient_kb(lang, show_me_btn=not is_me),
        parse_mode="HTML",
        section="buy",
        force_purge=True,
        keep_source_message=False
    )
    await state.set_state(BuyStarsState.choose_recipient)
