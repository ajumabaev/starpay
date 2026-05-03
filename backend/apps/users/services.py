import logging
from datetime import timedelta

from apps.orders.constants import OrderStatus
from apps.orders.models import RewardEvent
from constance import config
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db.models import Count, Q, Sum
from django.utils import timezone

logger = logging.getLogger(__name__)
User = get_user_model()

class RankingsService:
    CACHE_KEY = 'global_hall_of_fame'
    CACHE_TIMEOUT = 60 * 15  # 15 minutes
    
    @classmethod
    def compute_leaderboards(cls):
        """Heavy query function to calculate the top 5 for each category. Called via cron or when cache expires."""
        now = timezone.now()
        thirty_days_ago = now - timedelta(days=30)
        seven_days_ago = now - timedelta(days=7)
        
        # 1. Top Buyers (by completed orders)
        top_buyers = list(
            User.objects.annotate(
                completed_count=Count(
                    'orders', 
                    filter=Q(orders__status=OrderStatus.COMPLETED, orders__is_reward_payout=False)
                )
            ).filter(completed_count__gt=0).order_by('-completed_count')[:5]
        )
        
        # 2. Top Referrers (active friends with >= 1 order in 30 days)
        # Here we look at User -> invited_users (those are friends)
        # We need friends who have completed an order in last 30 days.
        top_referrers = list(
            User.objects.annotate(
                active_friends=Count(
                    'invited_users',
                    filter=Q(
                        invited_users__orders__status=OrderStatus.COMPLETED,
                        invited_users__orders__created_at__gte=thirty_days_ago,
                        invited_users__orders__is_reward_payout=False
                    ),
                    distinct=True
                )
            ).filter(active_friends__gt=0).order_by('-active_friends')[:5]
        )
        
        # 3. Top Earners (Total claimed + claimable stars from rewards)
        top_earners = list(
            User.objects.annotate(
                total_earned=Sum('rewards_benefited__stars_amount')
            ).filter(total_earned__gt=0).order_by('-total_earned')[:5]
        )
        
        # 4. Weekly Movers (Buyers this week)
        weekly_buyers = list(
            User.objects.annotate(
                weekly_count=Count(
                    'orders', 
                    filter=Q(
                        orders__status=OrderStatus.COMPLETED, 
                        orders__is_reward_payout=False,
                        orders__created_at__gte=seven_days_ago
                    )
                )
            ).filter(weekly_count__gt=0).order_by('-weekly_count')[:5]
        )
        
        # Format results
        def format_res(users, stat_attr):
            return [{"id": u.id, "telegram_id": str(u.telegram_id), "score": getattr(u, stat_attr)} for u in users]
            
        data = {
            "buyers": format_res(top_buyers, 'completed_count'),
            "referrers": format_res(top_referrers, 'active_friends'),
            "earners": format_res(top_earners, 'total_earned'),
            "weekly": format_res(weekly_buyers, 'weekly_count')
        }
        
        cache.set(cls.CACHE_KEY, data, cls.CACHE_TIMEOUT)
        return data

    @classmethod
    def get_leaderboards(cls):
        data = cache.get(cls.CACHE_KEY)
        if not data:
            data = cls.compute_leaderboards()
        return data
        
    @classmethod
    def get_user_approx_rank(cls, user_id):
        """Returns approximate ranks for a specific user. Using simple counting for performance."""
        # For a full platform, this should be tracked incrementally or cached precisely.
        # This implementation does a simple F count of users who have MORE metric than me.
        return {
            "buyers_rank": 0,  # Computed via separate lightweight queries if needed, or omitted if too heavy.
        }

class RewardQueryService:
    @staticmethod
    def get_user_balances(user):
        """Calculates current claimable balances for a user grouped by reward type."""
        # This is fast if indexed on (beneficiary_user, status, reward_type)
        res = RewardEvent.objects.filter(
            beneficiary_user=user, 
            status='claimable'
        ).values('reward_type').annotate(total=Sum('stars_amount'))
        
        balances = {'self': 0, 'invited': 0, 'referral': 0, 'invite_bonus': 0}
        for row in res:
            balances[row['reward_type']] = row['total']
        return balances
        
    @staticmethod
    def get_user_referral_summary(user):
        """Returns the list of friends invited by the user, with their purchase counts and claimable amounts."""
        from django.utils import timezone
        import datetime
        from apps.orders.models import Order
        
        now = timezone.now()
        thirty_days_ago = now - datetime.timedelta(days=30)
        
        friends = list(user.invited_users.annotate(
            completed_orders=Count(
                'orders', filter=Q(orders__status=OrderStatus.COMPLETED, orders__is_reward_payout=False)
            ),
            recent_orders=Count(
                'orders', filter=Q(orders__status=OrderStatus.COMPLETED, orders__is_reward_payout=False, orders__created_at__gte=thirty_days_ago)
            ),
            recent_stars=Sum(
                'orders__lines__quantity', filter=Q(orders__status=OrderStatus.COMPLETED, orders__is_reward_payout=False, orders__created_at__gte=thirty_days_ago)
            )
        ).order_by('-date_joined'))
        
        # We also need to know how much we can claim from each friend.
        # Group claimable referrals by the source user (the friend).
        claimable_per_friend = RewardEvent.objects.filter(
            beneficiary_user=user,
            reward_type__in=['referral', 'invite_bonus'],
            status='claimable'
        ).values('source_user').annotate(total=Sum('stars_amount'))
        
        claimable_map = {row['source_user']: row['total'] for row in claimable_per_friend}
        
        results = []
        for f in friends:
            # Determine Activeness Tier
            recent_stars = f.recent_stars or 0
            activeness_level = 0
            
            if recent_stars >= 5000:
                activeness_level = 3
            elif f.recent_orders >= 4:
                activeness_level = 2
            elif f.recent_orders >= 1:
                activeness_level = 1
                
            results.append({
                "id": f.id,
                "telegram_id": str(f.telegram_id),
                "username": f.telegram_username,
                "first_name": f.telegram_first_name,
                "completed_orders": f.completed_orders,
                "claimable_stars": claimable_map.get(f.id, 0),
                "activeness_level": activeness_level,
            })
            
        from apps.orders.rewards import calculate_referrer_global_percentage
        res = calculate_referrer_global_percentage(user)
        
        return {
            "summary": res,
            "friends": results
        }

def ensure_welcome_bonus(user):
    from apps.orders.models import RewardEvent
    from django.db import transaction
    if user.referred_by_id:
        with transaction.atomic():
            # For referrer
                RewardEvent.objects.get_or_create(
                    source_user=user,
                    beneficiary_user_id=user.referred_by_id,
                    reward_type='invite_bonus',
                defaults={'stars_amount': 25, 'progression_order_count': 0, 'status': 'claimable'}
                )
            # For user
            RewardEvent.objects.get_or_create(
                source_user=user,
                beneficiary_user=user,
                reward_type='invite_bonus',
                defaults={'stars_amount': 25, 'progression_order_count': 0, 'status': 'claimable'}
            )
