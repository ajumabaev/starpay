from django.utils.translation import gettext_lazy as _

from core.validators import env

CORE_CONFIG = {
    'WEBAPP_URL': (env.WEBAPP_URL, _('Webapp URL'), str),
    'STAR_COST_USD': (0.013, _('Star price (USD)'), float),
    'TON_PRICE_USD': (14.0, _('TON price (USD)'), float),
    'USD_TO_UZS': (12850.0, _('USD to UZS'), float),
    'MAINTENANCE_MODE': (False, _('Maintenance mode'), bool),
}

CORE_CONFIG_FIELDSETS = {
    'Main': ('WEBAPP_URL', 'MAINTENANCE_MODE'),
    'Finance': ('STAR_COST_USD', 'TON_PRICE_USD', 'USD_TO_UZS'),
    'Products': ('PRODUCT_STAR_NAME', 'PRODUCT_TON_NAME'),
    'Orders': ('ORDER_EXPIRATION_HOURS',),
    'Bot': ('TG_BOT_USERNAME',),
    'System': ('MANUAL_PROCESS_RATE_LIMIT', 'SESSION_CHECK_CACHE_TIMEOUT'),
    'Referrals': (
        'REFERRAL_REFERRER_MAX_ORDERS',
        'REFERRAL_INVITED_MAX_ORDERS',
        'REFERRAL_REFERRER_MAX_PCT',
        'REFERRAL_INVITED_MAX_PCT',
        'REFERRAL_INCOME_MAX_STARS',
        'REFERRAL_INVITED_MAX_STARS',
        'REFERRAL_SELF_MAX_STARS',
    ),
}

class Languages:
    RU = 'ru'
    UZ = 'uz'
    EN = 'en'

    CHOICES = [
        (RU, _('Russian')),
        (UZ, _('Uzbek')),
        (EN, _('English')),
    ]