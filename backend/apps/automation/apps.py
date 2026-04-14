from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _

class AutomationConfig(AppConfig):
    name = 'apps.automation'
    label = 'automation'
    verbose_name = _('Automation')

    def ready(self):
        # Import inside ready to avoid AppRegistryNotReady
        from .telegram.client import start_telegram_monitoring, stop_telegram_monitoring
        import atexit
        import logging
        
        # In production or dev, we attempt to start the monitor.
        # The start_telegram_monitoring function now uses a file-based lock
        # to ensure only one instance runs system-wide.
        import sys
        allowed_commands = {'runserver', 'runbot', 'daphne', 'gunicorn'}
        if any(cmd in sys.argv for cmd in allowed_commands):
            start_telegram_monitoring()
        
        # Register graceful shutdown handler for the monitoring subprocess
        # Note: Signal handlers are coordinated by CoreConfig's unified handler
        atexit.register(stop_telegram_monitoring)
        
        logger = logging.getLogger(__name__)
        logger.debug("Automation app initialized with graceful shutdown handlers")
