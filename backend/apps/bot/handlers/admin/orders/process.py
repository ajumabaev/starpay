import asyncio
from aiogram import Router, types
from aiogram.filters import Command
from django.utils.translation import gettext as _
from django.utils.translation import override
from asgiref.sync import sync_to_async
import time
from constance import config
from apps.bot.utils.user import is_admin

router = Router()

_process_rate_limiter = {}

@router.message(Command("process"))
async def cmd_process(message: types.Message, lang: str = 'en'):
    """
    Manually process an order and mark it as PAID.
    Usage: /process 123
    
    Rate limited: Only 1 order can be processed every 2 minutes per admin.
    """
    if not await is_admin(message.from_user.id):
        return
    
    admin_id = message.from_user.id
    current_time = time.time()
    
    # Check rate limit
    if admin_id in _process_rate_limiter:
        last_process_time = _process_rate_limiter[admin_id]
        time_since_last = current_time - last_process_time

        rate_limit = await sync_to_async(lambda: config.MANUAL_PROCESS_RATE_LIMIT)()
        if time_since_last < rate_limit:
            remaining_seconds = int(rate_limit - time_since_last)
            with override(lang):
                await message.answer(
                    _("⏱️ <b>Rate Limited</b>\n\n")
                    + _("You can process another order in %(seconds)d seconds.") % {"seconds": remaining_seconds},
                    parse_mode="HTML"
                )
            return
    
    args = message.text.split()
    if len(args) < 2:
        with override(lang):
            await message.answer(
                _("⚠️ <b>Usage:</b> <code>/process &lt;order_id&gt;</code>\n\n")
                + _("Example: <code>/process 123</code>"),
                parse_mode="HTML"
            )
        return
    
    try:
        order_id = int(args[1])
    except ValueError:
        with override(lang):
            await message.answer(_("⚠️ Order ID must be a number."))
        return
    
    from apps.orders.models import Order
    from apps.orders.constants import OrderStatus
    
    try:
        order = await asyncio.to_thread(Order.objects.get, id=order_id)
        
        if order.status in [OrderStatus.PAID, OrderStatus.PROCESSING, OrderStatus.COMPLETED, OrderStatus.CANCELLED]:
            with override(lang):
                status_display = _(order.status)
                await message.answer(
                    (_("ℹ️ <b>Order #%(id)s</b>\n\n")
                    + _("Current status: <b>%(status)s</b>\n")
                    + _("This order is already in progress, paid, or completed.")) % {
                        "id": order_id,
                        "status": status_display
                    },
                    parse_mode="HTML"
                )
            return
        
        old_status = order.status
        order.should_process = True
        await asyncio.to_thread(order.save, update_fields=["should_process", "updated_at"])
        
        _process_rate_limiter[admin_id] = current_time
        
        with override(lang):
            await message.answer(
                (_("✅ <b>Order Marked for Processing</b>\n\n")
                + _("Order #%(id)s has been marked for processing. A new transaction will be created if needed and order will transition to PROCESSING.\n\n")
                + _("Previous status: %(old_status)s\n\n")
                + _("Next manual process available in 2 minutes.")) % {
                    "id": order_id,
                    "old_status": _(old_status)
                },
                parse_mode="HTML"
            )
        
        import logging
        logger = logging.getLogger(__name__)
        logger.info("Order is manually processed")
        
    except Exception as e:
        with override(lang):
            await message.answer(
                (_("❌ <b>Error Processing Order</b>\n\n")
                + _("Order #%(id)s not found or an error occurred.")) % {"id": order_id},
                parse_mode="HTML"
            )
