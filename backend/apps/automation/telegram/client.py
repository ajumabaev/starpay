import asyncio
import logging
import sys
import os
from telethon import TelegramClient, events
from django.conf import settings
from django.core.cache import cache
from asgiref.sync import sync_to_async

logger = logging.getLogger(__name__)


async def _run_client(client, account_id):
    """
    Main async loop for the Telegram monitoring client.
    """
    from .payment_parser import parse_payment_message, match_payment_to_order, PAYMENT_BOT_ID
    from apps.automation.models import TelegramAccount
    @client.on(events.NewMessage(from_users=PAYMENT_BOT_ID))
    async def handle_new_message(event):
        """Handle incoming payment notifications specifically from the bot."""
        if not event.message.text:
            return
            
        raw_text = event.message.text
        
        parsed = parse_payment_message(raw_text)
        if parsed:
            amount = parsed['amount']
            card_last4 = parsed['card_last4']
            
            # Use sync_to_async for DB operations
            matched = await sync_to_async(match_payment_to_order)(amount, card_last4)

    try:
        # Start the client
        await client.start()
        logger.info("Telegram monitoring client started successfully")
        
        # Maintain the global lock
        lock_task = asyncio.create_task(maintain_monitor_lock())
        
        # Run until disconnected
        await client.run_until_disconnected()
        
        # Cleanup
        lock_task.cancel()
        
    except Exception:
        logger.exception("Error in Telegram monitoring client")
        raise
    finally:
        if client.is_connected():
            await client.disconnect()


def start_monitoring_for_account(account_id):
    """
    Synchronous entry point to start monitoring for a specific account.
    Designed to be called from a management command or a separate process.
    """
    from apps.automation.models import TelegramAccount
    
    account = TelegramAccount.objects.get(pk=account_id)
    if not account.is_authorized or not account.session_file_path:
        raise ValueError(f"Account {account_id} is not authorized")
        
    client = TelegramClient(
        account.session_file_path,
        account.api_id,
        account.api_hash,
        connection_retries=15,
        retry_delay=10,
    )
    
    try:
        asyncio.run(_run_client(client, account_id))
    except KeyboardInterrupt:
        logger.info("Monitoring stopped by user")
    except Exception as e:
        logger.exception("Fatal error in monitoring process")
        sys.exit(1)


import subprocess
import atexit

_monitor_process = None
MONITOR_LOCK_CACHE_KEY = 'telegram_monitor_lock'
MONITOR_LOCK_TIMEOUT = 60  # 1 minute

def is_monitoring_running():
    """Check if monitoring is currently active according to the file lock."""
    global _monitor_process
    if _monitor_process and _monitor_process.poll() is None:
        return True
        
    lock_file = os.path.join(settings.BASE_DIR, 'sessions', 'monitor.lock')
    if os.path.exists(lock_file):
        try:
            with open(lock_file, 'r') as f:
                pid = int(f.read().strip())
            
            # Check if PID is alive
            if sys.platform == 'win32':
                import subprocess as sp
                cmd = ['tasklist', '/FI', f'PID eq {pid}', '/NH']
                res = sp.run(cmd, capture_output=True, text=True)
                if str(pid) in res.stdout:
                    return True
                else:
                    # PID is dead, clean up stale lock file
                    try:
                        os.remove(lock_file)
                    except Exception:
                        logger.exception("Failed to remove stale monitoring lock file")
                    return False
            else:
                try:
                    os.kill(pid, 0)
                    return True
                except (ProcessLookupError, OSError) as e:
                    logger.warning(f"Monitoring lock exists, but process check failed: {str(e)}")
                    # PID is dead, clean up stale lock file
                    try:
                        os.remove(lock_file)
                    except Exception:
                        logger.exception("Failed to remove stale monitoring lock file")
                    return False
        except (ValueError, FileNotFoundError):
            # Lock file is corrupted or doesn't exist
            return False
            
    return False

