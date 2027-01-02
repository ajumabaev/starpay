from celery import shared_task
from datetime import timedelta
from decimal import Decimal
import logging
import time

from django.db.models import Sum
from django.utils import timezone

from .analytics import flush_analytics_queue
from .exceptions import ClientError
from .models import BuyOrder, OnChainTransfer, TreasuryLedgerEntry
from .services import fulfill_order, payout_meta_invoked, treasury_balance

logger = logging.getLogger(__name__)

# Re-queue fulfill if Celery dropped the job after payment.
STALE_FULFILL_AFTER = timedelta(minutes=2)
STALE_FULFILL_BATCH = 25

# Expected ops gaps — not crashes. Beat should skip, not dump a traceback.
_SYNC_SKIP_CODES = frozenset(
    {
        "GIFT_ACCOUNT_NOT_READY",
        "NFT_CUSTODY_NOT_READY",
        "FRAGMENT_NOT_CONFIGURED",
        "FRAGMENT_AUTH_REQUIRED",
        "FRAGMENT_AUTH_IN_PROGRESS",
        "FRAGMENT_AUTH_TIMEOUT",
        "BINANCE_NOT_CONFIGURED",
    }
)


def _run_sync_task(name: str, fn):
    try:
        return fn()
    except ClientError as exc:
        if exc.code in _SYNC_SKIP_CODES:
            logger.info("%s_skipped code=%s", name, exc.code)
            return {"ok": True, "skipped": True, "reason": exc.code}
        logger.warning("%s_failed code=%s err=%s", name, exc.code, (exc.client_message or str(exc))[:200])
        return {"ok": False, "code": exc.code, "error": (exc.client_message or str(exc))[:200]}
    except Exception as exc:  # noqa: BLE001
        logger.exception("%s_failed", name)
        return {"ok": False, "error": str(exc)[:200]}


@shared_task
def reconcile_wallets() -> dict:
    """Reconcile platform USDT treasury (credit − debit vs latest balance_after)."""
    credit = (
        TreasuryLedgerEntry.objects.filter(asset_symbol="USDT", entry_type=TreasuryLedgerEntry.CREDIT).aggregate(
            v=Sum("amount")
        )["v"]
        or Decimal("0")
    )
    debit = (
        TreasuryLedgerEntry.objects.filter(asset_symbol="USDT", entry_type=TreasuryLedgerEntry.DEBIT).aggregate(
            v=Sum("amount")
        )["v"]
        or Decimal("0")
    )
    calculated = credit - debit
    balance = treasury_balance("USDT")
    mismatch = calculated != balance
    return {
        "asset": "USDT",
        "credit": str(credit),
        "debit": str(debit),
        "calculated": str(calculated),
        "balance": str(balance),
        "mismatches": 1 if mismatch else 0,
    }


@shared_task
def flush_analytics() -> dict:
    written = flush_analytics_queue()
    return {"written": written}


@shared_task(acks_late=True)
def fulfill_buy_order(order_id: str) -> dict:
    """Fulfill is idempotent: swap/payout claims + committed tx hashes prevent double-sends."""
    from .models import BuyOrder

    order = BuyOrder.objects.filter(id=order_id).select_related("asset").only(
        "manual_fulfill_only", "metadata", "status", "amount_crypto", "asset_id", "asset__symbol", "asset__metadata"
    ).first()
    from .services import is_manual_premium_order

    if order is not None and (
        getattr(order, "manual_fulfill_only", False) or is_manual_premium_order(order)
    ):
        logger.info("fulfill_task_skip_manual_only order=%s", order_id)
        return {"ok": False, "error": "manual_fulfill_only", "skipped": True}
    if order is not None:
        meta = order.metadata if isinstance(order.metadata, dict) else {}
        if meta.get("admin_manual_complete"):
            logger.info("fulfill_task_skip_admin_manual_complete order=%s", order_id)
            return {"ok": False, "error": "admin_manual_complete", "skipped": True}
        if meta.get("fragment_fulfill_abort"):
            logger.info("fulfill_task_skip_fragment_abort order=%s", order_id)
            return {"ok": False, "error": "fragment_fulfill_abort", "skipped": True}
        if order.status in {
            BuyOrder.STATUS_COMPLETED,
            BuyOrder.STATUS_CANCELLED,
            BuyOrder.STATUS_EXPIRED,
            BuyOrder.STATUS_FROZEN,
        }:
            logger.info(
                "fulfill_task_skip_terminal order=%s status=%s",
                order_id,
                order.status,
            )
            return {"ok": False, "error": f"terminal:{order.status}", "skipped": True}
    return fulfill_order(order_id)


