"""
APScheduler configuration for periodic tasks.
Replaces Celery Beat - runs in-process without external services.
"""

import logging

from apscheduler.schedulers.background import BackgroundScheduler

logger = logging.getLogger(__name__)

_scheduler = None


def start_scheduler():
    """Initialize and start the background scheduler."""
    global _scheduler
    
    if _scheduler is not None:
        logger.warning("Scheduler already running")
        return _scheduler
    
    try:
        _scheduler = BackgroundScheduler(daemon=True)
        
        # Add periodic tasks
        
        # Sync all finance data - run on startup and every 1 hour
        _scheduler.add_job(
            func=_run_sync_finance_data,
            trigger="interval",
            hours=1,
            id="sync_finance_data",
            name="Sync finance data (USD rate + star cost)",
            replace_existing=True,
            max_instances=1,
        )
        
        # Telegram automation tasks (if needed)
        # Check all sessions every 15 minutes
        _scheduler.add_job(
            func=_run_check_sessions,
            trigger="interval",
            minutes=15,
            id="check_all_sessions",
            name="Check all Telegram sessions",
            replace_existing=True,
            max_instances=1,
        )
        
        # Rotate sessions every 2 hours
        _scheduler.add_job(
            func=_run_rotate_sessions,
            trigger="interval",
            hours=2,
            id="rotate_sessions",
            name="Rotate Telegram sessions",
            replace_existing=True,
            max_instances=1,
        )
        
        # Check for stuck orders and notify admins - every 5 minutes
        _scheduler.add_job(
            func=_run_check_stuck_orders,
            trigger="interval",
            minutes=5,
            id="check_stuck_orders",
            name="Check stuck orders and notify admins",
            replace_existing=True,
            max_instances=1,
        )
        
        # Pre-compute service status to load into the cache - every 10 seconds
        _scheduler.add_job(
            func=_run_update_service_status,
            trigger="interval",
            seconds=10,
            id="update_service_status",
            name="Update the service status cache for SSE clients",
            replace_existing=True,
            max_instances=1,
        )
        
        _scheduler.start()
        logger.debug("Scheduler started successfully with periodic tasks")
        
        return _scheduler
        
    except Exception:
        logger.exception("Failed to start scheduler")
        raise


def get_scheduler():
    """Get the current scheduler instance."""
    return _scheduler


def stop_scheduler(wait=True):
    """Stop the scheduler, waiting for currently executing jobs to finish."""
    global _scheduler
    
    if _scheduler is not None:
        try:
            logger.info(f"Stopping scheduler (wait={wait})...")
            _scheduler.shutdown(wait=wait)
            logger.info("Scheduler stopped successfully")
        except Exception:
            logger.exception("Error stopping scheduler")
        finally:
            _scheduler = None

def _run_sync_finance_data():
    """Wrapper for sync_finance_data task."""
    import sys

    from core.distributed_lock import distributed_lock
    # Don't try locking heavily in test runs, but it's safe if cache is setup.
    if 'test' in sys.argv:
        lock_manager = distributed_lock("sync_finance_data", ttl_seconds=30, skip_if_held=False)
    else:
        lock_manager = distributed_lock("sync_finance_data", ttl_seconds=3000)

    with lock_manager as acquired:
        if not acquired: return
        from django import db
        db.close_old_connections()
        try:
            from core.services import sync_finance_data
            logger.debug("Running sync_finance_data task")
            sync_finance_data()
            logger.debug("sync_finance_data completed successfully")
        except Exception:
            logger.exception("Error in sync_finance_data")
        finally:
            db.connection.close()


def _run_check_sessions():
    """Wrapper for check_all_sessions task."""
    from core.distributed_lock import distributed_lock
    with distributed_lock("check_all_sessions", ttl_seconds=600) as acquired:
        if not acquired: return
        from django import db
        db.close_old_connections()
        try:
            from apps.automation.tasks import check_all_sessions
            logger.debug("Running check_all_sessions task")
            check_all_sessions()
            logger.debug("check_all_sessions completed")
        except Exception:
            logger.exception("Error in check_all_sessions")
        finally:
            db.connection.close()


