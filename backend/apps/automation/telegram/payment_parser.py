import re
import logging
from decimal import Decimal, InvalidOperation
from django.core.cache import cache

# Bot ID whose messages we monitor
PAYMENT_BOT_ID = 856254490


def parse_uzs_amount(text: str) -> Decimal | None:
    """
    Parse a UZS amount string like "12.026,00" or "46 228,34" into a Decimal.
    Supports European format (dot/space as thousands sep, comma as decimal).
    """
    # Remove everything except digits, dots, commas, spaces
    cleaned = re.sub(r'[^\d.,\s]', '', text.strip())
    # Remove thousand separators (spaces and dots) then replace comma with dot
    cleaned = cleaned.replace(' ', '').replace('.', '').replace(',', '.')
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def extract_card_last4(line: str) -> str | None:
    """Extract last 4 digits from '💳 HUMOCARD *5583' → '5583'."""
    match = re.search(r'\*(\d{4})', line)
    return match.group(1) if match else None


def parse_payment_message(text: str) -> dict | None:
    """
    Parse a Telegram payment notification message.
    Returns dict with keys: amount (Decimal), card_last4 (str)
    or None if the message doesn't match expected format.
    """
    lines = text.strip().splitlines()

    amount = None
    card_last4 = None

    for line in lines:
        line = line.strip()

        # Incoming amount line: ➕ 12.026,00 UZS
        if line.startswith('➕'):
            parts = line.replace('➕', '').replace('UZS', '').strip()
            amount = parse_uzs_amount(parts)

        # Card line: 💳 HUMOCARD *5583
        elif line.startswith('💳'):
            card_last4 = extract_card_last4(line)

    if amount is None or card_last4 is None:
        return None

    return {
        'amount': amount,
        'card_last4': card_last4,
    }


def match_payment_to_order(amount: Decimal, card_last4: str) -> bool:
    """
    Try to find a PENDING transaction whose amount_to_pay matches
    and whose card last 4 digits match.
    Returns True if a transaction was found and its order marked as paid.
    """
    # Rate limiting: max 20 calls per minute
    cache_key = 'payment_match_attempts'
    attempts = cache.get(cache_key, 0)
    if attempts >= 20:
        return False
    cache.set(cache_key, attempts + 1, 60)  # 1 minute

    from django.conf import settings
    from django.utils import timezone
    from datetime import timedelta
    from apps.wallet.models import Transaction
    from apps.wallet.constants import TransactionStatus
    from apps.orders.constants import OrderStatus

    # Find pending transactions from last 1 hour
    one_hour_ago = timezone.now() - timedelta(hours=1)
    
    # We filter by card last 4 if possible, or check all pending transactions
    pending_txs = Transaction.objects.filter(
        status=TransactionStatus.PENDING,
        created_at__gte=one_hour_ago,
    ).select_related('order', 'card').order_by('-created_at')

    for tx in pending_txs:
        # Check card match
        tx_card_last4 = None
        if tx.card and tx.card.number:
            clean_num = str(tx.card.number).replace(' ', '')
            tx_card_last4 = clean_num[-4:]
            if tx_card_last4 != card_last4:
                continue
        
        # Check amount match
        # amount_to_pay is a property that calculates subtotal + payment_id
        try:
            tx_amount = Decimal(str(tx.amount_to_pay))
            if tx_amount == amount:                
                return tx.confirm_order_payment()
            else:
                continue
        except Exception as e:
            continue

    return False