def schedule_fulfill_buy_order(order_id: str, *, countdown: int | None = None) -> None:
    """Enqueue fulfill; kombu 5.7+ needs redis-py 6.1+ for the Redis broker transport."""
    oid = str(order_id)
    try:
        if countdown is None:
            fulfill_buy_order.delay(oid)
        else:
            fulfill_buy_order.apply_async(args=[oid], countdown=countdown)
    except Exception as exc:
        msg = str(exc)
        if "Redis transport requires redis-py" in msg:
            logger.error("fulfill_enqueue_redis_py_outdated order=%s err=%s", oid, msg[:200])
            raise ClientError(
                "CELERY_REDIS_PY_OUTDATED",
                "Не удалось поставить заказ в очередь: в образе backend нужен redis-py 6.1.0+ "
                f"(kombu 5.7 / Celery Redis). Пересоберите и задеплойте backend. ({msg[:120]})",
                503,
            ) from exc
        raise


VERIFY_AMBIGUOUS_BATCH = 20
VERIFY_AMBIGUOUS_MAX_AGE = timedelta(days=3)


@shared_task
def verify_ambiguous_payout_task(order_id: str) -> dict:
    """Chain-check one empty payout claim; completes or releases it on a definite verdict."""
    from .payout_verify import resolve_ambiguous_payout

    return _run_sync_task(
        "verify_ambiguous_payout",
        lambda: resolve_ambiguous_payout(str(order_id), apply=True, source="task"),
    )


@shared_task
def verify_ambiguous_payouts_task() -> dict:
    """Beat: re-check every recent payout claim whose Fragment payment may have landed."""
    from .payout_verify import resolve_ambiguous_payout

    since = timezone.now() - VERIFY_AMBIGUOUS_MAX_AGE
    order_ids: list[str] = []
    for oid, status, meta in (
        OnChainTransfer.objects.filter(
            kind=OnChainTransfer.KIND_PAYOUT,
            status__in=[OnChainTransfer.STATUS_SUBMITTED, OnChainTransfer.STATUS_FAILED],
            tx_hash="",
            created_at__gte=since,
        )
        .exclude(order__status=BuyOrder.STATUS_COMPLETED)
        .order_by("updated_at")
        .values_list("order_id", "status", "metadata")
    ):
        row_meta = meta if isinstance(meta, dict) else {}
        # Only journal-tracked claims auto-resolve; legacy ones stay manual (candidates only).
        if not row_meta.get("fragment_tx_tracking") or not payout_meta_invoked(row_meta):
            continue
        order_ids.append(str(oid))
        if len(order_ids) >= VERIFY_AMBIGUOUS_BATCH:
            break

    results: dict[str, str] = {}
    for oid in order_ids:
        try:
            outcome = resolve_ambiguous_payout(oid, apply=True, source="beat")
            results[oid] = str(outcome.get("verdict") or "")
        except Exception:  # noqa: BLE001
            logger.exception("verify_ambiguous_payouts_failed order=%s", oid)
            results[oid] = "error"
    return {"ok": True, "checked": len(order_ids), "results": results}


