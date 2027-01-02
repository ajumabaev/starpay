"""Partner account lifecycle. Credentials live in Console; flags and orders live here."""

from __future__ import annotations

import logging

import httpx
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .exceptions import ClientError
from .locks import try_named_lock
from .models import BuyOrder, OnChainTransfer, Partner

logger = logging.getLogger(__name__)

CONSOLE_ERRORS = {
    "USERNAME_TAKEN": _("This username is already in use."),
    "INVALID_USERNAME": _("Use 3–32 letters, numbers, a dot, underscore or hyphen."),
    "PHONE_TAKEN": _("This login is already in use."),
    "INVALID_PHONE": _("Enter a complete Uzbekistan phone number."),
    "WEAK_PASSWORD": _("Password must be at least 8 characters."),
    "NOT_PARTNER": _("This console account is not a partner."),
    "NOT_FOUND": _("Console account was not found."),
}


def _console(path: str, payload: dict) -> dict:
    from .ops_api import _expected_token

    try:
        response = httpx.post(
            f"{settings.CONSOLE_INTERNAL_URL}/api/internal/partners{path}",
            json=payload,
            headers={"X-Internal-Token": _expected_token()},
            timeout=15.0,
        )
        body = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise ClientError("CONSOLE_UNAVAILABLE", str(_("Console is unavailable. Try again.")), 503) from exc
    if response.status_code >= 400:
        code = str(body.get("code") or "CONSOLE_ERROR")
        message = CONSOLE_ERRORS.get(code) or _("Console rejected the request.")
        raise ClientError(code, str(message), response.status_code)
    return body


def _restrict(partner: Partner, payload: dict) -> None:
    try:
        _console(f"/{partner.external_id}", payload)
    except ClientError as exc:
        if exc.code != "NOT_FOUND":
            raise


def create_partner(*, login: str, password: str, name: str = "") -> Partner:
    body = _console("", {"username": login, "password": password, "name": name})
    partner, _created = Partner.objects.update_or_create(
        external_id=str(body["id"]), defaults={"username": body["username"], "name": name}
    )
    return partner


def change_credentials(partner: Partner, *, login: str = "", password: str = "") -> None:
    body = _console(f"/{partner.external_id}", {"username": login, "password": password})
    if login:
        partner.username = body["username"]
        partner.save(update_fields=["username", "updated_at"])


def set_blocked(partner: Partner, blocked: bool) -> dict:
    if not blocked:
        _console(f"/{partner.external_id}", {"blocked": False})
    partner.is_blocked = blocked
    partner.save(update_fields=["is_blocked", "updated_at"])
    if not blocked:
        return {"moved": 0, "held": 0}
    # Local flag and handoff first: StarPay stays closed even if Console is down.
    result = handoff_orders(partner)
    _restrict(partner, {"blocked": True})
    return result


def set_frozen(partner: Partner, frozen: bool) -> dict:
    if not frozen:
        _console(f"/{partner.external_id}", {"frozen": False})
    partner.is_frozen = frozen
    partner.save(update_fields=["is_frozen", "updated_at"])
    if not frozen:
        return {"moved": 0, "held": 0}
    result = handoff_orders(partner)
    _restrict(partner, {"frozen": True})
    return result


def delete_partner(partner: Partner) -> dict:
    """Tombstone: close access, keep history, drop credentials that are no longer needed."""
    # Console first: a failure leaves the partner untouched and retryable.
    _restrict(partner, {"deleted": True})
    with transaction.atomic():
        for order in partner.orders.all().iterator():
            if order.snapshot_provider(final=order.status in BuyOrder.TERMINAL_STATUSES):
                BuyOrder.objects.filter(pk=order.pk).update(provider_snapshot=order.provider_snapshot)
        partner.deleted_at = timezone.now()
        partner.is_blocked = True
        partner.notify_telegram = ""
        partner.notify_telegram_id = None
        partner.save()
    result = handoff_orders(partner)
    partner.cards.all().delete()
    partner.telegram_accounts.all().delete()
    # A payout of unknown outcome is still verified against the partner wallet.
    if not result["held"]:
        partner.wallets.all().delete()
    return result


def handoff_orders(partner: Partner) -> dict:
    result = {"moved": 0, "held": 0}
    ids = list(partner.orders.exclude(status__in=BuyOrder.TERMINAL_STATUSES).values_list("id", flat=True))
    for order_id in ids:
        with try_named_lock(f"fulfill:{order_id}", ttl_seconds=900) as owned:
            outcome = handoff_if_inactive(order_id) if owned else "held"
        if outcome:
            result[outcome] += 1
    return result


def safe_handoff(order_id) -> None:
    """Handoff must not stop StarPay fulfillment when partner data is unhealthy."""
    try:
        handoff_if_inactive(order_id, schedule=False)
    except Exception:
        logger.exception("partner_handoff_skipped order=%s", order_id)


def handoff_if_inactive(order_id, *, schedule: bool = True) -> str | None:
    """Move an unfinished order of an inactive partner to main StarPay.

    ``held`` means a payout may already be on chain, so the paying wallet must not change.
    """
    from .risk.freeze import admin_unfreeze_order
    from .risk.freeze_policy import partner_can_unfreeze

    with transaction.atomic():
        order = BuyOrder.objects.select_for_update().filter(id=order_id).first()
        if order is None or order.status in BuyOrder.TERMINAL_STATUSES:
            return None
        if not order.assigned_partner_id or order.assigned_partner.accepts_orders:
            return None
        claimed = OnChainTransfer.objects.filter(idempotency_key=f"payout:{order.id}").exclude(
            status=OnChainTransfer.STATUS_FAILED
        )
        if order.payout_tx_hash or claimed.exists():
            return "held"
        soft_freeze = partner_can_unfreeze(order)
        order.snapshot_provider()
        order.provider_snapshot = {**order.provider_snapshot, "handed_off_at": timezone.now().isoformat()}
        order.assigned_partner = None
        meta = dict(order.metadata or {})
        meta.pop("partner_commission_percent", None)
        order.metadata = meta
        order.save(update_fields=["assigned_partner", "provider_snapshot", "metadata", "updated_at"])
        if soft_freeze:
            admin_unfreeze_order(order_id=str(order.id))
            order.refresh_from_db()
        if schedule and order.status in BuyOrder.ACTIVE_FULFILL_STATUSES:
            from .tasks import schedule_fulfill_buy_order

            transaction.on_commit(lambda: schedule_fulfill_buy_order(str(order.id)))
    return "moved"
