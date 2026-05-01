from django.apps import AppConfig
import logging
import atexit
import signal

logger = logging.getLogger(__name__)

# Global flag to track if shutdown is already in progress
_shutdown_in_progress = False


def _unified_signal_handler(signum, frame):
    """Unified signal handler for graceful shutdown of both scheduler and monitoring."""
    global _shutdown_in_progress
    
    if _shutdown_in_progress:
        logger.warning("Shutdown already in progress, ignoring signal")
        # Don't raise SystemExit here - let the process exit naturally during shutdown
        return
    
    _shutdown_in_progress = True
    logger.info("Received shutdown signal; initiating graceful shutdown")
    
    try:
        # Shutdown scheduler if it exists
        try:
            from core.scheduler import stop_scheduler
            stop_scheduler(wait=True)
        except Exception:
            logger.exception("Error shutting down scheduler")
        
        # Shutdown monitoring subprocess if it exists
        try:
            from apps.automation.telegram.runner import stop_telegram_monitoring
            stop_telegram_monitoring()
        except Exception:
            logger.exception("Error shutting down monitoring subprocess")
        
        logger.info("Graceful shutdown completed")
    except Exception:
        logger.exception("Error during graceful shutdown")
    finally:
        # Exit gracefully without raising exceptions
        raise SystemExit(0)


class CoreConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'core'

    def ready(self):
        """Initialize scheduler, signals, and shutdown handlers."""
        import os
        import sys
        import core.signals # Register audit signals

        # Start the scheduler when:
        #   - runserver (dev): only in the main process (not autoreload subprocess)
        #   - daphne / uvicorn (production): always, since there is no autoreload
        # Skip for management commands (migrate, collectstatic, shell, etc.)
        is_runserver = 'runserver' in sys.argv
        is_runbot = 'runbot' in sys.argv
        is_main_process = os.environ.get('RUN_MAIN') == 'true'
        is_daphne = 'daphne' in sys.argv[0] if sys.argv else False
        is_asgi_server = is_daphne or os.environ.get('DAPHNE_RUNNING') == 'true'
        
        # We start the scheduler only on main servers.
        # But we want signal handlers on all long-running processes (Daphne, Bot, Runserver).
        should_start_scheduler = (is_runserver and is_main_process) or is_asgi_server
        should_register_signals = should_start_scheduler or is_runbot

        if should_register_signals:
            try:
                from core.scheduler import start_scheduler, stop_scheduler
                if should_start_scheduler:
                    start_scheduler()
                    logger.debug("Scheduler initialized on app startup")
                
                # Register graceful shutdown handlers
                # Use unified handler that coordinates shutdown of both scheduler and monitoring
                def safe_stop_scheduler():
                    """Wrapper to safely stop scheduler during atexit."""
                    global _shutdown_in_progress
                    if not _shutdown_in_progress:
                        _shutdown_in_progress = True
                        try:
                            # Only stop if it was started
                            if should_start_scheduler:
                                stop_scheduler(wait=True)
                        except Exception:
                            logger.exception("Error stopping scheduler in atexit")
                
                def safe_stop_monitoring():
                    """Wrapper to safely stop monitoring during atexit."""
                    global _shutdown_in_progress
                    if not _shutdown_in_progress:
                        _shutdown_in_progress = True
                    try:
                        from apps.automation.telegram.runner import stop_telegram_monitoring
                        stop_telegram_monitoring()
                    except Exception:
                        logger.exception("Error stopping monitoring in atexit")
                
                atexit.register(safe_stop_monitoring)
                atexit.register(safe_stop_scheduler)
                signal.signal(signal.SIGTERM, _unified_signal_handler)
                signal.signal(signal.SIGINT, _unified_signal_handler)
                
            except Exception:
                logger.exception("Failed to initialize scheduler on startup")