@shared_task
def retry_stale_fulfillments() -> dict:
    """Re-enqueue paid/swapping/sending orders that never finished (lost Celery jobs).

    Skips orders that already have a payout tx_hash (fully sent). Orders with only a
    swap hash are retried so payout can resume.
    """
    cutoff = timezone.now() - STALE_FULFILL_AFTER
    sent_ids = set(
        OnChainTransfer.objects.filter(
            kind=OnChainTransfer.KIND_PAYOUT,
            status__in=[
                OnChainTransfer.STATUS_SUBMITTED,
                OnChainTransfer.STATUS_CONFIRMED,
                OnChainTransfer.STATUS_DRY_RUN,
            ],
        )
        .exclude(tx_hash="")
        .values_list("order_id", flat=True)
    )
    # Empty SUBMITTED payout: only *invoked* claims are ambiguous (Fragment may have sent).
    # Uninvoked claims are safe — prepare will release and retry on the next fulfill.
    invoked_claim_ids: set = set()
    uninvoked_claim_ids: set = set()
    for oid, meta in OnChainTransfer.objects.filter(
        kind=OnChainTransfer.KIND_PAYOUT,
        status=OnChainTransfer.STATUS_SUBMITTED,
        tx_hash="",
    ).values_list("order_id", "metadata"):
        if payout_meta_invoked(meta):
            invoked_claim_ids.add(oid)
        else:
            uninvoked_claim_ids.add(oid)

    qs = (
        BuyOrder.objects.filter(
            status__in=[
                BuyOrder.STATUS_PAID,
                BuyOrder.STATUS_FULFILLING,
                BuyOrder.STATUS_SWAPPING,
                BuyOrder.STATUS_SENDING,
            ],
            updated_at__lte=cutoff,
            manual_fulfill_only=False,
        )
        .exclude(id__in=sent_ids)
        .exclude(id__in=invoked_claim_ids)
        .exclude(user__is_blocked=True)
        .exclude(user__money_ops_frozen=True)
        .order_by("updated_at")
        .values_list("id", flat=True)[:STALE_FULFILL_BATCH]
    )
    ids = [str(oid) for oid in qs]
    for oid in ids:
        schedule_fulfill_buy_order(oid)

    # Orders with payout hash but not COMPLETED are skipped above — alert ops once.
    try:
        from .ops_alerts import enqueue_ops_loss_alert

        stuck = (
            BuyOrder.objects.filter(
                status__in=[
                    BuyOrder.STATUS_PAID,
                    BuyOrder.STATUS_FULFILLING,
                    BuyOrder.STATUS_SWAPPING,
                    BuyOrder.STATUS_SENDING,
                ],
                updated_at__lte=cutoff,
                id__in=sent_ids,
            )
            .order_by("updated_at")
            .values_list("id", "number", "status")[:10]
        )
        for oid, number, status in stuck:
            enqueue_ops_loss_alert(
                kind=f"fulfill_partial_stuck:{oid}",
                text=(
                    "⚠️ Stuck partial fulfill (beat will not retry)\n"
                    f"Order №{number or oid}\n"
                    f"Status: {status}\n"
                    "Payout tx_hash already exists. Finish in admin (Process / Mark complete)."
                ),
                ttl_sec=60 * 60,
            )
        for oid in list(invoked_claim_ids)[:10]:
            row = (
                BuyOrder.objects.filter(
                    id=oid,
                    status__in=[
                        BuyOrder.STATUS_PAID,
                        BuyOrder.STATUS_FULFILLING,
                        BuyOrder.STATUS_SWAPPING,
                        BuyOrder.STATUS_SENDING,
                    ],
                    updated_at__lte=cutoff,
                )
                .values_list("number", "status")
                .first()
            )
            if not row:
                continue
            number, status = row
            enqueue_ops_loss_alert(
                kind=f"fulfill_claim_no_hash_stuck:{oid}",
                text=(
                    "⚠️ Stuck fulfill claim without tx_hash (beat will not retry)\n"
                    f"Order №{number or oid}\n"
                    f"Status: {status}\n"
                    "Fragment invoke already started; product may be sent. "
                    "Verify Fragment/Telegram then Mark complete — do not force Process blindly."
                ),
                ttl_sec=60 * 60,
            )
    except Exception:  # noqa: BLE001
        logger.exception("stale_partial_ops_alert_failed")

    return {"queued": len(ids), "uninvoked_claims": len(uninvoked_claim_ids)}


@shared_task
def refresh_partner_balances_task() -> dict:
    """Keep partner USDT balances warm so checkout never calls the chain."""
    from .partner_routing import rebuild_ready_partners, refresh_partner_balances

    result = refresh_partner_balances()
    result["ready"] = rebuild_ready_partners()
    return result


@shared_task
def refresh_fx_rates() -> dict:
    """Hourly: refresh CBU USD→UZS and CBR USD→RUB into cache + AppConfig."""
    from .fx import refresh_all_fx_rates

    return refresh_all_fx_rates(force=True)


@shared_task(acks_late=True)
def send_ops_alert_task(text: str) -> dict:
    """Send ops alert using current AppConfig recipient (resolved at send time)."""
    from .ops_alerts import send_ops_alert

    return send_ops_alert(text)


