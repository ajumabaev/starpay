import uuid
from django.db import models
from django.utils import timezone
from .constants import TransactionMethod, TransactionStatus
from django.utils.translation import gettext_lazy as _
from core.models import EncryptedCharField, EncryptedJSONField
from apps.orders.constants import OrderStatus

class Card(models.Model):
    from .validators import card_number_validator, card_number_min_length, name_validator, surname_validator

    number = EncryptedCharField(max_length=255, unique=True, verbose_name=_("Card number"), validators=[card_number_validator, card_number_min_length])
    holder_first_name = models.CharField(max_length=50, verbose_name=_("Name"), validators=[name_validator])
    holder_last_name = models.CharField(max_length=50, verbose_name=_("Surname"), validators=[surname_validator])

    is_active = models.BooleanField(default=True, verbose_name=_("Active"))

    def name(self):
        return f"{self.holder_first_name} {self.holder_last_name}"

    @classmethod
    def get_active_round_robin(cls):
        """
        Select one active card using an atomic Redis round-robin counter.
        Avoids ORDER BY RANDOM() which forces a full-table sort in PostgreSQL.
        Card IDs are cached for 60 seconds to avoid repeated queries.
        """
        from django.core.cache import cache
        cache_key = 'wallet:active_card_ids'
        card_ids = cache.get(cache_key)
        if card_ids is None:
            card_ids = list(
                cls.objects.filter(is_active=True).order_by('id').values_list('id', flat=True)
            )
            cache.set(cache_key, card_ids, timeout=60)
        if not card_ids:
            return None
        key = 'wallet:card_rr_counter'
        try:
            # cache.incr is atomic in Redis; returns the new value (1-based)
            idx = cache.incr(key) - 1
        except ValueError:
            # LocMemCache (dev) raises ValueError when the key is absent
            cache.set(key, 1, timeout=None)
            idx = 0
        return cls.objects.get(id=card_ids[idx % len(card_ids)])

    class Meta:
        db_table = 'cards'
        verbose_name = _("Card")
        verbose_name_plural = _("Cards")

    def __str__(self):
        return f"ID №{self.id}"

class Wallet(models.Model):
    address = EncryptedCharField(max_length=255, unique=True, verbose_name=_("Address"))
    mnemonic = EncryptedCharField(max_length=1000, unique=True, verbose_name=_("Mnemonic"))
    is_active = models.BooleanField(default=False, verbose_name=_("Active"))
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'wallets'
        verbose_name = _("Wallet")
        verbose_name_plural = _("Wallets")

    def __str__(self):
        return f"ID №{self.id}"

    def save(self, *args, **kwargs):
        if self.is_active:
            Wallet.objects.filter(is_active=True).exclude(pk=self.pk).update(is_active=False)
        super().save(*args, **kwargs)

