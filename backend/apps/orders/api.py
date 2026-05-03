import logging
from typing import List

from apps.notify.utils import send_notify
from apps.products.models import Product
from apps.wallet.constants import TransactionMethod
from apps.wallet.models import Card, Transaction
from core.rate_limiter import rate_limit, user_or_ip_key
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.http import HttpRequest
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.utils.translation import override as lang_override
from ninja import Router

from .constants import OrderStatus
from .models import Line, Order
from .schemas import OrderCreateIn, OrderOut

logger = logging.getLogger(__name__)

router = Router(tags=["Orders"])

def _build_order_out(order: Order, check_expiry: bool = True) -> dict:
    """Serialize an Order to the frontend-expected dict.
    
    Args:
        check_expiry: If True, lazily marks expired orders (writes to DB).
                     Set to False for read-only list views.
    """
    if check_expiry:
        order = Order.check_and_update_expiration(order)
    
    line = getattr(order, 'lines', None)

    payment_card_number = ""
    payment_card_holder = ""
    payment_amount = 0.0
    
    try:
        tx = order.transactions.select_related('card').order_by('-id').first()
        if tx:
            # Use amount_to_pay if available (includes payment_id + archived_payment_id logic)
            payment_amount = float(getattr(tx, 'amount_to_pay', tx.amount))
            if tx.card:
                payment_card_number = tx.card.number
                payment_card_holder = tx.card.name()
    except Exception:
        pass

    # Ensure expires_at is set (use updated_at as fallback for non-PENDING orders)
    expires_at = order.expires_at or order.updated_at
    
    line_data = {
        "recipient": "",
        "quantity": 0,
        "price": 0.0,
    }
    if line:
        line_data = {
            "recipient": line.data.get('recipient_username') or line.data.get('recipient_address') if line and line.data else "",
            "quantity": line.quantity,
            "price": float(line.price),
            "product_type": getattr(getattr(line, 'product', None), 'type', 'star'),
        }

    return {
        "id": order.id,
        "status": order.status,
        "created_at": order.created_at,
        "expires_at": expires_at,
        "line": line_data,
        "payment_amount": payment_amount,
        "payment_card_number": payment_card_number,
        "payment_card_holder": payment_card_holder,
    }


@router.get("/", response=List[OrderOut])
def list_orders(request: HttpRequest):
    """GET /api/orders/ — returns current user's orders, newest first."""
    # Batch-expire stale PENDING orders in a single UPDATE (no per-row writes)
    Order.objects.filter(
        user=request.user,
        status=OrderStatus.PENDING,
        expires_at__lte=timezone.now(),
    ).update(status=OrderStatus.EXPIRED)

    orders = (
        Order.objects
        .filter(user=request.user)
        .select_related('lines', 'lines__product')
        .prefetch_related('transactions__card')
        .order_by('-created_at')
    )
    return [_build_order_out(o, check_expiry=False) for o in orders]