@shared_task(acks_late=True)
def send_order_completed_notify_task(order_id: str) -> dict:
    """Post successful-order message to the configured Telegram chat and buyer DM."""
    from .order_notify import send_order_completed_notify
    from .order_system_broadcasts import send_completed_order_notice

    user_notified = False
    try:
        user_notified = send_completed_order_notice(order_id=order_id)
    except Exception:  # noqa: BLE001
        logger.exception("order_completed_user_dm_failed order=%s", order_id)

    result = send_order_completed_notify(order_id)
    if isinstance(result, dict):
        result["user_notified"] = user_notified
    return result


@shared_task(acks_late=True)
def send_premium_manual_paid_notify_task(order_id: str) -> dict:
    """DM the console notify recipient that 1-month Premium needs a manual grant."""
    from .order_notify import send_premium_manual_paid_notify

    return send_premium_manual_paid_notify(order_id)


@shared_task(acks_late=True, bind=True, max_retries=5, default_retry_delay=30)
def accrue_referral_rewards_task(self, order_id: str) -> dict:
    from .rewards import accrue_referral_rewards

    try:
        return accrue_referral_rewards(order_id)
    except Exception as exc:  # noqa: BLE001
        raise self.retry(exc=exc) from exc


@shared_task(acks_late=True, bind=True, max_retries=8, default_retry_delay=45)
def execute_crypto_operation_task(self, operation_id: str) -> dict:
    from .exceptions import ClientError
    from .rewards import execute_crypto_operation

    try:
        result = execute_crypto_operation(operation_id)
    except ClientError as exc:
        # Should be rare after rewards.py catches routing errors — never let
        # ClientError escape to Celery (UnpickleableExceptionWrapper).
        logger.warning(
            "crypto_op_task_client_error op=%s code=%s msg=%s",
            operation_id,
            exc.code,
            exc.client_message,
        )
        return {"ok": False, "error": exc.code, "message": exc.client_message}
    except Exception:  # noqa: BLE001
        logger.exception("crypto_op_task_crashed op=%s", operation_id)
        return {"ok": False, "error": "internal"}

    if result.get("retry"):
        raise self.retry()
    return result


@shared_task(acks_late=True, bind=True, max_retries=8, default_retry_delay=45)
def execute_spend_gift_claim_task(self, claim_id: str) -> dict:
    from .exceptions import ClientError
    from .spend_gift_rewards import execute_spend_gift_claim

    try:
        result = execute_spend_gift_claim(claim_id)
    except ClientError as exc:
        logger.warning(
            "spend_gift_claim_task_client_error claim=%s code=%s msg=%s",
            claim_id,
            exc.code,
            exc.client_message,
        )
        return {"ok": False, "error": exc.code, "message": exc.client_message}
    except Exception:  # noqa: BLE001
        logger.exception("spend_gift_claim_task_crashed claim=%s", claim_id)
        return {"ok": False, "error": "internal"}

    if result.get("retry"):
        raise self.retry()
    return result


@shared_task(acks_late=True, bind=True, max_retries=8, default_retry_delay=45)
def execute_user_gift_withdraw_task(self, user_gift_id: str) -> dict:
    from .exceptions import ClientError
    from .gift_send import execute_user_gift_withdraw

    try:
        result = execute_user_gift_withdraw(user_gift_id)
    except ClientError as exc:
        logger.warning(
            "user_gift_withdraw_task_client_error id=%s code=%s msg=%s",
            user_gift_id,
            exc.code,
            exc.client_message,
        )
        return {"ok": False, "error": exc.code, "message": exc.client_message}
    except Exception:  # noqa: BLE001
        logger.exception("user_gift_withdraw_task_crashed id=%s", user_gift_id)
        return {"ok": False, "error": "internal"}

    if result.get("retry"):
        raise self.retry()
    return result


@shared_task(acks_late=True, bind=True, max_retries=8, default_retry_delay=45)
def execute_user_premium_redeem_task(self, premium_grant_id: str) -> dict:
    from .exceptions import ClientError
    from .premium_redeem import execute_premium_redeem

    try:
        result = execute_premium_redeem(premium_grant_id)
    except ClientError as exc:
        logger.warning(
            "premium_redeem_task_client_error id=%s code=%s msg=%s",
            premium_grant_id,
            exc.code,
            exc.client_message,
        )
        return {"ok": False, "error": exc.code, "message": exc.client_message}
    except Exception:  # noqa: BLE001
        logger.exception("premium_redeem_task_crashed id=%s", premium_grant_id)
        return {"ok": False, "error": "internal"}

    if result.get("retry"):
        raise self.retry()
    return result