class Transaction(models.Model):
    user = models.ForeignKey('users.User', on_delete=models.CASCADE, verbose_name=_("User"), related_name='transactions')
    order = models.ForeignKey('orders.Order', on_delete=models.SET_NULL, null=True, blank=True, verbose_name=_("Order"), related_name='transactions')
    card = models.ForeignKey(Card, on_delete=models.SET_NULL, null=True, blank=True, verbose_name=_("Card"))
    
    external_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False, verbose_name=_("Extername ID"))
    
    payment_id = models.PositiveIntegerField(null=True, blank=True, verbose_name=_('Payment ID'))
    archived_payment_id = models.PositiveIntegerField(null=True, blank=True, verbose_name=_('Archived Payment ID'), help_text=_("Archive of payment ID used in this transaction, stays after payment_id is released"))
    
    amount = models.DecimalField(max_digits=12, decimal_places=2, default=0, verbose_name=_("Amount"))
    
    method = models.CharField(max_length=20, choices=TransactionMethod.CHOICES, default=TransactionMethod.CARD, verbose_name=_("Method"))
    status = models.CharField(max_length=20, choices=TransactionStatus.CHOICES, default=TransactionStatus.PENDING, verbose_name=_("Status"))
    
    created_at = models.DateTimeField(auto_now_add=True, verbose_name=_("Created at"))
    confirmed_at = models.DateTimeField(null=True, blank=True, verbose_name=_("Confirmed at"))

    @property
    def amount_to_pay(self):
        # Assumes OneToOne order-line relation
        line = getattr(self.order, 'lines', None)
        subtotal = line.subtotal if line else 0
        # Use payment_id if available, otherwise use archived_payment_id (after release)
        payment_id = self.payment_id or self.archived_payment_id or 0
        return subtotal + payment_id
    amount_to_pay.fget.short_description = _("Amount to Pay")
    
    def can_pay(self):
        # Cannot pay if transaction is in any terminal state
        if self.status in [TransactionStatus.PAID, TransactionStatus.COMPLETED, TransactionStatus.EXPIRED, 
                          TransactionStatus.CANCELLED, TransactionStatus.FAILED]:
            return False
        
        if self.status != TransactionStatus.PENDING:
            return False
        
        if not self.order or self.order.status != OrderStatus.PENDING:
            return False
        
        if self.order.is_expired():
            return False
        
        return True
    
    def mark_as_expired(self):
        self.status = TransactionStatus.EXPIRED
        # Archive and release payment_id when marking transaction as expired
        if self.payment_id is not None:
            self.archived_payment_id = self.payment_id
            self.payment_id = None
        self.save(update_fields=['status', 'payment_id', 'archived_payment_id'])
    
    def save(self, *args, **kwargs):
        # Ensure order is marked as expired if needed (lazy evaluation)
        if self.order:
            from apps.orders.models import Order
            self.order = Order.check_and_update_expiration(self.order)
        
        if not self.can_pay():
            if self.status != TransactionStatus.EXPIRED:
                # Inline expiration rather than calling mark_as_expired(), which
                # calls self.save() again — that causes a double DB write and
                # re-entrant save logic.
                self.status = TransactionStatus.EXPIRED
                if self.payment_id is not None:
                    self.archived_payment_id = self.payment_id
                    self.payment_id = None
            return super().save(*args, **kwargs)
        
        # Assign payment_id if not set
        if self.payment_id is None:
            self.payment_id = self._assign_payment_id()
        super().save(*args, **kwargs)
        # Release payment_id if order or transaction is terminal
        if self.status in [TransactionStatus.PAID, TransactionStatus.COMPLETED, TransactionStatus.CANCELLED, TransactionStatus.EXPIRED, TransactionStatus.FAILED] or \
           (self.order and self.order.status in [OrderStatus.COMPLETED, OrderStatus.EXPIRED, OrderStatus.CANCELLED]):
            if self.payment_id is not None:
                # Archive payment_id before releasing
                self.archived_payment_id = self.payment_id
                self.payment_id = None
                super().save(update_fields=['payment_id', 'archived_payment_id'])

    def _assign_payment_id(self):
        # Assumes OneToOne order-line relation
        line = getattr(self.order, 'lines', None)
        quantity = line.quantity if line else None
        if quantity is None:
            raise ValueError("Cannot assign payment_id: missing quantity")
        # Lock competing rows so two concurrent requests for the same quantity
        # cannot see the same available slot and both claim it.  The enclosing
        # atomic() block (guaranteed by create_order) makes the lock effective.
        from django.db import transaction as db_transaction
        with db_transaction.atomic():
            used_ids = set(
                Transaction.objects.select_for_update(of=('self',))
                .filter(
                    order__lines__quantity=quantity,
                    status__in=[TransactionStatus.PENDING, TransactionStatus.PROCESSING, TransactionStatus.PAID],
                    order__status__in=[OrderStatus.PENDING, OrderStatus.PAID, OrderStatus.PROCESSING, OrderStatus.FAILED]
                ).exclude(pk=self.pk).values_list('payment_id', flat=True)
            )
            for pid in range(1, 100):
                if pid not in used_ids:
                    return pid
        raise ValueError("No available payment_id for this quantity")

    def mark_as_completed(self):
        self.status = TransactionStatus.PAID
        self.confirmed_at = timezone.now()
        self.save()

    def confirm_order_payment(self):
        """
        Finalize payment for this transaction and its associated order.
        Returns True if successful.
        """
        from apps.orders.constants import OrderStatus
        from django.db import transaction as db_transaction
        with db_transaction.atomic():
            # Refresh and lock
            tx = Transaction.objects.select_for_update().get(id=self.id)
            if tx.status != TransactionStatus.PENDING:
                return False
            
            tx.mark_as_completed()
            if tx.order and tx.order.status == OrderStatus.PENDING:
                tx.order.transition_to(OrderStatus.PAID)
                return True
        return False

    class Meta:
        db_table = 'transactions'
        verbose_name = _("Transaction")
        verbose_name_plural = _("Transactions")

    def __str__(self):
        return str(_("ID №%(id)d")) % {'id': self.id}