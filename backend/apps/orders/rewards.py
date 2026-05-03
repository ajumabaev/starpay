import logging

from apps.orders.models import Order, RewardEvent
from constance import config
from django.db import transaction

logger = logging.getLogger(__name__)

# Progression Tables: (Completed Orders Threshold, Percentage)
# Evaluated iteratively, highest threshold first.

SELF_PROGRESSION = [
    (25, 6.0),
    (15, 5.5),
    (10, 5.0),
    (7, 4.0),
    (4, 3.0),
    (2, 2.0),
    (1, 1.0),
]

def build_progression(max_orders: int, max_pct: float) -> list[tuple[int, float]]:
    """
    Builds a non-linear progression table of (threshold, percentage) pairs.
    Uses a power curve so later orders add more percentage reward — feels engaging.
    Linear would give equal gains; power curve (exponent < 1) gives accelerating gains.
    Returns something like [(20, 3.0), (12, 2.5), (7, 2.0), (4, 1.5), (2, 1.0), (1, 0.5)]
    """
    steps = min(max_orders, 6)  # at most 6 bracket thresholds
    if steps == 0:
        return []
        
    thresholds = []
    for i in range(steps, 0, -1):
        # threshold points clustered toward the end using power curve 1.5
        t = max(1, round(max_orders * (i / steps) ** 1.5))
        # percent at this tier — power curve 0.65 (slower start, faster growth at end)
        pct = round(max_pct * (i / steps) ** 0.65, 2)
        thresholds.append((t, pct))
        
    # De-duplicate and sort descending by threshold
    seen = set()
    result = []
    for t, p in thresholds:
        if t not in seen:
            seen.add(t)
            result.append((t, p))
            
    return sorted(result, key=lambda x: -x[0])

def get_percentage(count, progression):
    for threshold, percent in progression:
        if count >= threshold:
            return percent
    return 0.0

def calculate_stars_amount(total_spent, percentage, reward_type):
    from apps.products.models import Product
    star_price = Product.get_star().price_uzs
    
    if star_price <= 0:
        return 0, 0.0, 0
    
    # 1. Base Math
    # Money earned as reward in UZS
    reward_uzs = float(total_spent) * (float(percentage) / 100.0)
    
    # Convert money back to stars
    raw_stars = reward_uzs / float(star_price)
    
    # 2. Apply Caps
    cap_key = {
        'self': 'REFERRAL_SELF_MAX_STARS',
        'invited': 'REFERRAL_INVITED_MAX_STARS',
        'referral': 'REFERRAL_INCOME_MAX_STARS'
    }.get(reward_type)
    
    cap = getattr(config, cap_key, 300) if cap_key else 300
    capped_stars = min(raw_stars, cap)
    
    # 3. Round and Enforce Minimum 1 Star
    amount = max(1, int(round(capped_stars))) if raw_stars > 0 else 0
    return amount, raw_stars, cap

def calculate_referrer_global_percentage(referrer):
    import datetime

    from apps.orders.models import Order
    from django.contrib.auth import get_user_model
    from django.utils import timezone
    
    User = get_user_model()
    now = timezone.now()
    thirty_days_ago = now - datetime.timedelta(days=30)
    seven_days_ago = now - datetime.timedelta(days=7)
    
    # 1. Scaling Parameters
    max_pct = float(getattr(config, 'REFERRAL_REFERRER_MAX_PCT', 10.0))
    min_pct = 2.0  # Constant baseline
    scale_range = max_pct - min_pct
    
    # 2. Recency Component (30% of variable range)
    # Most recent invite (blood)
    last_invite = User.objects.filter(referred_by=referrer).order_by('-date_joined').first()
    recency_bonus = 0.0
    days_since_last_newbie = None
    
    if last_invite:
        days_diff = (now - last_invite.date_joined).total_seconds() / (24 * 3600)
        days_since_last_newbie = int(days_diff)
        if days_diff < 30:
            # Linear decay: 1.0 (today) to 0.0 (30 days ago)
            recency_factor = 1.0 - (days_diff / 30.0)
            recency_bonus = scale_range * 0.3 * recency_factor
            
    # 3. Activity Component (70% of variable range)
    active_friends_count = Order.objects.filter(
        user__referred_by=referrer,
        status='completed',
        is_reward_payout=False,
        created_at__gte=seven_days_ago
    ).values('user').distinct().count()
    
    # Incremental activity scaling
    activity_steps = {0: 0.0, 1: 0.2, 2: 0.5, 3: 0.8, 4: 1.0}
    activity_factor = activity_steps.get(active_friends_count, 1.0)
    activity_bonus = scale_range * 0.7 * activity_factor
    
    # 4. Final Aggregation
    pct = min_pct + recency_bonus + activity_bonus
    pct = round(min(pct, max_pct), 1)
    
    # 5. Tier Mapping for UI
    if pct >= 8.0:
        level = 'TURBO'
    elif pct >= 5.0:
        level = 'GOLD'
    else:
        level = 'BASE'
        
    return {
        'percentage': pct,
        'level': level,
        'active_friends_count': active_friends_count,
        'days_since_last_newbie': days_since_last_newbie if days_since_last_newbie is not None and days_since_last_newbie < 30 else None
    }

