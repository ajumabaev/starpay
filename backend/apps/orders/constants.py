from django.utils.translation import gettext_lazy as _

# Referral reward configuration — all values are Constance-managed (admin-editable)
REFERRAL_CONFIG = {
    # How many qualifying purchases generate rewards (per role)
    'REFERRAL_REFERRER_MAX_ORDERS': (6, _('Max qualifying orders for referrer'), int),
    'REFERRAL_INVITED_MAX_ORDERS':  (4,  _('Max qualifying orders for referred user'), int),
    # Max percentage awarded at the cap (per role)
    'REFERRAL_REFERRER_MAX_PCT':    (10.0, _('Max % reward per order — referrer'), float),
    'REFERRAL_INVITED_MAX_PCT':     (5.0, _('Max % reward per order — referred user'), float),
    # Max stars from a single reward event (per role)
    'REFERRAL_INCOME_MAX_STARS':    (300, _('Max stars per referrer reward event'), int),
    'REFERRAL_INVITED_MAX_STARS':   (150, _('Max stars per invited reward event'), int),
    'REFERRAL_SELF_MAX_STARS':      (200, _('Max stars per self-purchase reward event'), int),
}

ORDERS_CONFIG = {
    'ORDER_EXPIRATION_HOURS': (1, _('Order expiration hours'), int),
    **REFERRAL_CONFIG,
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
    
ORDER_STATE_TRANSITIONS = {
    OrderStatus.PENDING: [OrderStatus.PAID, OrderStatus.EXPIRED, OrderStatus.CANCELLED, OrderStatus.PROCESSING],  # Allow process
    OrderStatus.PAID: [OrderStatus.PROCESSING, OrderStatus.CANCELLED],
    OrderStatus.PROCESSING: [OrderStatus.COMPLETED, OrderStatus.FAILED],
    OrderStatus.FAILED: [OrderStatus.PENDING, OrderStatus.PROCESSING, OrderStatus.CANCELLED],  # Allow retry (PENDING), process (PROCESSING), or cancel
    OrderStatus.EXPIRED: [OrderStatus.PROCESSING, OrderStatus.CANCELLED],  # Allow process and cancel
    OrderStatus.COMPLETED: [],  # Terminal state
    OrderStatus.CANCELLED: [],  # Terminal state
}