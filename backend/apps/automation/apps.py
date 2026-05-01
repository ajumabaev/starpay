from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _

class AutomationConfig(AppConfig):
    name = 'apps.automation'
    label = 'automation'
    verbose_name = _('Automation')

    def ready(self):
        import logging
        import sys
        
        logger = logging.getLogger(__name__)
        
        # Only start in API backend containers (not runbot!) to avoid dual-container conflicts
        allowed_commands = {'runserver', 'daphne', 'gunicorn'}
        
        # Check if any allowed_command is present in any argument of sys.argv (to catch paths like /usr/bin/gunicorn)
        is_server_process = any(cmd in arg for arg in sys.argv for cmd in allowed_commands)
        
        if is_server_process:
            try:
                from .models import TelegramAccount
                from .telegram.runner import ensure_monitor_running
                
                accounts = TelegramAccount.objects.filter(
                    can_monitor_payments=True,
                    is_authorized=True,
                    is_active=True
                )
                for account in accounts:
                    ensure_monitor_running(account)
            except Exception as e:
                logger.debug(f"Could not auto-start monitoring (possibly during migrations): {e}")
                
        logger.debug("Automation app initialized")