def _run_rotate_sessions():
    """Wrapper for rotate_sessions task."""
    from core.distributed_lock import distributed_lock
    with distributed_lock("rotate_sessions", ttl_seconds=3600) as acquired:
        if not acquired: return
        from django import db
        db.close_old_connections()
        try:
            from apps.automation.tasks import rotate_sessions
            logger.info("Running rotate_sessions task")
            rotate_sessions()
            logger.info("rotate_sessions completed")
        except Exception:
            logger.exception("Error in rotate_sessions")
        finally:
            db.connection.close()


def _run_check_stuck_orders():
    """Wrapper for check_stuck_orders task."""
    from core.distributed_lock import distributed_lock
    with distributed_lock("check_stuck_orders", ttl_seconds=120) as acquired:
        if not acquired: return
        from django import db
        db.close_old_connections()
        try:
            from apps.orders.tasks import check_stuck_orders
            logger.info("Running check_stuck_orders task")
            check_stuck_orders()
            logger.info("check_stuck_orders completed")
        except Exception:
            logger.exception("Error in check_stuck_orders")
        finally:
            db.connection.close()

def _run_update_service_status():
    """Background task to regularly update SSE service status cache."""
    from django import db

    from core.distributed_lock import distributed_lock
    with distributed_lock("update_service_status", ttl_seconds=5) as acquired:
        if not acquired: return
        db.close_old_connections()
        try:
            from django.core.cache import cache

            from core.api import _compute_service_status
            status = _compute_service_status()
            cache.set("service_status_cache", status, 30)
        except Exception:
            logger.exception("Error updating service status cache")
        finally:
            db.connection.close()


# ── Background star-purchase ───────────────────────────────────────────────────

def schedule_buy_stars(order_id: int) -> None:
    """
    Schedule buy_stars_task to run immediately in a background thread via APScheduler.

    This decouples the slow Playwright operation from the HTTP request cycle so
    that transition_to() returns instantly and the user gets a response without
    waiting for the Fragment API.

    Falls back to a plain daemon thread if the scheduler is not running yet
    (e.g., management commands, tests).
    """
    scheduler = get_scheduler()
    if scheduler is not None and scheduler.running:
        try:
            scheduler.add_job(
                func=_run_buy_stars_for_order,
                args=[order_id],
                trigger='date',          # run once, immediately
                id=f"buy_stars_{order_id}",
                replace_existing=True,   # deduplicate if called twice
                max_instances=1,
            )
            logger.info("Scheduled background buy_stars job")
            return
        except Exception:
            logger.exception("Failed to add scheduler job; falling back to thread")

    # Fallback: plain daemon thread (no-op if scheduler unavailable)
    import threading
    t = threading.Thread(
        target=_run_buy_stars_for_order,
        args=(order_id,),
        daemon=True,
        name=f"buy_stars_{order_id}",
    )
    t.start()
    logger.info("Spawned daemon thread for buy_stars")


_FRAGMENT_AUTH_ERROR_PATTERNS = (
    'session expired',
    'not authorized',
    'unauthorized',
    'invalid hash',
    'please update cookies',
)

# These indicate a configuration/setup problem, not a recoverable auth error.
# They must NOT trigger the automatic re-auth loop.
_FRAGMENT_CONFIG_ERROR_PATTERNS = (
    'no active fragment account',
    'stel_ton_token',
    'connect ton',
    'missing stel_ton_token',
)


def _is_fragment_config_error(exc: Exception) -> bool:
    """Return True when the error requires admin action (missing credentials etc)."""
    msg = str(exc).lower()
    return any(p in msg for p in _FRAGMENT_CONFIG_ERROR_PATTERNS)


def _is_fragment_auth_error(exc: Exception) -> bool:
    """Return True when the exception looks like a stale/expired Fragment session."""
    if _is_fragment_config_error(exc):
        return False
    return any(p in str(exc).lower() for p in _FRAGMENT_AUTH_ERROR_PATTERNS)


def _try_refresh_fragment_auth() -> bool:
    """
    Attempt to re-authenticate the active Fragment account via Playwright.
    Called synchronously from a background thread (APScheduler / daemon thread).
    Returns True on success.
    """
    import asyncio
    try:
        from apps.automation.fragment.client import fragment_auto_auth
        from apps.automation.models import FragmentAccount

        account = FragmentAccount.objects.filter(is_active=True).first()
        if not account:
            logger.warning("buy_stars: no active Fragment account available for re-auth")
            return False

        logger.info("buy_stars: Fragment auth error detected — attempting full re-authentication")
        success = asyncio.run(fragment_auto_auth.run_auth_flow(account.id, force_full=True))
        if success:
            logger.info("buy_stars: Fragment re-authentication succeeded")
        else:
            logger.error("buy_stars: Fragment re-authentication failed")
        return success
    except Exception:
        logger.exception("buy_stars: error during Fragment re-authentication")
        return False


