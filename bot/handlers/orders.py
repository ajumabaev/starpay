from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from sqlalchemy import select, desc, func
import math
from bot.database.core import async_session_factory
from bot.database.models import Order
from bot.keyboards.reply import orders_menu_kb, order_detail_kb, orders_list_nav_kb, main_menu_kb, cancel_confirm_kb, cancel_home_kb, payment_kb
from bot.utils.payment import show_payment_instructions
from bot.keyboards.orders_kb import orders_list_kb 
from bot.states import OrdersState
from bot.services.cleaner import MessageCleaner
from bot.utils.msg import send_section, send_transient, format_number, purge_after_batch
from bot.locales.texts import get_all_variants, get_text
from bot.services.queue import enqueue_order
from bot.services.p2p import reserve_unique_amount
from bot.services.config_store import get_config_value

async def get_orders_page(session, user_id, filter_type, page: int = 1, per_page: int = 5):
    # Construct base query
    if filter_type == "all":
        filters = []
    elif filter_type == "active":
        filters = [Order.status.in_(["pending", "paid"])]
    else:
        filters = [Order.status == filter_type]
    
    filters.append(Order.user_id == user_id)
    
    # Count total
    count_query = select(func.count(Order.id)).where(*filters)
    total_count = (await session.execute(count_query)).scalar()
    
    # Get items
    query = select(Order).where(*filters).order_by(desc(Order.created_at)).offset((page - 1) * per_page).limit(per_page)
    orders = (await session.execute(query)).scalars().all()
    
    total_pages = math.ceil(total_count / per_page)
    return orders, total_pages

router = Router()