@shared_task
def expire_subscriptions_task() -> dict:
    from .subscriptions import expire_pending_subscription_orders, expire_subscriptions

    active = expire_subscriptions()
    pending = expire_pending_subscription_orders()
    return {**active, **pending}


@shared_task
def expire_pending_buy_orders_task() -> dict:
    """Cancel stale pending_payment buy orders and balance top-ups."""
    from .balance_topup import expire_pending_balance_topups
    from .order_system_broadcasts import process_pending_order_payment_reminders
    from .services import expire_pending_buy_orders

    from .partner_debt import release_expired_invoices

    reminders = process_pending_order_payment_reminders()
    buy = expire_pending_buy_orders()
    topup = expire_pending_balance_topups()
    invoices = release_expired_invoices()
    return {
        "cancelled": int(buy.get("cancelled") or 0) + int(topup.get("cancelled") or 0),
        "buy_cancelled": buy.get("cancelled") or 0,
        "topup_cancelled": topup.get("cancelled") or 0,
        "partner_invoices_expired": invoices,
        "ttl_minutes": buy.get("ttl_minutes") or topup.get("ttl_minutes"),
        "reminders_sent": reminders.get("reminders_sent") or 0,
    }


@shared_task(acks_late=True)
def reconcile_pending_inpay_task() -> dict:
    """Settle Click/Payme invoices already paid at inPAY (merchant API confirm)."""
    from .checkout import reconcile_pending_inpay_payments

    return _run_sync_task("reconcile_pending_inpay", reconcile_pending_inpay_payments)


@shared_task(acks_late=True)
def sync_telegram_gifts_task() -> dict:
    """Hourly: sync unlimited Telegram gifts via Telethon (never hard-delete)."""
    from .gift_sync import sync_telegram_gifts

    return _run_sync_task("sync_telegram_gifts", sync_telegram_gifts)


@shared_task(acks_late=True, soft_time_limit=600, time_limit=660)
def warm_gift_media_storage_task(*, limit: int = 25, only_missing: bool = True) -> dict:
    """Persist missing gift stickers to MediaAsset / R2 (Telethon; batched)."""
    from .gift_media import warm_gift_media_storage

    return _run_sync_task(
        "warm_gift_media_storage",
        lambda: {"ok": True, **warm_gift_media_storage(limit=limit, only_missing=only_missing)},
    )


@shared_task(acks_late=True, soft_time_limit=100, time_limit=120)
def reconcile_nft_custody_task() -> dict:
    """Every ~90s: scan custody account gifts; ingest new; mark missing."""
    from .nft_inventory import reconcile_nft_custody

    return _run_sync_task("reconcile_nft_custody", reconcile_nft_custody)


@shared_task(acks_late=True)
def ingest_custody_gift_task(
    slug: str,
    from_telegram_id: int | None = None,
    custody_msg_id: int | None = None,
    raw: dict | None = None,
) -> dict:
    """Realtime path: enqueue after Telethon sees a new unique gift on custody."""
    from .nft_inventory import ingest_custody_gift
    from .services import nft_inventory_enabled

    if not nft_inventory_enabled():
        return {"ok": True, "skipped": True, "reason": "disabled"}
    row = ingest_custody_gift(
        slug=slug,
        from_telegram_id=from_telegram_id,
        custody_msg_id=custody_msg_id,
        raw=raw or {},
    )
    return {"ok": True, "slug": slug, "created": bool(row)}


@shared_task(acks_late=True)
def sync_collectible_nfts_task() -> dict:
    """Every 10 min: discover resale gift IDs + persist NFT catalog to DB."""
    from .nft_catalog import NFT_CATALOG_ARCHIVED
    from .nft_sync import sync_collectible_nfts

    if NFT_CATALOG_ARCHIVED:
        return {"ok": True, "skipped": True, "reason": "nft_catalog_archived"}
    return _run_sync_task("sync_collectible_nfts", sync_collectible_nfts)


@shared_task(acks_late=True)
def sync_nft_facets_task() -> dict:
    """Hourly: refresh normalized NFT facet tables from active listings."""
    from .nft_catalog import NFT_CATALOG_ARCHIVED, sync_nft_facets_from_listings

    if NFT_CATALOG_ARCHIVED:
        return {"ok": True, "skipped": True, "reason": "nft_catalog_archived"}
    return _run_sync_task(
        "sync_nft_facets",
        lambda: {"ok": True, **sync_nft_facets_from_listings()},
    )


