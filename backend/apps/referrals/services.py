"""
Referral service that handles referral code processing and referrer-referred user relationships.
"""
import logging

from django.contrib.auth import get_user_model
from django.db import transaction

logger = logging.getLogger(__name__)
User = get_user_model()


class ReferralService:
    """
    Service for managing referral relationships.
    
    - Handles referral code validation
    - Sets referred_by field during user creation
    - Tracks referral relationships for reward distribution
    """

    @classmethod
    @transaction.atomic
    def process_referral_registration(cls, telegram_id: int, referral_code: str) -> dict:
        """
        Process a new user registration with a referral code.
        
        Args:
            telegram_id: The Telegram ID of the new user
            referral_code: The referral code provided (format: ref_XXXX or just XXXX)
        
        Returns:
            dict: Status of the referral processing
            {
                'success': bool,
                'user_created': bool,
                'referred_by_user_id': int or None,
                'message': str
            }
        """
        try:
            # Normalize referral code (remove 'ref_' prefix if present)
            if referral_code.startswith('ref_'):
                referral_code = referral_code[4:]
            
            # Find the referrer user by referral code
            referrer = User.objects.filter(referral_code=referral_code).first()
            
            if not referrer:
                logger.warning(f"Invalid referral code: {referral_code}")
                return {
                    'success': False,
                    'user_created': False,
                    'referred_by_user_id': None,
                    'message': f'Invalid referral code: {referral_code}'
                }
            
            # Get or create the user
            user, created = User.objects.get_or_create(telegram_id=telegram_id)
            
            if user.referred_by_id:
                logger.info(f"User {telegram_id} already has a referrer, not setting referral")
                return {
                    'success': False,
                    'user_created': created,
                    'referred_by_user_id': user.referred_by_id,
                    'message': 'User already has a referrer'
                }
            
            from django.utils import timezone
            import datetime
            # If the user was pre-created by middleware, ensure they are genuinely new
            if not created and (timezone.now() - user.date_joined) > datetime.timedelta(minutes=1):
                logger.info(f"User {telegram_id} is an old user, not setting referral")
                return {
                    'success': False,
                    'user_created': False,
                    'referred_by_user_id': user.referred_by_id,
                    'message': 'Cannot set referral for older users'
                }
            
            if user.id != referrer.id:  # Prevent self-referral
                user.referred_by = referrer
                user.save(update_fields=['referred_by'])
                
                # Generate Immediate 25-Star Invite Bonuses
                from apps.orders.models import RewardEvent
                
                # Bonus for the referrer
                RewardEvent.objects.create(
                    source_user=user,
                    beneficiary_user=referrer,
                    reward_type='invite_bonus',
                    stars_amount=25,
                    progression_order_count=0,
                    status='claimable'
                )
                
                # Bonus for the newly invited user
                RewardEvent.objects.create(
                    source_user=user,
                    beneficiary_user=user,
                    reward_type='invite_bonus',
                    stars_amount=25,
                    progression_order_count=0,
                    status='claimable'
                )
                logger.info(
                    f"User {telegram_id} referred by {referrer.telegram_id} "
                    f"(referrer_user_id={referrer.id}, referral_code={referral_code})"
                )
                
                return {
                    'success': True,
                    'user_created': True,
                    'referred_by_user_id': referrer.id,
                    'message': f'User successfully registered with referral from {referrer.telegram_id}'
                }
            else:
                logger.warning(f"User {telegram_id} attempted self-referral with code {referral_code}")
                return {
                    'success': False,
                    'user_created': True,
                    'referred_by_user_id': None,
                    'message': 'Self-referral not allowed'
                }
        
        except Exception as e:
            logger.error(f"Error processing referral for {telegram_id} with code {referral_code}: {e}")
            return {
                'success': False,
                'user_created': False,
                'referred_by_user_id': None,
                'message': f'Error: {str(e)}'
            }

    @classmethod
    def get_referral_link(cls, user) -> str:
        """
        Get the referral link for a user with their referral code.
        
        Args:
            user: User instance
        
        Returns:
            str: Telegram bot link with referral code parameter, or None if bot_username not configured
        """
        from constance import config
        
        bot_username = config.TG_BOT_USERNAME
        if not bot_username:
            logger.warning(
                f"TG_BOT_USERNAME not configured in constance, cannot generate referral link for user {user.id}"
            )
            return None
        
        referral_code = user.referral_code
        
        # Format: https://t.me/bot_username?start=ref_CODE
        return f"https://t.me/{bot_username}?start=ref_{referral_code}"

    @classmethod
    def get_referred_users(cls, user) -> list:
        """
        Get all users referred by this user.
        
        Args:
            user: User instance
        
        Returns:
            list: QuerySet of users referred by this user
        """
        return User.objects.filter(referred_by=user).order_by('-date_joined')

    @classmethod
    def get_referrer(cls, user):
        """
        Get the user who referred this user.
        
        Args:
            user: User instance
        
        Returns:
            User or None: The user who referred this user
        """
        return user.referred_by

    @classmethod
    def get_referral_stats(cls, user) -> dict:
        """
        Get referral statistics for a user.
        
        Args:
            user: User instance
        
        Returns:
            dict: Referral statistics
            {
                'total_referred': int,
                'referred_users': list,
                'is_referred': bool,
                'referred_by_id': int or None
            }
        """
        referred_users = cls.get_referred_users(user)
        
        return {
            'total_referred': referred_users.count(),
            'referred_users': [
                {
                    'id': u.id,
                    'telegram_id': u.telegram_id,
                    'username': u.username,
                    'date_joined': u.date_joined.isoformat() if u.date_joined else None
                }
                for u in referred_users
            ],
            'is_referred': user.referred_by is not None,
            'referred_by_id': user.referred_by_id if user.referred_by else None
        }
