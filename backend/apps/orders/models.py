from django.db import models, transaction
from django.conf import settings
from .constants import OrderStatus
from django.utils.translation import gettext_lazy as _
from django.db.models import Sum, F, DecimalField, ExpressionWrapper
from django.db.models.functions import Coalesce
from apps.products.models import Product
from constance import config
from django.utils import timezone
import logging

logger = logging.getLogger(__name__)

class Order(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='orders', verbose_name=_("User"))
    status = models.CharField(max_length=20, choices=OrderStatus.CHOICES, default=OrderStatus.PENDING, db_index=True, verbose_name=_("Status"))
    created_at = models.DateTimeField(auto_now_add=True, verbose_name=_("Created at"))
    updated_at = models.DateTimeField(auto_now=True, db_index=True, verbose_name=_("Updated at"))

    expires_at = models.DateTimeField(null=True, blank=True, verbose_name=_("Expires at"))
    
    # Flags for triggering automatic transaction creation (set by bot commands)
    should_retry = models.BooleanField(default=False, verbose_name=_("Should Retry (pending)"))
    should_process = models.BooleanField(default=False, verbose_name=_("Should Process (no payment)"))

    # State Machine Definition
    STATE_TRANSITIONS = {
        OrderStatus.PENDING: [OrderStatus.PAID, OrderStatus.EXPIRED, OrderStatus.CANCELLED, OrderStatus.PROCESSING],  # Allow process
        OrderStatus.PAID: [OrderStatus.PROCESSING, OrderStatus.CANCELLED],
        OrderStatus.PROCESSING: [OrderStatus.COMPLETED, OrderStatus.FAILED],
        OrderStatus.FAILED: [OrderStatus.PENDING, OrderStatus.PROCESSING, OrderStatus.CANCELLED],  # Allow retry (PENDING), process (PROCESSING), or cancel
        OrderStatus.EXPIRED: [OrderStatus.PROCESSING, OrderStatus.CANCELLED],  # Allow process and cancel
        OrderStatus.COMPLETED: [],  # Terminal state
        OrderStatus.CANCELLED: [],  # Terminal state
    }
    
    def is_expired(self):
        return self.expires_at and timezone.now() >= self.expires_at

    def can_transition_to(self, new_status):
        """Check if transition from current status to new_status is allowed."""
        return new_status in self.STATE_TRANSITIONS.get(self.status, [])

    def transition_to(self, new_status, save=True):
        """Transition to new status if allowed. Raises ValueError if invalid."""
        if not self.can_transition_to(new_status):
            raise ValueError(f"Invalid transition from {self.status} to {new_status}")
        
        self.status = new_status
        
        # Update expiration time when transitioning to PENDING (retry)
        if new_status == OrderStatus.PENDING:
            self.expires_at = timezone.now() + timezone.timedelta(hours=config.ORDER_EXPIRATION_HOURS)
        
        if save:
            self.save(update_fields=['status', 'updated_at', 'expires_at'] if new_status == OrderStatus.PENDING else ['status', 'updated_at'])

        # Delegate side-effects to domain services
        from .services import reset_user_penalty, schedule_purchase, sync_transactions
        reset_user_penalty(self, new_status)
        schedule_purchase(self, new_status)
        sync_transactions(self)
            
        return True
    
    def mark_expired(self):
        """Mark order as expired if time has passed and status is still PENDING."""
        if self.is_expired() and self.status == OrderStatus.PENDING:
            self.transition_to(OrderStatus.EXPIRED)
            return True
        return False

    def get_last_transaction(self):
        """Get the most recent transaction for this order."""
        return self.transactions.order_by('-created_at').first()

    def handle_transaction_retry(self):
        """
        Handle retry/process logic (triggered by signals when bot admin sets flags).
        
        Behavior:
        - If should_retry is True: creates new transaction and changes order status to PENDING (waiting for payment)
        - If should_process is True: creates new transaction and changes order status to PROCESSING (no payment needed)
        
        Transaction Creation:
        - New transaction is only created if current transaction has can_pay() = False
        - This ensures we only create new transactions when the current one cannot proceed
        - The new transaction is a copy of the last one (same card, amount, method)
        
        This method is called automatically via post_save signal when bot admin commands set the flags.
        
        Returns: True if transaction was created and order transitioned, False otherwise
        """
        from apps.wallet.models import Transaction
        from apps.wallet.constants import TransactionStatus, TransactionMethod

        if not (self.should_retry or self.should_process):
            return False
        
        try:
            with transaction.atomic():
                # Lock this order row to prevent concurrent retry attempts
                locked_order = (
                    type(self).objects
                    .select_for_update()
                    .get(id=self.id)
                )

                requested_retry = locked_order.should_retry
                requested_process = locked_order.should_process

                if not (requested_retry or requested_process):
                    return False

                # Guard: Do not re-process if already being handled by monitor or already paid/completed
                # This prevents double confirmation/purchase conflicts.
                if locked_order.status in [OrderStatus.PAID, OrderStatus.PROCESSING, OrderStatus.COMPLETED]:
                    logger.warning(f"Order {locked_order.id} retry/process skipped: already in {locked_order.status}")
                    return False

                last_transaction = locked_order.get_last_transaction()
                if not last_transaction:
                    logger.warning("Order has no transaction for retry handling")
                    return False

                # Only enforce can_pay() check for retries, not for manual process.
                if requested_retry and last_transaction.can_pay():
                    logger.warning("Order retry skipped because transaction can still be paid")
                    return False

                # Claim the request before doing any further writes so internal saves
                # cannot re-enter this flow while the order is being processed.
                type(self).objects.filter(pk=locked_order.pk).update(
                    should_retry=False,
                    should_process=False,
                    updated_at=timezone.now(),
                )
                locked_order.should_retry = False
                locked_order.should_process = False

                # Temporarily set order status to PENDING so transaction creation doesn't fail
                original_status = locked_order.status
                expiration = timezone.now() + timezone.timedelta(hours=config.ORDER_EXPIRATION_HOURS)
                type(self).objects.filter(pk=locked_order.pk).update(
                    status=OrderStatus.PENDING,
                    expires_at=expiration,
                    updated_at=timezone.now(),
                )
                locked_order.status = OrderStatus.PENDING
                locked_order.expires_at = expiration

                # Cancel any existing active transactions to free their payment_ids
                # before creating the replacement. Without this, each retry leaks a
                # payment_id slot (there are only 9) until _assign_payment_id raises.
                stale_txs = Transaction.objects.filter(
                    order=locked_order,
                    status__in=[TransactionStatus.PENDING, TransactionStatus.PROCESSING],
                )
                for stale_tx in stale_txs:
                    stale_tx.status = TransactionStatus.CANCELLED
                    if stale_tx.payment_id:
                        stale_tx.archived_payment_id = stale_tx.payment_id
                        stale_tx.payment_id = None
                    stale_tx.save(update_fields=['status', 'payment_id', 'archived_payment_id'])

                # Create new transaction (copy from the last one)
                Transaction.objects.create(
                    user=locked_order.user,
                    order=locked_order,
                    card=last_transaction.card,
                    amount=last_transaction.amount,
                    method=last_transaction.method or TransactionMethod.CARD,
                )
                logger.info("Created replacement transaction for order")

                # Restore original status before transition_to
                if original_status != OrderStatus.PENDING:
                    type(self).objects.filter(pk=locked_order.pk).update(
                        status=original_status,
                        updated_at=timezone.now(),
                    )
                    locked_order.status = original_status

                # Determine target status: process takes priority over retry
                if requested_process:
                    target_status = OrderStatus.PROCESSING
                else:
                    target_status = OrderStatus.PENDING

                # Transition if status needs to change
                if locked_order.status != target_status:
                    locked_order.transition_to(target_status, save=True)
                else:
                    if target_status == OrderStatus.PROCESSING:
                        line = getattr(locked_order, 'lines', None)
                        if line and line.recipient_username:
                            from core.scheduler import schedule_buy_stars
                            schedule_buy_stars(locked_order.id)

            # Refresh self from DB to reflect all changes made on locked_order
            self.refresh_from_db()
            logger.info("Order transaction retry completed")
            return True
        except Exception:
            logger.exception("Error in order transaction retry handling")
            return False

    @property
    def total(self):
        return self.lines.aggregate(total=Sum(F('quantity') * F('price'), output_field=DecimalField()))['total'] or 0
    total.fget.short_description = _("Total")

    def save(self, *args, **kwargs):
        if not self.expires_at and self.status == OrderStatus.PENDING:
            self.expires_at = timezone.now() + timezone.timedelta(hours=config.ORDER_EXPIRATION_HOURS)
        super().save(*args, **kwargs)
    
    @staticmethod
    def check_and_update_expiration(order):
        """
        Lazy evaluation: Check if order is expired and mark it as EXPIRED if needed.
        This function should be called at the start of any order API endpoint.
        Returns: Updated Order instance (refreshes from DB if status changed)
        """
        if order.status == OrderStatus.PENDING and order.is_expired():
            try:
                order.mark_expired()
                order.refresh_from_db()
            except Exception:
                logger.exception("Failed to mark order as expired")
        return order

    def __str__(self):
        return f"Order #{self.id}"

    class Meta:
        db_table = 'orders'
        verbose_name = _("Order")
        verbose_name_plural = _("Orders")
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['user'],
                condition=models.Q(status='pending'),
                name='orders_one_pending_per_user',
            ),
        ]

def get_default_product_id():
    from apps.products.models import Product
    return Product.get_star().id

class Line(models.Model):
    order = models.OneToOneField(Order, on_delete=models.CASCADE, related_name="lines", verbose_name=_("Order"))
    product = models.ForeignKey('products.Product', on_delete=models.PROTECT, related_name="lines", default=get_default_product_id, verbose_name=_("Product"))
    recipient_username = models.CharField(max_length=255, verbose_name=_("Recipient Username"))
    recipient_address = models.CharField(max_length=255, verbose_name=_("Recipient Address"))
    quantity = models.PositiveIntegerField(verbose_name=_("Quantity"))
    price = models.DecimalField(max_digits=10, decimal_places=2, verbose_name=_("Price"))

    @property
    def subtotal(self):
        return self.price * self.quantity
    subtotal.fget.short_description = _("Subtotal")

    def save(self, *args, **kwargs):
        if not self.price:
            self.price = self.product.price_uzs
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.quantity} {_('stars')} {_('for')} {self.recipient_username}"

    class Meta:
        db_table = 'lines'
        verbose_name = _("Line")
        verbose_name_plural = _("Lines")