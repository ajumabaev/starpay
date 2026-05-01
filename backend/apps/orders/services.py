"""
Domain services for order lifecycle side-effects.

Each function handles ONE concern triggered by an order status change.
Called by Order.transition_to() after the status is persisted.
"""
import logging
from .constants import OrderStatus

logger = logging.getLogger(__name__)


def reset_user_penalty(order, new_status):
    """Reduce cancel penalty when user pays or completes an order."""
    if new_status not in (OrderStatus.PAID, OrderStatus.COMPLETED):
        return
    user = order.user
    changed = False
    if user.cancel_restricted_until:
        user.cancel_restricted_until = None
        changed = True
    if user.penalty_level > 0:
        user.penalty_level -= 1
        changed = True
    if changed:
        user.save(update_fields=['cancel_restricted_until', 'penalty_level'])


def schedule_purchase(order, new_status):
    """Schedule the Fragment star purchase when order is paid or processing."""
    if new_status not in (OrderStatus.PAID, OrderStatus.PROCESSING):
        return
    line = getattr(order, 'lines', None)
    if line and line.recipient_username:
        from core.scheduler import schedule_buy_stars
        schedule_buy_stars(order.id)


def sync_transactions(order):
    """Align transaction statuses + release payment_id on terminal order states."""
    if order.status not in (
        OrderStatus.COMPLETED,
        OrderStatus.EXPIRED,
        OrderStatus.CANCELLED,
        OrderStatus.FAILED,
    ):
        return

    from apps.wallet.constants import TransactionStatus

    status_map = {
        OrderStatus.EXPIRED: TransactionStatus.EXPIRED,
        OrderStatus.FAILED: TransactionStatus.FAILED,
        OrderStatus.CANCELLED: TransactionStatus.CANCELLED,
        OrderStatus.COMPLETED: TransactionStatus.COMPLETED,
    }

    for tx in order.transactions.all():
        target = status_map.get(order.status)
        if order.status == OrderStatus.EXPIRED and tx.status != TransactionStatus.PENDING:
            target = None  # only expire pending transactions
        if order.status == OrderStatus.COMPLETED and tx.status not in (
            TransactionStatus.PENDING, TransactionStatus.PROCESSING,
        ):
            target = None

        if target:
            tx.status = target

        # Archive and release payment_id
        if tx.payment_id:
            tx.archived_payment_id = tx.payment_id
            tx.payment_id = None

        tx.save(update_fields=['status', 'payment_id', 'archived_payment_id'])