@router.message(Command("orders"))
async def cmd_orders(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    """Command shortcut for Orders section"""
    await state.clear()
    
    # Check if user has any orders
    user_id = message.from_user.id
    async with async_session_factory() as session:
        count_query = select(func.count(Order.id)).where(Order.user_id == user_id)
        total_orders = (await session.execute(count_query)).scalar()
    
    if total_orders == 0:
        await send_section(
            message, 
            cleaner,
            get_text(lang, "orders.no_orders"),
            reply_markup=main_menu_kb(lang),
            section="orders_cmd",
            force_purge=True,
            keep_source_message=True
        )
        return
    
    await send_section(
        message, 
        cleaner,
        get_text(lang, "orders.filter_label"),
        reply_markup=orders_menu_kb(lang),
        section="orders_cmd",  # Different section name to trigger purge
        force_purge=True,
        keep_source_message=True
    )
    await state.set_state(OrdersState.filter_selection)

@router.message(F.text.in_(get_all_variants("menu.orders")))
async def show_orders_menu(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    await state.clear()
    
    # Check if user has any orders
    user_id = message.from_user.id
    async with async_session_factory() as session:
        count_query = select(func.count(Order.id)).where(Order.user_id == user_id)
        total_orders = (await session.execute(count_query)).scalar()
    
    if total_orders == 0:
        await send_section(
            message, 
            cleaner,
            get_text(lang, "orders.no_orders"),
            reply_markup=main_menu_kb(lang),
            section="orders",
            force_purge=True,
            keep_source_message=True
        )
        return
    
    await send_section(
        message, 
        cleaner,
        get_text(lang, "orders.filter_label"),
        reply_markup=orders_menu_kb(lang),
        section="orders",
        force_purge=True,
        keep_source_message=True  # Keep command/button message
    )
    await state.set_state(OrdersState.filter_selection)

@router.message(OrdersState.filter_selection)
async def list_orders_text(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    # Handle Home navigation explicitly while in orders filter selection
    home_variants = get_all_variants("common.home")
    if message.text in home_variants:
        await state.clear()
        await send_section(
            message,
            cleaner,
            get_text(lang, "start.welcome", user=message.from_user.first_name),
            reply_markup=main_menu_kb(lang),
            parse_mode="HTML",
            keep_source_message=True,
            section="home_menu",
            force_purge=True
        )
        return
    
    # Determine filter type based on button text (supports all languages)
    all_variants = get_all_variants("orders.all")
    active_variants = get_all_variants("orders.active")
    completed_variants = get_all_variants("orders.completed")
    cancelled_variants = get_all_variants("orders.cancelled")
    
    if message.text in all_variants:
        filter_type = "all"
    elif message.text in active_variants:
        filter_type = "active"
    elif message.text in completed_variants:
        filter_type = "completed"
    elif message.text in cancelled_variants:
        filter_type = "cancelled"
    else:
        # Fallback - shouldn't happen
        return
    
    async with async_session_factory() as session:
        orders, total_pages = await get_orders_page(session, message.from_user.id, filter_type, page=1)
        
        # Check if filter has any orders
        if not orders:
            await send_section(
                message,
                cleaner,
                get_text(lang, "orders.no_orders"),
                reply_markup=orders_menu_kb(lang),
                section="orders",
                force_purge=True,
                keep_source_message=False
            )
            return
        
        filter_name = get_text(lang, f"orders.{filter_type}")
        
        # Message 1: Filter Label with Reply Keyboard (Back)
        sent = await send_section(
            message,
            cleaner,
            get_text(lang, "orders.header", filter=filter_name),
            reply_markup=orders_list_nav_kb(lang),
            parse_mode="HTML",
            section="orders",
            force_purge=True,
            keep_source_message=False,
            defer_purge=True
        )
        
        # Message 2: Lists with Inline Keyboard
        msg = await message.answer(
            get_text(lang, "orders.select_item"),
            reply_markup=orders_list_kb(orders, page=1, total_pages=total_pages)
        )
        await cleaner.add(message.chat.id, msg.message_id)
        await purge_after_batch(message, cleaner, sent.message_id, keep_source_message=False, extra_exclude_ids=[msg.message_id])
        
    await state.update_data(current_filter=filter_type)
    await state.set_state(OrdersState.view_list)

@router.callback_query(OrdersState.view_list, F.data.startswith("orders_page_"))
async def change_orders_page(callback: CallbackQuery, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    await callback.answer()
    page = int(callback.data.split("_")[2])
    data = await state.get_data()
    filter_type = data.get('current_filter', 'all')
    
    async with async_session_factory() as session:
        orders, total_pages = await get_orders_page(session, callback.from_user.id, filter_type, page)
        
        if not orders and page > 1:
             return

        await callback.message.edit_reply_markup(
            reply_markup=orders_list_kb(orders, page, total_pages)
        )
        await cleaner.add(callback.message.chat.id, callback.message.message_id)

@router.message(OrdersState.view_list, F.text.in_(get_all_variants("common.back")))
async def back_to_filter_selection(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    await send_section(
        message,
        cleaner,
        get_text(lang, "orders.filter_label"),
        reply_markup=orders_menu_kb(lang),
        section="orders",
        force_purge=True,
        keep_source_message=False
    )
    await state.set_state(OrdersState.filter_selection)

@router.callback_query(OrdersState.view_list, F.data.startswith("order_detail_"))
async def show_order_details(callback: CallbackQuery, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    # ... (rest same, except ensures we are in view_detail)
    await callback.answer()
    order_id = int(callback.data.split("_")[2])
    
    async with async_session_factory() as session:
        # Secure: Ensure the order belongs to the user
        result = await session.execute(
            select(Order).where(Order.id == order_id, Order.user_id == callback.from_user.id)
        )
        order = result.scalars().first()
        
        if not order:
            return

        from bot.config import config as _cfg
        ttl_raw = await get_config_value("ORDER_TTL_SECONDS", session=session)
        try:
            ttl = int(ttl_raw) if ttl_raw and ttl_raw.isdigit() else int(_cfg.ORDER_TTL_SECONDS)
        except Exception:
            ttl = int(_cfg.ORDER_TTL_SECONDS)
        expires_at = (order.created_at or order.created_at).replace(microsecond=0)
        from datetime import timedelta
        expires_at = expires_at + timedelta(seconds=ttl)

        text = get_text(
            lang,
            "orders.detail_title",
            id=order.id,
            status=get_text(lang, f"orders.{order.status}"),
            recipient=order.recipient_username,
            amount=order.stars_amount,
            price=format_number(order.price_amount),
            date=order.created_at.strftime('%Y-%m-%d %H:%M'),
            expires=expires_at.strftime('%Y-%m-%d %H:%M')
        )
        if order.status in ("pending", "awaiting_payment"):
            text += get_text(lang, "orders.detail_footer")

        await send_section(
            callback.message,
            cleaner,
            text,
            reply_markup=order_detail_kb(order.status, lang),
            parse_mode="HTML",
            section="orders",
            force_purge=True,
            keep_source_message=False
        )
        
    await state.update_data(viewing_order_id=order_id)
    await state.set_state(OrdersState.view_detail)

# Test helper: simulate payment for pending/awaiting orders
@router.callback_query(OrdersState.view_list, F.data.startswith("order_simulate_pay_"))
async def simulate_payment(callback: CallbackQuery, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    parts = callback.data.split("_")
    if len(parts) < 4:
        await callback.answer(get_text(lang, "orders.invalid_order_id"), show_alert=True)
        return
    try:
        order_id = int(parts[3])
    except Exception:
        await callback.answer(get_text(lang, "orders.invalid_order_id"), show_alert=True)
        return
    async with async_session_factory() as session:
        res = await session.execute(
            select(Order).where(Order.id == order_id, Order.user_id == callback.from_user.id)
        )
        order = res.scalars().first()
        if not order:
            await callback.answer(get_text(lang, "orders.not_found"), show_alert=True)
            return
        if order.status not in ("pending", "awaiting_payment"):
            await callback.answer(get_text(lang, "orders.not_payable"), show_alert=True)
            return
        if order.status == "pending":
            base = int(round(order.price_amount))
            await reserve_unique_amount(order.id, base)
            order.status = "awaiting_payment"
            await session.commit()
        order.status = "paid"
        await session.commit()
    await enqueue_order(cleaner.redis, order_id)
    await callback.answer(get_text(lang, "orders.simulated_payment_ok"), show_alert=True)

@router.message(OrdersState.view_detail, F.text.in_(get_all_variants("buy.cancel_order")))
async def cancel_order_text(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    data = await state.get_data()
    order_id = data.get('viewing_order_id')
    await state.update_data(cancel_confirm_order_id=order_id)
    warn_text = get_text(lang, "orders.cancel_warning")
    await send_section(
        message,
        cleaner,
        warn_text,
        reply_markup=cancel_confirm_kb(lang),
        parse_mode="HTML",
        section="orders",
        force_purge=False,
        keep_source_message=False
    )

@router.message(OrdersState.view_detail, F.text.in_(get_all_variants("buy.pay_now")))
async def pay_order_text(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    data = await state.get_data()
    order_id = data.get('viewing_order_id')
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

@router.message(OrdersState.view_detail, F.text.in_(get_all_variants("common.yes")))
async def cancel_yes(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    data = await state.get_data()
    order_id = data.get('cancel_confirm_order_id') or data.get('viewing_order_id')
    if not order_id:
        await state.update_data(payment_instructions_shown=True)
        await send_section(
            message,
            cleaner,
            get_text(lang, "orders.cannot_cancel"),
            reply_markup=payment_kb(lang),
            parse_mode="HTML",
            section="orders_error",
            force_purge=True,
            keep_source_message=False
        )
        return
    async with async_session_factory() as session:
        result = await session.execute(
            select(Order).where(Order.id == order_id, Order.user_id == message.from_user.id)
        )
        order = result.scalars().first()
        if order and order.status in ("pending", "awaiting_payment"):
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
                get_text(lang, "orders.order_cancelled"),
                reply_markup=cancel_home_kb(lang),
                parse_mode="HTML",
                section="orders_cancelled",
                force_purge=True,
                keep_source_message=False
            )
            try:
                key = f"spam:cancels:{message.from_user.id}"
                val = await cleaner.redis.incr(key)
                await cleaner.redis.expire(key, 600)
                if val and int(val) >= 3:
                    await send_transient(message, cleaner, get_text(lang, "orders.too_many_cancels"))
            except Exception:
                pass
        else:
            await state.update_data(payment_instructions_shown=True)
            await send_section(
                message,
                cleaner,
                get_text(lang, "orders.cannot_cancel"),
                reply_markup=payment_kb(lang),
                parse_mode="HTML",
                section="orders_error",
                force_purge=True,
                keep_source_message=False
            )


@router.message(OrdersState.view_detail, F.text.in_(get_all_variants("common.no")))
async def cancel_no(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    data = await state.get_data()
    order_id = data.get('cancel_confirm_order_id') or data.get('viewing_order_id')
    await state.update_data(cancel_confirm_order_id=None)
    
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
            "orders.detail_title",
            id=order.id,
            status=get_text(lang, f"orders.{order.status}"),
            recipient=order.recipient_username,
            amount=order.stars_amount,
            price=format_number(order.price_amount),
            date=order.created_at.strftime('%Y-%m-%d %H:%M'),
            expires=expires_at.strftime('%Y-%m-%d %H:%M')
        )
        if order.status in ("pending", "awaiting_payment"):
            text += get_text(lang, "orders.detail_footer")

        await send_section(
            message,
            cleaner,
            text,
            reply_markup=order_detail_kb(order.status, lang),
            parse_mode="HTML",
            section="orders",
            force_purge=True,
            keep_source_message=False
        )

@router.message(OrdersState.view_detail, F.text.in_(get_all_variants("common.back")))
async def back_to_list(message: Message, state: FSMContext, cleaner: MessageCleaner, lang: str = "en"):
    data = await state.get_data()
    
    # If we were in payment instructions mode, go back to order details
    if data.get("payment_instructions_shown"):
        await state.update_data(payment_instructions_shown=False)
        order_id = data.get('viewing_order_id')
        async with async_session_factory() as session:
            result = await session.execute(
                select(Order).where(Order.id == order_id, Order.user_id == message.from_user.id)
            )
            order = result.scalars().first()
            if not order:
                await send_transient(message, cleaner, get_text(lang, "orders.not_found"))
                return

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
                "orders.detail_title",
                id=order.id,
                status=get_text(lang, f"orders.{order.status}"),
                recipient=order.recipient_username,
                amount=order.stars_amount,
                price=format_number(order.price_amount),
                date=order.created_at.strftime('%Y-%m-%d %H:%M'),
                expires=expires_at.strftime('%Y-%m-%d %H:%M')
            )
            if order.status in ("pending", "awaiting_payment"):
                text += get_text(lang, "orders.detail_footer")

            await send_section(
                message,
                cleaner,
                text,
                reply_markup=order_detail_kb(order.status, lang),
                parse_mode="HTML",
                section="orders",
                force_purge=True,
                keep_source_message=False
            )
        return

    # Normal back to list
    filter_type = data.get('current_filter', 'all')
    page = 1 # Reset to page 1 on back, or could store 'current_page' in state if desired. For now 1.
    
    async with async_session_factory() as session:
        orders, total_pages = await get_orders_page(session, message.from_user.id, filter_type, page)
        
        filter_name = get_text(lang, f"orders.{filter_type}")
        
        # Message 1: Filter Label with Reply Keyboard (Back)
        sent = await send_section(
            message,
            cleaner,
            get_text(lang, "orders.header", filter=filter_name),
            reply_markup=orders_list_nav_kb(lang),
            parse_mode="HTML",
            section="orders",
            force_purge=True,
            keep_source_message=False,
            defer_purge=True
        )
        
        # Message 2: Lists with Inline Keyboard
        if orders:
            msg = await message.answer(
                get_text(lang, "orders.select_item"),
                reply_markup=orders_list_kb(orders, page, total_pages)
            )
            await cleaner.add(message.chat.id, msg.message_id)
            await purge_after_batch(message, cleaner, sent.message_id, keep_source_message=False, extra_exclude_ids=[msg.message_id])
        
    await state.set_state(OrdersState.view_list)