def _run_buy_stars_for_order(order_id: int) -> None:
    """
    Background task: executes buy_stars_task and updates the order/transaction
    status to COMPLETED or FAILED.

    This is the single place that runs Playwright and does the purchase.
    It must NOT call Order.transition_to() (which would schedule another
    background job and create an infinite loop). Instead it does a direct
    status update so the post_save signal fires for WebSocket notifications.
    """
    import django
    from django.db import connection

    # Ensure Django ORM is available in threads spawned outside of a request
    try:
        from django.apps import apps as _apps
        _apps.check_apps_ready()
    except Exception:
        django.setup()

    try:
        from apps.notify.utils import send_notify
        from apps.orders.constants import OrderStatus
        from apps.orders.models import Order
        from apps.wallet.constants import TransactionStatus
        from django.utils.translation import gettext_lazy as _

        try:
            order = (
                Order.objects
                .select_related('lines', 'user')
                .prefetch_related('transactions')
                .get(id=order_id)
            )
        except Order.DoesNotExist:
            logger.error("buy_stars background: order not found")
            return

        # Guard: only process if order is in a state that expects star purchase
        if order.status not in [OrderStatus.PAID, OrderStatus.PROCESSING]:
            logger.warning("buy_stars background: unexpected order status; skipping")
            return

        line = getattr(order, 'lines', None)
        star_data = line.get_star_data() if line else None

        if not star_data or not star_data.get('recipient_username'):
            logger.error("buy_stars background: missing order recipient data")
            order.status = OrderStatus.FAILED
            order.save(update_fields=['status', 'updated_at'])
            for tx in order.transactions.all():
                if tx.status in [TransactionStatus.PENDING, TransactionStatus.PROCESSING, TransactionStatus.PAID]:
                    tx.status = TransactionStatus.FAILED
                    if tx.payment_id:
                        tx.archived_payment_id = tx.payment_id
                        tx.payment_id = None
                    tx.save(update_fields=['status', 'payment_id', 'archived_payment_id'])
            try:
                from django.utils.translation import gettext as _
                from django.utils.translation import override as lang_override
                _user_lang = getattr(order.user, 'language', None) or 'en'
                with lang_override(_user_lang):
                    send_notify(order.user.id, {
                        'type': 'order_star_purchase_failed',
                        'message': _("Failed to send stars for order \u2116%(id)s. Please contact support.") % {"id": order.id},
                        'order_id': order.id,
                        'toast_type': 'error',
                    })
            except Exception:
                logger.exception("buy_stars background: failed to notify user")
            return

        logger.info("buy_stars background: starting purchase")

        from apps.automation.fragment.tasks import buy_stars_task

        last_exc = None

        def _attempt_purchase():
            nonlocal last_exc
            success = buy_stars_task(star_data.get('recipient_username'), line.quantity, star_data.get('recipient_address'))
            if success is not True:
                raise ValueError("buy_stars_task returned unexpected value: %r" % success)

        # ── Single attempt — no retries ─────────────────────────────────────
        try:
            _attempt_purchase()
        except Exception as exc:
            last_exc = exc
            if _is_fragment_config_error(exc):
                logger.error("buy_stars background: Fragment account not configured: %s", exc)
                try:
                    from apps.bot.utils import notify_staff_error_sync
                    notify_staff_error_sync(
                        "Fragment Account Needs Attention",
                        {"Action": str(exc)},
                        error_code="FRAGMENT_CONFIG_ERROR"
                    )
                except Exception:
                    logger.exception("buy_stars background: failed to send config error notification")
            else:
                if type(exc).__name__ in (
                    'ValueError', 'InsufficientBalanceError', 'InvalidAmountError',
                    'UserNotFoundError', 'TransactionError', 'PaymentInitiationError',
                    'AuthenticationError', 'FragmentAPIException'
                ):
                    if type(exc).__name__ == 'InsufficientBalanceError':
                        logger.error("buy_stars background: purchase failed - Insufficient balance")
                    else:
                        logger.error("buy_stars background: purchase failed - %s", type(exc).__name__)
                else:
                    logger.exception("buy_stars background: purchase failed")

        if last_exc is None:
            # ── Success: mark order COMPLETED ────────────────────────────────
            order.status = OrderStatus.COMPLETED
            order.save(update_fields=['status', 'updated_at'])
            
            # Since we bypassed transition_to() to avoid infinite loops, we must explicitly trigger rewards
            from apps.orders.rewards import RewardEngine
            try:
                RewardEngine.process_completed_order(order)
            except Exception as e:
                logger.error(f"buy_stars background: RewardEngine failed: {e}")

            for tx in order.transactions.all():
                if tx.status in [TransactionStatus.PENDING, TransactionStatus.PROCESSING, TransactionStatus.PAID]:
                    tx.status = TransactionStatus.COMPLETED
                    if tx.payment_id:
                        tx.archived_payment_id = tx.payment_id
                        tx.payment_id = None
                    tx.save(update_fields=['status', 'payment_id', 'archived_payment_id'])

            logger.info("buy_stars background: order completed successfully")

        if last_exc is not None:
            # ── All retries exhausted: mark order FAILED ─────────────────────
            order.status = OrderStatus.FAILED
            order.save(update_fields=['status', 'updated_at'])

            for tx in order.transactions.all():
                if tx.status in [TransactionStatus.PENDING, TransactionStatus.PROCESSING, TransactionStatus.PAID]:
                    tx.status = TransactionStatus.FAILED
                    if tx.payment_id:
                        tx.archived_payment_id = tx.payment_id
                        tx.payment_id = None
                    tx.save(update_fields=['status', 'payment_id', 'archived_payment_id'])

            # Notify the user via WebSocket
            try:
                from django.utils.translation import gettext as _
                from django.utils.translation import override as lang_override
                _user_lang = getattr(order.user, 'language', None) or 'en'
                with lang_override(_user_lang):
                    send_notify(order.user.id, {
                        "type": "order_star_purchase_failed",
                        "message": _("Failed to send stars for order \u2116%(id)s. Please contact support.") % {"id": order_id},
                        "order_id": order_id,
                        "toast_type": "error",
                    })
            except Exception:
                logger.exception("buy_stars background: failed to notify user")

    finally:
        # Return the DB connection to the pool so threads don't exhaust connections
        connection.close()


