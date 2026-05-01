from django.utils.translation import gettext_lazy as _

class TransactionMethod:
    CARD = 'card'

    CHOICES = [
        (CARD, _('Card')),
    ]

class TransactionStatus:
    PENDING = 'pending'
    PROCESSING = 'processing'
    PAID = 'paid'
    COMPLETED = 'completed'
    CANCELLED = 'cancelled'
    FAILED = 'failed'
    EXPIRED = 'expired'

    CHOICES = [
        (PENDING, _('Pending')),
        (PROCESSING, _('Processing')),
        (PAID, _('Paid')),
        (COMPLETED, _('Completed')),
        (CANCELLED, _('Cancelled')),
        (FAILED, _('Failed')),
        (EXPIRED, _('Expired')),
    ]