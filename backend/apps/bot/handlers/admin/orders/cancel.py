import asyncio

from aiogram import Router, types
from aiogram.filters import Command
from apps.bot.utils.user import is_admin
from django.utils.translation import gettext as _
from django.utils.translation import override

router = Router()

@router.message(Command("cancel"))
async def cmd_cancel(message: types.Message, lang: str = 'en'):
    if not await is_admin(message.from_user.id):
        return

    args = message.text.split()
    if len(args) < 2:
        with override(lang):
            await message.answer(
                _("⚠️ Please provide an order ID: `/cancel 123`"),
                parse_mode="MarkdownV2"
            )
        return

    try:
        order_id = int(args[1])
    except ValueError:
        with override(lang):
            await message.answer(_("⚠️ Order ID must be a number."))
        return

    from apps.orders.constants import OrderStatus
    from apps.orders.models import Order
    from apps.wallet.constants import TransactionStatus

    try:
        order = await asyncio.to_thread(Order.objects.get, id=order_id)
    except Order.DoesNotExist:
        with override(lang):
            await message.answer(_("❌ Order #%(id)s not found.") % {"id": order_id})
        return

    if order.status not in [OrderStatus.PENDING, OrderStatus.PROCESSING]:
        with override(lang):
            await message.answer(
                _("⚠️ Order #%(id)s is currently in %(status)s state and cannot be cancelled by admin.") % {
                    "id": order_id,
                    "status": _(order.status)
                }
            )
        return

    def cancel_order_sync(order):
        order.status = OrderStatus.CANCELLED
        order.save(update_fields=["status", "updated_at"])

        for tx in order.transactions.filter(status__in=[
            TransactionStatus.PENDING,
            TransactionStatus.PROCESSING,
            TransactionStatus.PAID,
        ]):
            tx.status = TransactionStatus.CANCELLED
            if tx.payment_id is not None:
                tx.archived_payment_id = tx.payment_id
                tx.payment_id = None
            tx.save(update_fields=['status', 'payment_id', 'archived_payment_id'])

    try:
        await asyncio.to_thread(cancel_order_sync, order)
        with override(lang):
            await message.answer(
                _("✅ Order #%(id)s has been cancelled successfully.") % {"id": order_id}
            )
    except Exception:
        with override(lang):
            await message.answer(
                _("❌ Failed to cancel order #%(id)s. Please check the order status and try again.") % {"id": order_id}
            )