@shared_task(acks_late=True)
def purge_delisted_nfts_task() -> dict:
    """Every 30 min: lazy-clear caches then hard-delete past purge_after."""
    from .nft_catalog import NFT_CATALOG_ARCHIVED, purge_delisted_listings

    if NFT_CATALOG_ARCHIVED:
        return {"ok": True, "skipped": True, "reason": "nft_catalog_archived"}
    return _run_sync_task(
        "purge_delisted_nfts",
        lambda: {"ok": True, **purge_delisted_listings()},
    )


@shared_task(acks_late=True, soft_time_limit=100, time_limit=120)
def expand_nft_search_task(query: str) -> dict:
    """Deprecated: search expand no longer enqueued from request path."""
    return {"ok": False, "skipped": True, "reason": "disabled"}


@shared_task(acks_late=True, soft_time_limit=120, time_limit=150)
def maybe_binance_usdt_topup_task(force: bool = False) -> dict:
    """Keep Fragment USDT funded from Binance (TON network) in the background."""
    from .binance_topup import maybe_topup_fragment_usdt

    try:
        return maybe_topup_fragment_usdt(force=bool(force))
    except ClientError as exc:
        if exc.code in _SYNC_SKIP_CODES:
            logger.info("binance_usdt_topup_skipped code=%s", exc.code)
            return {"ok": True, "skipped": True, "reason": exc.code}
        logger.warning("binance_usdt_topup_failed code=%s err=%s", exc.code, (exc.client_message or str(exc))[:200])
        return {"ok": False, "reason": exc.code, "error": (exc.client_message or str(exc))[:200]}
    except Exception as exc:  # noqa: BLE001
        logger.exception("binance_usdt_topup_task_failed")
        return {"ok": False, "reason": "crash", "error": str(exc)[:200]}


@shared_task(acks_late=True, soft_time_limit=80, time_limit=100)
def poll_binance_pending_topup_task() -> dict:
    """Cheap: only runs Binance withdraw history if a top-up is already in flight."""
    from .binance_topup import maybe_topup_fragment_usdt

    return _run_sync_task(
        "poll_binance_pending_topup",
        lambda: maybe_topup_fragment_usdt(pending_only=True),
    )


@shared_task(acks_late=True, soft_time_limit=100, time_limit=120)
def ensure_fragment_funded_task() -> dict:
    """Periodic safety net: if Fragment USDT is below threshold, enqueue Binance top-up.

    Event-driven enqueue remains primary; this closes the gap when nobody paid/failed
    recently but the wallet drifted below the admin threshold.
    """
    from .binance_topup import enqueue_binance_usdt_topup
    from .models import Wallet

    wallet = Wallet.objects.only("binance_topup_enabled").order_by("id").first()
    if wallet is None or not wallet.binance_topup_enabled:
        return {"ok": True, "skipped": True, "reason": "disabled"}
    queued = enqueue_binance_usdt_topup()
    return {"ok": True, "queued": bool(queued)}


@shared_task(acks_late=True, soft_time_limit=60, time_limit=90)
def decay_risk_profiles_task() -> dict:
    """Gently lower risk scores when suspicious activity stops."""
    from .risk.engine import decay_risk_profiles

    return _run_sync_task("decay_risk_profiles", decay_risk_profiles)


@shared_task(acks_late=True)
def tick_broadcast_campaigns() -> dict:
    """Celery Beat: start due Telegram broadcast campaigns."""
    from .broadcasts import tick_due_campaigns

    return tick_due_campaigns()


@shared_task(acks_late=True, soft_time_limit=7100, time_limit=7200)
def process_broadcast_run(run_id: int) -> dict:
    """Process queued deliveries for one broadcast run (paced for Telegram safety)."""
    from .broadcasts import process_run

    return process_run(int(run_id))