@router.post("/create/", response={200: OrderOut, 400: dict, 409: dict})
@rate_limit(user_or_ip_key, limit=10, period=60)
def create_order(request: HttpRequest, data: OrderCreateIn):
    # TODO: Implement idempotency key check (from header)
    """POST /api/orders/create/ — place a new order."""

    # One pending order per user at a time
    existing = Order.objects.filter(
        user=request.user,
        status=OrderStatus.PENDING,
    ).first()
    if existing:
        # Send real-time notification to the user
        _user_lang = getattr(request.user, 'language', None) or 'en'
        with lang_override(_user_lang):
            send_notify(request.user.id, {
                "type": "order_duplicate",
                "message": str(_("You already have a pending order. Please complete or cancel it before creating a new one.")),
                "order_id": existing.id,
                "toast_type": "info"
            })
        return 409, {
            "detail": str(_("You already have a pending order.")),
            "order_id": existing.id,
            "notify": True
        }

    # Get active card to attach
    card = Card.get_active_round_robin()
    if not card:
        logger.error("create_order: no active card available")
        return 400, {"detail": str(_("Payment method unavailable. Please try again later."))}

    if data.product_type == 'ton':
        product = Product.get_ton()
        product_config = product.config
        if not product_config:
            return 400, {"detail": str(_("Product configuration unavailable. Please try again later."))}
        min_qty = float(product_config.min_quantity)
        max_qty = float(product_config.max_quantity)
        if not (min_qty <= data.quantity <= max_qty):
            return 400, {"detail": str(_("Quantity must be between %(min)s and %(max)s TON.") % {"min": min_qty, "max": max_qty})}
        
        price_per_item = product.price_uzs  # price per 1 TON
        total_amount = round(float(price_per_item) * data.quantity, 2)
        
        recipient_dir_address = data.recipient.strip()
        username_key = ""
        
        data_json = {'recipient_address': recipient_dir_address}
        lines_update_fields = ['product', 'recipient_address', 'data', 'quantity', 'price']
        
    else:
        product = Product.get_star()
        product_config = product.config
        if not product_config:
            return 400, {"detail": str(_("Product configuration unavailable. Please try again later."))}
        min_qty = int(product_config.min_quantity)
        max_qty = int(product_config.max_quantity)
        if not (min_qty <= data.quantity <= max_qty):
            return 400, {"detail": str(_("Quantity must be between %(min)d and %(max)d stars.") % {"min": min_qty, "max": max_qty})}
        if data.quantity % 1 != 0:
            return 400, {"detail": str(_("Quantity must be a whole number for stars."))}
        
        data.quantity = int(data.quantity)
        price_per_item = product.price_uzs  # price per 1 star in UZS
        total_amount = round(float(price_per_item) * data.quantity, 2)

        # Username must have been validated beforehand via /fragment/validate-username/
        username_key = data.recipient.strip().lstrip('@').lower()
        validation = cache.get(f"validated_username:{username_key}")
        
        if not validation or not validation.get('recipient'):
            return 400, {"detail": str(_("Please validate the username before placing an order."))}
        
        recipient_dir_address = validation.get('recipient')
        if not recipient_dir_address:
            return 400, {"detail": str(_("Invalid username or recipient not found."))}

        data_json = {'recipient_username': username_key, 'recipient_address': recipient_dir_address}
        lines_update_fields = ['product', 'recipient_username', 'recipient_address', 'data', 'quantity', 'price']

    # Create order, line, and transaction in a single atomic transaction
    # to prevent race conditions and UNIQUE constraint violations
    with transaction.atomic():
        try:
            # Create order
            order = Order.objects.create(user=request.user)

            # Create line - use get_or_create to handle potential race conditions
            # If two requests create the same order (shouldn't happen), this ensures at most one Line
            line, created = Line.objects.get_or_create(
                order=order,
                defaults={
                    'product': product,
                    'recipient_username': username_key,
                    'recipient_address': recipient_dir_address,
                    'data': data_json,
                    'quantity': data.quantity,
                    'price': price_per_item,
                }
            )
            
            if not created:
                # Line already exists for this order - update it
                line.product = product
                line.recipient_username = username_key
                line.recipient_address = recipient_dir_address
                line.data = data_json
                line.quantity = data.quantity
                line.price = price_per_item
                line.save(update_fields=lines_update_fields)

            # Create transaction immediately so payment card is available
            Transaction.objects.create(
                user=request.user,
                order=order,
                card=card,
                amount=total_amount,
                method=TransactionMethod.CARD,
            )

            # Re-fetch with related data for response
            order.refresh_from_db()
            return _build_order_out(order)
            
        except IntegrityError as e:
            # Handle UNIQUE constraint violation on order_id or other constraints
            # This can happen in race conditions with rapid concurrent requests
            logger.error(f"IntegrityError during order creation for user {request.user.id}: {str(e)}")
            
            # Check if a PENDING order now exists (race condition resolution)
            existing = Order.objects.filter(
                user=request.user,
                status=OrderStatus.PENDING,
            ).first()
            if existing:
                return 409, {
                    "detail": str(_("You already have a pending order.")),
                    "order_id": existing.id,
                    "notify": True
                }
            
            # Otherwise return generic error
            return 400, {"detail": str(_("Failed to create order. Please try again later."))}


