import asyncio
from aiogram import Router, types
from aiogram.filters import Command
from django.utils.translation import gettext as _
from django.utils.translation import override
from apps.bot.utils.user import is_admin

router = Router()

@router.message(Command("retry"))
async def cmd_retry(message: types.Message, lang: str = 'en'):
    if not await is_admin(message.from_user.id):
        return
        
    args = message.text.split()
    if len(args) < 2:
        with override(lang):
            await message.answer(_("⚠️ Please provide an order ID: `/retry 123`"), parse_mode="MarkdownV2")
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
        if order.status in [OrderStatus.FAILED, OrderStatus.PROCESSING]:
            order.should_retry = True
            await asyncio.to_thread(order.save, update_fields=["should_retry", "updated_at"])
            with override(lang):
                await message.answer(
                    _("✅ Order #%(id)s has been marked for retry. A new transaction will be created and order will transition to PENDING.") % {"id": order_id}
                )
        else:
            with override(lang):
                status_display = _(order.status)
                await message.answer(
                    _("⚠️ Order #%(id)s is currently in %(status)s state, not FAILED or PROCESSING. Retries are strictly for FAILED or PROCESSING orders.") % {
                        "id": order_id,
                        "status": status_display
                    }
                )
    except Exception as e:
        with override(lang):
            await message.answer(_("❌ Order #%(id)s not found or error occurred.") % {"id": order_id})