@shared_task(acks_late=True, soft_time_limit=7100, time_limit=7200)
def retry_broadcast_deliveries_task(delivery_ids: list[int]) -> dict:
    """Re-send selected deliveries one-by-one (manual admin retry; paced inside retry_delivery)."""
    from .broadcasts import BATCH_PAUSE_EVERY, BATCH_PAUSE_SECONDS, retry_delivery

    sent = failed = 0
    since_pause = 0
    for did in delivery_ids:
        result = retry_delivery(int(did))
        if result.get("ok"):
            sent += 1
        else:
            failed += 1
        since_pause += 1
        if since_pause >= BATCH_PAUSE_EVERY:
            time.sleep(BATCH_PAUSE_SECONDS)
            since_pause = 0
    return {"ok": True, "sent": sent, "failed": failed, "total": len(delivery_ids)}


@shared_task(acks_late=True, soft_time_limit=240, time_limit=300)
def payout_prize_leaderboard_task() -> dict:
    """Close ended Tashkent prize weeks and fulfill awards (idempotent)."""
    from .prize_leaderboard import payout_closed_weeks

    return payout_closed_weeks()


@shared_task(acks_late=True, soft_time_limit=120, time_limit=180)
def prize_leaderboard_notifications_task() -> dict:
    """Daily prize-rank DMs (user local noon) and pre-deadline countdowns."""
    from .prize_leaderboard_notifications import process_prize_leaderboard_notifications

    return process_prize_leaderboard_notifications()


@shared_task(acks_late=True, soft_time_limit=120, time_limit=180)
def draw_due_giveaways_task() -> dict:
    """Complete ended active giveaways (weighted ticket draw + inventory payout)."""
    from .giveaways import draw_due_giveaways

    return draw_due_giveaways()


@shared_task(acks_late=True, soft_time_limit=120, time_limit=180)
def draw_giveaway_task(giveaway_id: str) -> dict:
    """Run draw for one giveaway (ETA at ends_at or immediate backstop)."""
    from .giveaways import draw_giveaway

    return draw_giveaway(giveaway_id)


@shared_task(acks_late=True, soft_time_limit=45, time_limit=60, rate_limit="30/m")
def warm_fragment_recipient_for_user_task(user_id: int) -> dict:
    """Low-priority: prime Fragment stars-recipient cache + R2 avatar (see rate_limit)."""
    from .user_profile_photo import refresh_profile_photo_from_fragment_sync

    return refresh_profile_photo_from_fragment_sync(int(user_id))


@shared_task(acks_late=True, soft_time_limit=45, time_limit=60, rate_limit="30/m")
def telethon_profile_photo_check_task(user_id: int) -> dict:
    """Background: detect profile photo changes via MTProto (R2 sync only)."""
    from .user_profile_photo import run_telethon_profile_photo_check

    return run_telethon_profile_photo_check(int(user_id))


@shared_task(acks_late=True, soft_time_limit=45, time_limit=60, rate_limit="30/m")
def warm_self_gift_recipient_task(
    user_id: int,
    gift_id: str | None = None,
    gift_kind: str = "unlimited",
) -> dict:
    """Prime Telethon entity + privacy caches for the logged-in user on a gift page."""
    from .telethon_gifts import run_warm_self_gift_recipient_validate

    return run_warm_self_gift_recipient_validate(
        int(user_id),
        gift_id=(gift_id or "").strip() or None,
        gift_kind=(gift_kind or "unlimited"),
    )


@shared_task(acks_late=True, soft_time_limit=45, time_limit=60)
def sync_user_profile_photo_task(
    user_id: int,
    target_revision: str,
    source_url: str | None = None,
) -> dict:
    """Download and store a Telegram userpic when revision changes."""
    from .user_profile_photo import sync_user_profile_photo

    return sync_user_profile_photo(user_id, target_revision, source_url=source_url)


@shared_task(acks_late=True, soft_time_limit=45, time_limit=60, rate_limit="120/m")
def flush_debounced_profile_photo_sync_task(user_id: int) -> dict:
    """Apply pending profile photo to R2 after user stopped changing Telegram userpic."""
    from .user_profile_photo import run_flush_debounced_profile_photo_sync

    return run_flush_debounced_profile_photo_sync(int(user_id))


@shared_task(acks_late=True, soft_time_limit=45, time_limit=60)
def upgrade_user_avatar_webp_task(user_id: int) -> dict:
    """JPEG/PNG (or WebP missing thumb) → WebP thumb + preview in R2."""
    from .models import User
    from .user_profile_photo import upgrade_user_avatar_webp_from_storage

    user = User.objects.filter(pk=int(user_id)).first()
    if not user:
        return {"ok": False, "error": "user_not_found"}
    return upgrade_user_avatar_webp_from_storage(user)
