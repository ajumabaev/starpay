from django.utils.translation import gettext_lazy as _

ORDERS_CONFIG = {
    'ORDER_EXPIRATION_HOURS': (1, _('Order expiration hours'), int),
}

class OrderStatus:
    PENDING = 'pending'
    PAID = 'paid'
    COMPLETED = 'completed'
    EXPIRED = 'expired'
    CANCELLED = 'cancelled'
    FAILED = 'failed'
    PROCESSING = 'processing'

    CHOICES = (
        (PENDING, _('Pending')),
        (PAID, _('Paid')),
        (PROCESSING, _('Processing')),
        (COMPLETED, _('Completed')),
        (EXPIRED, _('Expired')),
        (CANCELLED, _('Cancelled')),
        (FAILED, _('Failed')),
    )

    @classmethod
    def get_message(cls, status, order_id):
        messages = {
            cls.PENDING: _("Order №%(id)s created successfully.") % {"id": order_id},
            cls.PAID: _("Payment received for order №%(id)s") % {"id": order_id},
            cls.PROCESSING: _("Processing order №%(id)s.") % {"id": order_id},
            cls.COMPLETED: _("Order №%(id)s completed! Stars sent.") % {"id": order_id},
            cls.EXPIRED: _("Payment time for order №%(id)s has expired.") % {"id": order_id},
            cls.CANCELLED: _("Order №%(id)s cancelled.") % {"id": order_id},
            cls.FAILED: _("Error in order №%(id)s. Please contact support.") % {"id": order_id},
        }
        return messages.get(status, _("Status of order №%(id)s changed.") % {"id": order_id})