# ── Background TON top-up ──────────────────────────────────────────────────────

def schedule_topup_ton(order_id: int) -> None:
    """
    Schedule topup_ton_task to run immediately in a background thread via APScheduler.

    Mirrors schedule_buy_stars exactly. Falls back to a daemon thread if the
    scheduler is not running yet.
    """
    scheduler = get_scheduler()
    if scheduler is not None and scheduler.running:
        try:
            scheduler.add_job(
                func=_run_topup_ton_for_order,
                args=[order_id],
                trigger='date',
                id=f"topup_ton_{order_id}",
                replace_existing=True,
                max_instances=1,
            )
            logger.info("Scheduled background topup_ton job")
            return
        except Exception:
            logger.exception("Failed to add scheduler job; falling back to thread")

    import threading
    t = threading.Thread(
        target=_run_topup_ton_for_order,
        args=(order_id,),
        daemon=True,
        name=f"topup_ton_{order_id}",
    )
    t.start()
    logger.info("Spawned daemon thread for topup_ton")


def _run_topup_ton_for_order(order_id: int) -> None:
    """
    Background task: executes topup_ton_task and updates order/transaction status.

    Does NOT call Order.transition_to() to avoid infinite loops — does a direct
    status update so the post_save signal fires for WebSocket notifications.
    """
    import django
    from django.db import connection

    try:
        from django.apps import apps as _apps
        _apps.check_apps_ready()
    except Exception:
        django.setup()

    try:
        from apps.notify.utils import send_notify
        from apps.orders.constants import OrderStatus
        from apps.orders.models import Order
        from apps.wallet.constants import TransactionStatus

        try:
            order = (
                Order.objects
                .select_related('lines', 'lines__product', 'user')
                .prefetch_related('transactions')
                .get(id=order_id)
            )
        except Order.DoesNotExist:
            logger.error("topup_ton background: order not found")
            return

        if order.status not in [OrderStatus.PAID, OrderStatus.PROCESSING]:
            logger.warning("topup_ton background: unexpected order status; skipping")
            return

        line = getattr(order, 'lines', None)
        ton_data = line.get_ton_data() if line else None

        if not ton_data or not ton_data.get('recipient_address'):
            logger.error("topup_ton background: missing TON recipient data")
            order.status = OrderStatus.FAILED
            order.save(update_fields=['status', 'updated_at'])
            for tx in order.transactions.all():
                if tx.status in [TransactionStatus.PENDING, TransactionStatus.PROCESSING, TransactionStatus.PAID]:
                    tx.status = TransactionStatus.FAILED
                    if tx.payment_id:
                        tx.archived_payment_id = tx.payment_id
                        tx.payment_id = None
                    tx.save(update_fields=['status', 'payment_id', 'archived_payment_id'])
            try:
                from django.utils.translation import gettext as _
                from django.utils.translation import override as lang_override
                _user_lang = getattr(order.user, 'language', None) or 'en'
                with lang_override(_user_lang):
                    send_notify(order.user.id, {
                        'type': 'order_ton_topup_failed',
                        'message': _("Failed to top up TON for order \u2116%(id)s. Please contact support.") % {"id": order.id},
                        'order_id': order.id,
                        'toast_type': 'error',
                    })
            except Exception:
                logger.exception("topup_ton background: failed to notify user")
            return

        recipient_address = ton_data['recipient_address']
        # quantity = how many TON the user ordered; price = per-1-TON price in UZS
        amount_ton = float(line.quantity)

        logger.info("topup_ton background: starting purchase")

        from apps.automation.fragment.tasks import topup_ton_task

        last_exc = None
        try:
            topup_ton_task(recipient_address, amount_ton)
        except Exception as exc:
            last_exc = exc
            if _is_fragment_config_error(exc):
                logger.error("topup_ton background: Fragment account not configured: %s", exc)
                try:
                    from apps.bot.utils import notify_staff_error_sync
                    notify_staff_error_sync(
                        "Fragment Account Needs Attention",
                        {"Action": str(exc)},
                        error_code="FRAGMENT_CONFIG_ERROR"
                    )
                except Exception:
                    logger.exception("topup_ton background: failed to send config error notification")
            else:
                if type(exc).__name__ in (
                    'ValueError', 'InsufficientBalanceError', 'InvalidAmountError',
                    'UserNotFoundError', 'TransactionError', 'PaymentInitiationError',
                    'AuthenticationError', 'FragmentAPIException'
                ):
                    logger.error("topup_ton background: purchase failed - %s", type(exc).__name__)
                else:
                    logger.exception("topup_ton background: purchase failed")

        if last_exc is None:
            # ── Success ──────────────────────────────────────────────────────────
            order.status = OrderStatus.COMPLETED
            order.save(update_fields=['status', 'updated_at'])

            from apps.orders.rewards import RewardEngine
            try:
                RewardEngine.process_completed_order(order)
            except Exception as e:
                logger.error(f"topup_ton background: RewardEngine failed: {e}")

            for tx in order.transactions.all():
                if tx.status in [TransactionStatus.PENDING, TransactionStatus.PROCESSING, TransactionStatus.PAID]:
                    tx.status = TransactionStatus.COMPLETED
                    if tx.payment_id:
                        tx.archived_payment_id = tx.payment_id
                        tx.payment_id = None
                    tx.save(update_fields=['status', 'payment_id', 'archived_payment_id'])

            logger.info("topup_ton background: order completed successfully")

        if last_exc is not None:
            # ── Failure ──────────────────────────────────────────────────────────
            order.status = OrderStatus.FAILED
            order.save(update_fields=['status', 'updated_at'])

            for tx in order.transactions.all():
                if tx.status in [TransactionStatus.PENDING, TransactionStatus.PROCESSING, TransactionStatus.PAID]:
                    tx.status = TransactionStatus.FAILED
                    if tx.payment_id:
                        tx.archived_payment_id = tx.payment_id
                        tx.payment_id = None
                    tx.save(update_fields=['status', 'payment_id', 'archived_payment_id'])

            try:
                from django.utils.translation import gettext as _
                from django.utils.translation import override as lang_override
                _user_lang = getattr(order.user, 'language', None) or 'en'
                with lang_override(_user_lang):
                    send_notify(order.user.id, {
                        "type": "order_ton_topup_failed",
                        "message": _("Failed to top up TON for order \u2116%(id)s. Please contact support.") % {"id": order_id},
                        "order_id": order_id,
                        "toast_type": "error",
                    })
            except Exception:
                logger.exception("topup_ton background: failed to notify user")

    finally:
        connection.close()
