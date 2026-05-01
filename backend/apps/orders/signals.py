import logging

from apps.notify.utils import send_notify
from django.db.models.signals import post_save
from django.dispatch import receiver

from .constants import OrderStatus
from .models import Order

logger = logging.getLogger(__name__)


@receiver(post_save, sender=Order)
def handle_transaction_retry_post_save(sender, instance, created, update_fields=None, **kwargs):
    """
    Post-save signal to handle automatic transaction creation for retry/process.
    Creates new transaction and transitions order status if flags are set.
    """
    if created:
        return

    if update_fields is not None and not ({'should_retry', 'should_process'} & set(update_fields)):
        return

    try:
        if instance.should_retry or instance.should_process:
            instance.handle_transaction_retry()
    except Exception:
        logger.exception("Error handling order transaction retry")


@receiver(post_save, sender=Order)
def notify_order_status(sender, instance, created, update_fields=None, **kwargs):
    if not created and update_fields is not None and 'status' not in update_fields:
        return

    from datetime import datetime

    from apps.orders.api import _build_order_out
    try:
        order_data = _build_order_out(instance)
        # msgpack (channels_redis) cannot serialize datetime objects;
        # convert them to ISO-format strings for the WebSocket payload.
        if order_data:
            for key, value in order_data.items():
                if isinstance(value, datetime):
                    order_data[key] = value.isoformat()
    except Exception:
        order_data = None

    # Resolve translated message in the recipient user's DB language
    from django.utils.translation import override as lang_override
    user_lang = getattr(instance.user, 'language', None) or 'en'

    with lang_override(user_lang):
        message = OrderStatus.get_message(instance.status, instance.id)

        # If this is a reward payout order, update linked reward events only when the order completes or fails.
        if instance.is_reward_payout:
            from .models import RewardEvent
            if instance.status == OrderStatus.COMPLETED:
                claimed_events = RewardEvent.objects.filter(
                    payout_order=instance,
                    status='pending'
                )
                if claimed_events.exists():
                    claimed_events.update(status='claimed')
                    send_notify(instance.user.id, {
                        'dispatch': 'rewards_updated',
                        'silent': True,
                    })
            elif instance.status in (OrderStatus.FAILED, OrderStatus.CANCELLED, OrderStatus.EXPIRED):
                reset_events = RewardEvent.objects.filter(
                    payout_order=instance,
                    status='pending'
                )
                if reset_events.exists():
                    reset_events.update(status='claimable', payout_order=None)
                    send_notify(instance.user.id, {
                        'dispatch': 'rewards_updated',
                        'silent': True,
                    })

        if message:

            # Determine toast_type based on status
            if instance.status in (OrderStatus.PENDING, OrderStatus.PAID, OrderStatus.COMPLETED, OrderStatus.CANCELLED):
                toast_type = "success"
            elif instance.status in (OrderStatus.EXPIRED, OrderStatus.FAILED):
                toast_type = "error"
            else:
                toast_type = "info"

            send_notify(instance.user.id, {
                "type": "order_status",
                "order_id": instance.id,
                "status": instance.status,
                "message": str(message),
                "toast_type": toast_type,
                **({"order": order_data} if order_data else {})
            })