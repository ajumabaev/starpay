from django.utils.translation import gettext_lazy as _

BOT_CONFIG = {
    'MANUAL_PROCESS_RATE_LIMIT': (120, _('Manual process rate limit (seconds)'), int),
    'TG_BOT_USERNAME': ('', _('Telegram Bot Username'), str),
}