@router.get("/{int:order_id}/", response=OrderOut)
def get_order(request: HttpRequest, order_id: int):
    """GET /api/orders/{id}/ — single order detail.
    
    Automatically checks and marks order as EXPIRED if time has passed.
    """
    order = get_object_or_404(
        Order.objects.select_related('lines', 'lines__product')
        .prefetch_related('transactions__card'),
        id=order_id,
        user=request.user,
    )
    return _build_order_out(order)


@router.post("/{int:order_id}/cancel/", response={200: OrderOut, 400: dict, 403: dict})
@rate_limit(user_or_ip_key, limit=10, period=60)
def cancel_order(request: HttpRequest, order_id: int):
    """POST /api/orders/{id}/cancel/ — cancel a pending order.
    
    NOTE: Expiration is checked automatically in _build_order_out().
    If order is expired, status will be EXPIRED and cancel will be rejected.
    """
    PENALTY_THRESHOLD = 5
    PENALTY_WARNING_LEVELS = [3, 4]

    # Restriction check
    _user_lang = getattr(request.user, 'language', None) or 'ru'
    if hasattr(request.user, 'cancel_restricted_until') and request.user.cancel_restricted_until:
        if request.user.cancel_restricted_until > timezone.now():
            minutes = int((request.user.cancel_restricted_until - timezone.now()).total_seconds() // 60) + 1
            with lang_override(_user_lang):
                send_notify(request.user.id, {
                    "type": "order_cancel_restricted",
                    "message": str(_("You are temporarily restricted from cancelling orders. Try again in %(minutes)d min.") % {"minutes": minutes}),
                    "toast_type": "error"
                })
            return 403, {"detail": str(_("You are restricted from cancelling orders for %(minutes)d more minutes.") % {"minutes": minutes})}

    with transaction.atomic():
        order = get_object_or_404(Order.objects.select_for_update(), id=order_id, user=request.user)
        
        # Check and mark as expired if needed
        order = Order.check_and_update_expiration(order)
        
        if not order.can_transition_to(OrderStatus.CANCELLED):
            return 400, {"detail": str(_("Cannot cancel order with status '%(status)s'.") % {"status": order.status})}

        # Calculate recent consecutive cancels, reset if paid or completed found
        recent_orders = Order.objects.filter(user=request.user).order_by('-created_at')[:PENALTY_THRESHOLD]
        consecutive_cancels = 0
        for o in recent_orders:
            if o.status == OrderStatus.CANCELLED:
                consecutive_cancels += 1
            elif o.status in [OrderStatus.PAID, OrderStatus.COMPLETED]:
                consecutive_cancels = 0  # reset streak if paid/completed found
            else:
                break

        # Penalty logic
        user = request.user
        warn = consecutive_cancels in PENALTY_WARNING_LEVELS
        if consecutive_cancels >= PENALTY_THRESHOLD:
            user.penalty_level += 1
            restrict_minutes = user.penalty_level * 5
            user.cancel_restricted_until = timezone.now() + timezone.timedelta(minutes=restrict_minutes)
            with lang_override(_user_lang):
                send_notify(user.id, {
                    "type": "order_cancel_restricted",
                    "message": str(_("You are restricted from cancelling for %(minutes)d minutes due to repeated cancels.") % {"minutes": restrict_minutes}),
                    "toast_type": "error"
                })
            user.save(update_fields=["penalty_level", "cancel_restricted_until"])
        elif warn:
            with lang_override(_user_lang):
                send_notify(user.id, {
                    "type": "order_cancel_warning",
                    "message": str(_("You have cancelled %(count)d orders in a row. It may lead to restriction.") % {"count": consecutive_cancels}),
                    "toast_type": "info"
                })

        order.transition_to(OrderStatus.CANCELLED)

    return _build_order_out(order)