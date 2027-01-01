"""Private ops routes. Console calls them with X-Internal-Token over admin_net."""

from __future__ import annotations

import hmac

from django.conf import settings
from django.http import HttpResponse, StreamingHttpResponse
from ninja import Router, Schema

from .exceptions import ClientError
from .ops_internal import (
    bot_photo_bytes,
    bot_public,
    get_customer,
    get_order,
    list_customers,
    list_orders,
    ops_stats,
    pay_debt,
    run_order_action,
)
from . import ops_settings
from .sse import (
    acquire_ops_sse_slot,
    iter_ops_event_stream,
    refresh_ops_sse_slot,
    release_ops_sse_slot,
)

router = Router()


class FreezeIn(Schema):
    reason: str = ""


def _expected_token() -> str:
    expected = getattr(settings, "OPS_INTERNAL_TOKEN", "") or ""
    if expected:
        return expected
    try:
        with open("/app/ops_internal_token", encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        return ""


def require_ops_token(request) -> None:
    token = request.headers.get("X-Internal-Token", "")
    expected = _expected_token()
    if not token or not expected or not hmac.compare_digest(token.encode(), expected.encode()):
        raise ClientError("FORBIDDEN", "Forbidden", 403)


@router.get("/bot")
def bot(request):
    require_ops_token(request)
    return bot_public()


@router.get("/bot/photo")
def bot_photo(request):
    require_ops_token(request)
    body, content_type = bot_photo_bytes()
    return HttpResponse(body, content_type=content_type)


@router.get("/stats")
def stats(request):
    return ops_stats(_partner(request))


@router.post("/debt/pay")
def debt_pay(request):
    return pay_debt(_partner(request))


@router.get("/events")
def events(request):
    require_ops_token(request)
    lease = acquire_ops_sse_slot()
    if not lease:
        raise ClientError("OPS_EVENTS_BUSY", "Too many ops event streams", 503)

    class _OpsSseStream:
        def __init__(self):
            self._released = False

        def __iter__(self):
            try:
                yield from iter_ops_event_stream(
                    on_heartbeat=lambda: refresh_ops_sse_slot(lease),
                )
            finally:
                self.close()

        def close(self):
            if self._released:
                return
            self._released = True
            release_ops_sse_slot(lease)

    response = StreamingHttpResponse(_OpsSseStream(), content_type="text/event-stream")
    response["Cache-Control"] = "no-store"
    response["X-Accel-Buffering"] = "no"
    return response


@router.get("/orders")
def orders(request, limit: int = 20, offset: int = 0, q: str = "", status: str = "", days: int = 0, client_id: int = 0):
    return list_orders(
        _partner(request), limit=limit, offset=offset, q=q, status=status, days=days, client_id=client_id
    )


@router.get("/orders/{order_id}")
def order_detail(request, order_id: str):
    return get_order(_partner(request), order_id)


@router.post("/orders/{order_id}/process")
def order_process(request, order_id: str):
    return run_order_action(_partner(request), order_id, "process")


@router.post("/orders/{order_id}/freeze")
def order_freeze(request, order_id: str, payload: FreezeIn):
    return run_order_action(_partner(request), order_id, "freeze", reason=payload.reason)


@router.post("/orders/{order_id}/unfreeze")
def order_unfreeze(request, order_id: str):
    return run_order_action(_partner(request), order_id, "unfreeze")


@router.get("/customers")
def customers(request, limit: int = 20, offset: int = 0, q: str = "", status: str = "", days: int = 0):
    require_ops_token(request)
    return list_customers(limit=limit, offset=offset, q=q, status=status, days=days)


@router.get("/customers/{customer_id}")
def customer_detail(request, customer_id: int):
    require_ops_token(request)
    return get_customer(customer_id)


class CardIn(Schema):
    card_number: str
    holder_first_name: str
    holder_last_name: str
    brand: str = "humo"


class NotifyIn(Schema):
    notify_telegram: str = ""


class WalletIn(Schema):
    mnemonic: str = ""
    version: str = ""
    address: str = ""


class AccountIn(Schema):
    phone: str
    roles: list[str] = []


class AccountsIn(Schema):
    accounts: list[AccountIn]


class AccountIdIn(Schema):
    id: str


class MonitorIn(Schema):
    id: str = ""
    phone: str = ""
    enabled: bool = False


class PhoneIn(Schema):
    phone: str = ""
    roles: list[str] = []
    id: str = ""


class CodeIn(Schema):
    phone: str
    code: str
    roles: list[str] = []


class PasswordIn(Schema):
    phone: str
    password: str
    roles: list[str] = []


def _partner(request):
    require_ops_token(request)
    partner = ops_settings.get_partner(request.headers.get("X-Partner-Id", ""))
    if partner.deleted_at or partner.is_blocked:
        raise ClientError("PARTNER_BLOCKED", "Partner account is blocked", 403)
    if partner.is_frozen and request.method != "GET":
        raise ClientError("PARTNER_FROZEN", "Partner account is read-only", 403)
    return partner


@router.get("/settings")
def settings_read(request):
    return ops_settings.partner_settings(_partner(request))


@router.post("/settings/cards")
def settings_card_add(request, payload: CardIn):
    return ops_settings.partner_add_card(_partner(request), payload.model_dump())


@router.post("/settings/cards/remove")
def settings_card_remove(request, payload: AccountIdIn):
    return ops_settings.partner_remove_card(_partner(request), payload.id)


@router.post("/settings/wallets")
def settings_wallet_add(request, payload: WalletIn):
    return ops_settings.partner_add_wallet(_partner(request), payload.model_dump())


@router.post("/settings/wallets/remove")
def settings_wallet_remove(request, payload: AccountIdIn):
    return ops_settings.partner_remove_wallet(_partner(request), payload.id)


@router.post("/settings/notify")
def settings_notify(request, payload: NotifyIn):
    return ops_settings.partner_save_notify(_partner(request), payload.notify_telegram)


@router.post("/settings/notify/check")
def settings_notify_check(request, payload: NotifyIn):
    return ops_settings.partner_check_notify(_partner(request), payload.notify_telegram)


@router.post("/settings/accounts")
def settings_accounts(request, payload: AccountsIn):
    return ops_settings.partner_save_accounts(_partner(request), [item.model_dump() for item in payload.accounts])


@router.post("/settings/accounts/remove")
def settings_accounts_remove(request, payload: AccountIdIn):
    return ops_settings.partner_remove_account(_partner(request), payload.id)


@router.post("/telegram/code")
def telegram_code(request, payload: PhoneIn):
    return ops_settings.partner_send_code(_partner(request), payload.phone, payload.roles)


@router.post("/telegram/confirm")
def telegram_confirm(request, payload: CodeIn):
    return ops_settings.partner_confirm_code(_partner(request), payload.phone, payload.code, payload.roles)


@router.post("/telegram/password")
def telegram_password(request, payload: PasswordIn):
    return ops_settings.partner_confirm_password(_partner(request), payload.phone, payload.password, payload.roles)


@router.post("/telegram/check")
def telegram_check(request, payload: PhoneIn):
    return ops_settings.partner_check_account(_partner(request), payload.id)


@router.post("/telegram/logout")
def telegram_logout(request, payload: PhoneIn):
    return ops_settings.partner_logout(_partner(request), payload.id)


@router.post("/telegram/fragment/login")
def telegram_fragment_login(request, payload: PhoneIn):
    _partner(request)
    ops_settings.partner_unavailable()


@router.post("/telegram/fragment/check")
def telegram_fragment_check(request, payload: PhoneIn):
    _partner(request)
    ops_settings.partner_unavailable()


@router.post("/telegram/fragment/logout")
def telegram_fragment_logout(request, payload: PhoneIn):
    _partner(request)
    ops_settings.partner_unavailable()


@router.post("/telegram/monitor")
def telegram_monitor(request, payload: MonitorIn):
    _partner(request)
    ops_settings.partner_unavailable()
