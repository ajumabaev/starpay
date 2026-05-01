import logging
from datetime import timedelta

from apps.bot.utils import notify_staff_error_sync, notify_staff_warning_sync
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .models import Order, OrderStatus

logger = logging.getLogger(__name__)


def check_stuck_orders():
    """
    Check for orders stuck in FAILED, PAID, or PROCESSING status for more than 5 minutes.
    If a PENDING order has expired before the admin sees it, mark it as EXPIRED instead
    of notifying admins incorrectly.
    Notify admins via Telegram bot if any stuck orders are found.
    """
    try:
        stuck_threshold = timezone.now() - timedelta(minutes=5)
        stuck_statuses = [
            OrderStatus.PENDING,
            OrderStatus.FAILED,
            OrderStatus.PAID,
            OrderStatus.PROCESSING
        ]
        
        # Find stuck orders
        stuck_orders = list(Order.objects.filter(
            status__in=stuck_statuses,
            updated_at__lt=stuck_threshold
        ).select_related('user', 'lines').order_by('updated_at')[:10])
        
        if not stuck_orders:
            logger.info("No stuck orders found")
            return {"status": "ok", "stuck_orders_count": 0}
        
        # Normalize aged PENDING orders by marking expired ones before notification.
        from apps.wallet.constants import TransactionStatus

        normalized_orders = []
        for order in stuck_orders:
            if order.status == OrderStatus.PENDING:
                order = Order.check_and_update_expiration(order)
                if order.status == OrderStatus.EXPIRED:
                    logger.info("Order #%s expired during stuck order check", order.id)
                    for tx in order.transactions.filter(status__in=[
                        TransactionStatus.PENDING,
                        TransactionStatus.PROCESSING,
                        TransactionStatus.PAID,
                    ]):
                        tx.status = TransactionStatus.EXPIRED
                        if tx.payment_id is not None:
                            tx.archived_payment_id = tx.payment_id
                            tx.payment_id = None
                        tx.save(update_fields=['status', 'payment_id', 'archived_payment_id'])
                    continue
            normalized_orders.append(order)

        if not normalized_orders:
            logger.info("No stuck orders remain after expiration normalization")
            return {"status": "ok", "stuck_orders_count": 0}

        # Notify admins
        summary_lines = []
        for order in normalized_orders:
            line = f"• Order #{order.id}: {order.status}"
            if order.status == OrderStatus.PENDING:
                line += " (Aged PENDING)"
            summary_lines.append(line)
        
        stuck_orders_list = "\n".join(summary_lines[:7])
        
        notify_staff_warning_sync(
            str(_('Order Monitor Alert')),
            {
                str(_('Total Stuck/Aged')): str(len(stuck_orders)),
                str(_('Recent Items')): stuck_orders_list
            }
        )
        
        logger.info("Found stuck orders and notified admins")
        return {"status": "ok", "stuck_orders_count": len(stuck_orders)}
        
    except Exception as e:
        logger.exception("Error in check_stuck_orders")
        return {"status": "error", "error": str(e)}


def process_order_fulfillment(order_id):
    """Background task to process order fulfillment.

    Transitions a PAID order to PROCESSING which schedules the
    star purchase via Order.transition_to() → schedule_buy_stars().
    """
    try:
        order = Order.objects.select_related('lines', 'user').get(id=order_id)

        if order.status != OrderStatus.PAID:
            logger.warning("Order not paid; skipping fulfillment")
            return

        # Mark as processing — this schedules buy_stars via transition_to()
        order.transition_to(OrderStatus.PROCESSING)
        logger.info("Order transitioned to processing")

    except Order.DoesNotExist:
        logger.error("Order not found during fulfillment")
    except Exception as e:
        logger.exception("Error processing order fulfillment")
        try:
            notify_staff_error_sync(
                str(_('Unexpected Error Processing Order')),
                {str(_('Order ID')): str(order_id), str(_('Error')): str(e)[:200]},
                error_code="ORDER_PROCESSING_ERROR"
            )
        except Exception:
            logger.exception("Failed to send order error notification")