def start_telegram_monitoring(account_id=None, force=False):
    """
    Start the Telegram monitoring client in a separate process.
    Uses a file-based lock to ensure only one process runs system-wide.
    
    Only spawns during runserver main process. Skips during:
    - Django autoreload subprocess (RUN_MAIN != 'true')
    - Management commands (except runserver)
    - Monitoring subprocess itself (caught by file lock)
    """
    global _monitor_process
    
    # 1. Broaden entry point check to include Daphne and Runbot
    # We exclude commands like migrate, collectstatic, etc.
    allowed_commands = {'runserver', 'runbot', 'daphne', 'gunicorn'}
    current_command = next((arg for arg in sys.argv if not arg.startswith('-') and arg != sys.executable), None)
    
    # Extract command basename if it's a full path (like manage.py)
    if current_command and os.path.sep in current_command:
        current_command = os.path.basename(current_command)
        
    # Check if we are running a management command or a known server 
    is_allowed = any(cmd in sys.argv for cmd in allowed_commands)
    
    if not is_allowed:
        # Fallback: check if we are running manage.py runbot/runserver etc
        if 'manage.py' in sys.argv:
            is_allowed = any(cmd in sys.argv for cmd in allowed_commands)
            
    if not is_allowed:
        logger.debug("Skipping monitoring auto-start: restricted command environment")
        return

    # 3. Use a file-based lock in the sessions directory for system-wide uniqueness
    lock_file = os.path.join(settings.BASE_DIR, 'sessions', 'monitor.lock')
    
    if force:
        logger.info("Forced restart requested: stopping any existing monitor...")
        stop_telegram_monitoring()
    
    # If we already have a handle to a running process in THIS worker, skip
    if _monitor_process and _monitor_process.poll() is None:
        return
            
    # Check if process is still alive if lock exists
    if not force and os.path.exists(lock_file):
        try:
            with open(lock_file, 'r') as f:
                old_pid = int(f.read().strip())
            
            # Cross-platform way to check if PID is alive
            if sys.platform == 'win32':
                import subprocess as sp
                cmd = ['tasklist', '/FI', f'PID eq {old_pid}', '/NH']
                res = sp.run(cmd, capture_output=True, text=True)
                if str(old_pid) in res.stdout:
                    logger.info(f"Telegram monitoring is already active. skipping.")
                    return
                else:
                    # Old PID is dead, clean up stale lock and proceed
                    os.remove(lock_file)
            else:
                try:
                    os.kill(old_pid, 0)
                    return
                except (ProcessLookupError, OSError):
                    # Old PID is dead, clean up stale lock and proceed
                    os.remove(lock_file)
        except (ValueError, OSError, FileNotFoundError):
            # Lock file is corrupted or can't be read/removed, proceed to create new lock
            pass
        
    args = [sys.executable, 'manage.py', 'monitor_payments']
    if account_id:
        args.extend(['--account_id', str(account_id)])
        
    logger.info("Spawning Telegram monitoring subprocess")
    
    try:
        # Don't pipe stdout/stderr in development so they show up in the main console
        # Use DEVNULL for stdin to prevent blocking
        _monitor_process = subprocess.Popen(
            args,
            stdin=subprocess.DEVNULL,
            stdout=None, 
            stderr=None,
            cwd=settings.BASE_DIR,
            env=os.environ.copy()
        )
        
        # Save PID to lock file
        os.makedirs(os.path.dirname(lock_file), exist_ok=True)
        with open(lock_file, 'w') as f:
            f.write(str(_monitor_process.pid))
            
        logger.info("Telegram monitoring subprocess started: %d", _monitor_process.pid)
    except Exception:
        logger.exception("Failed to start Telegram monitoring subprocess")


def stop_telegram_monitoring():
    """Stop the monitoring subprocess and clear the lock gracefully."""
    global _monitor_process
    
    lock_file = os.path.join(settings.BASE_DIR, 'sessions', 'monitor.lock')
    
    # Stop the subprocess gracefully if we have a handle to it
    if _monitor_process:
        logger.info("Stopping Telegram monitoring subprocess...")
        try:
            # Try graceful termination first
            _monitor_process.terminate()
            try:
                _monitor_process.wait(timeout=5)
                logger.info("Monitoring subprocess terminated gracefully")
            except subprocess.TimeoutExpired:
                # If it doesn't stop, force kill it
                logger.warning("Subprocess did not stop gracefully, forcing termination")
                _monitor_process.kill()
                _monitor_process.wait(timeout=2)
        except Exception:
            logger.exception("Error stopping monitoring subprocess")
        finally:
            _monitor_process = None
    
    # Clean up lock file (which subprocess should have cleaned up on its own via atexit)
    if os.path.exists(lock_file):
        try:
            with open(lock_file, 'r') as f:
                pid = int(f.read().strip())
            
            # Only force-kill if subprocess wasn't terminated above
            if _monitor_process is None:
                if sys.platform == 'win32':
                    import subprocess as sp
                    try:
                        # Check if process is still alive and kill if needed
                        # Use timeout to prevent hanging during shutdown
                        cmd = ['tasklist', '/FI', f'PID eq {pid}', '/NH']
                        res = sp.run(cmd, capture_output=True, text=True, timeout=3)
                        if str(pid) in res.stdout:
                            logger.info(f"Force terminating lingering process")
                            sp.run(['taskkill', '/PID', str(pid), '/F'], 
                                   capture_output=True, timeout=2)
                    except (subprocess.TimeoutExpired, Exception):
                        # If subprocess operations timeout, that's okay during shutdown
                        logger.debug("Subprocess check timed out during shutdown")
                else:
                    try:
                        os.kill(pid, 0)  # Check if alive
                        logger.info(f"Force terminating lingering process")
                        os.kill(pid, 9)
                    except (ProcessLookupError, OSError):
                        pass  # Already dead
            
            os.remove(lock_file)
        except Exception:
            logger.exception("Error cleaning up monitoring lock file")
            # Try to remove anyway, but don't fail if it's gone
            try:
                os.remove(lock_file)
            except Exception:
                pass

async def maintain_monitor_lock():
    """Helper task to keep the cache lock alive while monitoring."""
    while True:
        cache.set(MONITOR_LOCK_CACHE_KEY, True, MONITOR_LOCK_TIMEOUT)
        await asyncio.sleep(MONITOR_LOCK_TIMEOUT // 2)