class RewardEngine:
    @classmethod
    def process_completed_order(cls, order):
        """
        Idempotent engine that calculates and generates RewardEvents when an order completes.
        """
        # Payout orders don't generate rewards
        if order.is_reward_payout:
            return

        # Explicit Idempotency check + DB uniqueness prevents double-dipping
        if RewardEvent.objects.filter(order=order, reward_type__in=['self', 'invited', 'referral']).exists():
            return

        # Ensure order subtotal is valid
        line = getattr(order, 'lines', None)
        if not line or not line.subtotal:
            return
            
        total_spent = line.subtotal
        user = order.user

        prev_completed = Order.objects.filter(
            user=user, 
            status='completed', 
            is_reward_payout=False
        ).exclude(id=order.id).count() 
        current_count = prev_completed + 1

        events_created = []

        try:
            with transaction.atomic():
                # Helper for consistent creation
                def create_reward(beneficiary, r_type, pct, source=user):
                    if pct <= 0: return None
                    
                    from decimal import ROUND_HALF_UP, Decimal
                    # Ensure percentage satisfies DecimalField(decimal_places=2)
                    pct_decimal = Decimal(str(pct)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
                    
                    amount, raw_amount, cap_limit = calculate_stars_amount(total_spent, pct_decimal, r_type)
                    
                    evt, created = RewardEvent.objects.get_or_create(
                        order=order,
                        beneficiary_user=beneficiary,
                        reward_type=r_type,
                        defaults={
                            'source_user': source,
                            'percentage': pct_decimal,
                            'stars_amount': amount,
                            'progression_order_count': current_count,
                            'metadata': {
                                'raw_amount': raw_amount,
                                'cap_limit': cap_limit,
                                'cap_applied': raw_amount > cap_limit
                            }
                        }
                    )
                    return evt if created else None

                # 2. Self Reward
                self_pct = get_percentage(current_count, SELF_PROGRESSION)
                evt = create_reward(user, 'self', self_pct)
                if evt: events_created.append(evt)

                # 3. Invited & Referral Rewards
                if user.referred_by:
                    from constance import config
                    referrer = user.referred_by
                    
                    invited_prog = build_progression(
                        getattr(config, 'REFERRAL_INVITED_MAX_ORDERS', 4),
                        getattr(config, 'REFERRAL_INVITED_MAX_PCT', 3.0)
                    )
                    
                    # Invited Bonus (for the user)
                    inv_max = getattr(config, 'REFERRAL_INVITED_MAX_ORDERS', 4)
                    inv_pct = 0.0 if current_count > inv_max else get_percentage(current_count, invited_prog)
                    evt = create_reward(user, 'invited', inv_pct)
                    if evt: events_created.append(evt)

                    # Referral Bonus (for the referrer) - INFINITE WITH DYNAMIC %
                    ref_res = calculate_referrer_global_percentage(referrer)
                    ref_pct = ref_res['percentage']
                    evt = create_reward(referrer, 'referral', ref_pct)
                    if evt: events_created.append(evt)

                        
        except Exception as e:
            logger.error(f"Error processing rewards for order {order.id}: {e}")
            raise
            
        # Fire Real-time Notifications
        if events_created:
            cls.emit_realtime_updates(events_created)

    @classmethod
    def audit_all_rewards(cls):
        """
        Scans all RewardEvent records and identifies any where stars_amount 
        doesn't match the expected calculation.
        """
        from django.core.exceptions import ValidationError
        
        mismatches = []
        events = RewardEvent.objects.select_related('order', 'order__lines').all()
        
        for event in events:
            try:
                event.clean()
            except ValidationError as e:
                mismatches.append({
                    'id': event.id,
                    'type': event.reward_type,
                    'order_id': event.order_id,
                    'actual': event.stars_amount,
                    'expected': event.calculate_expected_stars(),
                    'error': str(e)
                })
        
        return mismatches
            
    @classmethod
    def emit_realtime_updates(cls, events):
        """Dispatch WebSocket updates to beneficiaries so their UI reflects the new claimable rewards immediately."""
        from apps.notify.utils import send_notify
        from django.contrib.auth import get_user_model
        from django.utils.translation import gettext as _
        from django.utils.translation import override
        User = get_user_model()

        # Group by beneficiary to send 1 socket payload per user
        user_sums = {}
        for e in events:
            uid = e.beneficiary_user_id
            user_sums[uid] = user_sums.get(uid, 0) + e.stars_amount
            
        for uid, total in user_sums.items():
            try:
                user = User.objects.get(pk=uid)

                # Tell the client's frontend to re-fetch their rankings and referral data
                send_notify(uid, {
                    'dispatch': 'rewards_updated',
                    'silent': True,
                })
            except Exception as e:
                logger.error(f"Failed to emit realtime update for user {uid}: {e}")
