"""Settings the console panel shows. Writes the existing singleton rows only.

Does not flip swap_execution_enabled, does not start a second Telethon client,
and does not touch bots.
"""

from __future__ import annotations

import base64
import logging
import os
import re
from contextlib import contextmanager

from django.db import transaction

from . import ton_chain
from .crypto import decrypt_text
from .exceptions import ClientError
from .models import (
    Account,
    AppConfigSingleton,
    Partner,
    PartnerCard,
    PartnerTelegramAccount,
    PartnerWallet,
    PaymentCard,
    Wallet,
)
from .ops_alerts import console_notify_get, console_notify_set, normalize_ops_alert_username
from .services import get_or_create_app_config
from .ton_addresses import derive_addresses

UI_TO_STORE = {
    "W5": "V5R1",
    "v4r2": "V4R2",
    "v3r2": "V3R2",
    "v3r1": "V3R1",
    "V5R1": "V5R1",
    "V4R2": "V4R2",
    "V3R2": "V3R2",
    "V3R1": "V3R1",
}
STORE_TO_UI = {
    "V5R1": "W5",
    "V4R2": "v4r2",
    "V3R2": "v3r2",
    "V3R1": "v3r1",
    "W5": "W5",
    "v4r2": "v4r2",
    "v3r2": "v3r2",
    "v3r1": "v3r1",
}
ROLES = ("fragment", "payment")
logger = logging.getLogger(__name__)


def _digits(value: str) -> str:
    return "".join(ch for ch in (value or "") if ch.isdigit())


def _mask_phone(value: str) -> str:
    digits = _digits(value)
    if digits.startswith("998") and len(digits) >= 12:
        local = digits[3:12]
        return f"+998 {local[:2]} ••• •• {local[7:]}"
    if len(digits) >= 6:
        return f"+{digits[:3]} ••• {digits[-2:]}"
    return ""


def _canonical_phone(phone: str) -> str:
    digits = _digits(phone)
    if digits.startswith("998") and len(digits) >= 12:
        return f"+{digits[:12]}"
    if digits:
        return f"+{digits}"
    return (phone or "").strip()


def _by_phone(phone: str) -> Account | None:
    target = _digits(phone)
    if not target:
        return None
    protected = None
    for row in Account.objects.all():
        if _digits(row.phone) != target:
            continue
        if not _protected(row):
            return row
        protected = row
    return protected


def _protected(row: Account) -> bool:
    """Gift and NFT sessions stay outside the console panel."""
    return bool(row.gift_ops or row.nft_parse or row.nft_custody)


def _roles_of(row: Account, override: list[str] | None = None) -> list[str]:
    if override is not None:
        return [role for role in override if role in ROLES]
    roles: list[str] = []
    if row.monitor_enabled and not _protected(row):
        roles.append("payment")
    return roles


def _account_public(row: Account, roles: list[str] | None = None) -> dict:
    return {
        "id": str(row.pk),
        "phone": row.phone,
        "roles": _roles_of(row, roles),
        "authorized": bool(row.is_authorized),
    }


def _payment_public(row: PaymentCard | None) -> dict | None:
    if row is None or not (row.last4 or row.number):
        return None
    number = _digits(row.number)
    brand = (getattr(row, "brand", "") or PaymentCard.BRAND_HUMO).strip().lower()
    if brand not in {PaymentCard.BRAND_HUMO, PaymentCard.BRAND_UZCARD}:
        brand = PaymentCard.BRAND_HUMO
    return {
        "card_number": number,
        "holder_first_name": row.first_name or "",
        "holder_last_name": row.last_name or "",
        "last4": row.last4 or number[-4:],
        "brand": brand,
    }


def _wallet_public(row: Wallet | None) -> dict | None:
    if row is None or not ((row.address or "").strip() or row.mnemonic):
        return None
    version = STORE_TO_UI.get((row.wallet_version or "").strip(), "")
    if not version or not (row.address or "").strip():
        return None
    return {
        "version": version,
        "address": row.address,
    }


def _fragment_open(wallet: Wallet | None, phone: str) -> bool:
    if wallet is None or _digits(wallet.fragment_phone) != _digits(phone):
        return False
    return bool(wallet.fragment_authenticated_at and (wallet.fragment_cookies_encrypted or "").strip())


def _console_accounts() -> list[dict]:
    """Fragment phone from the wallet, plus the payment-monitor session. Nothing else."""
    wallet = Wallet.objects.order_by("id").first()
    grouped: dict[str, dict] = {}
    payers = list(Account.objects.filter(ops_payment=True).order_by("id"))
    if not payers:
        running = Account.objects.filter(monitor_enabled=True).order_by("id").first()
        if running is not None:
            payers = [running]
    for monitor in payers:
        if not (monitor.phone or "").strip() or _protected(monitor):
            continue
        grouped[_digits(monitor.phone)] = {
            "id": str(monitor.pk),
            "phone": _mask_phone(monitor.phone),
            "roles": ["payment"],
            "authorized": bool(monitor.is_authorized),
            "fragment_active": None,
            "payment_active": bool(monitor.monitor_enabled and monitor.is_authorized),
        }
    fragment_phone = (wallet.fragment_phone or "").strip() if wallet else ""
    if fragment_phone:
        key = _digits(fragment_phone)
        signed_in = _fragment_open(wallet, fragment_phone)
        slot = grouped.get(key)
        if slot is None:
            row = _by_phone(fragment_phone)
            managed = row is not None and not _protected(row)
            grouped[key] = {
                "id": str(row.pk) if managed else "fragment",
                "phone": _mask_phone(fragment_phone),
                "roles": ["fragment"],
                "authorized": bool(row.is_authorized) if managed else signed_in,
                "fragment_active": signed_in,
                "payment_active": None,
            }
        else:
            slot["roles"] = ["fragment", "payment"]
            slot["fragment_active"] = signed_in
    return list(grouped.values())


def read_settings() -> dict:
    card = PaymentCard.objects.order_by("id").first()
    cfg = get_or_create_app_config()
    wallet = Wallet.objects.order_by("id").first()
    notify = console_notify_get()
    return {
        "payment": _payment_public(card),
        "notify_telegram": notify["username"],
        "notify_telegram_id": notify["telegram_id"],
        "wallet": _wallet_public(wallet),
        "accounts": _console_accounts(),
    }


def save_payment(payload: dict) -> dict:
    number = _digits(payload.get("card_number") or "")
    first = (payload.get("holder_first_name") or "").strip()[:64]
    last = (payload.get("holder_last_name") or "").strip()[:64]
    if len(number) != 16 or len(first) < 2 or len(last) < 2:
        raise ClientError("PAYMENT_INVALID", "Card data is invalid", 400)
    row = PaymentCard.objects.order_by("id").first() or PaymentCard()
    row.number = number
    row.first_name = first
    row.last_name = last
    incoming = str(payload.get("brand") or "").strip().lower()
    brand = incoming or (row.brand or PaymentCard.BRAND_HUMO)
    if brand not in {PaymentCard.BRAND_HUMO, PaymentCard.BRAND_UZCARD}:
        raise ClientError("PAYMENT_INVALID", "Card brand is invalid", 400)
    row.brand = brand
    row.save()
    return {"payment": _payment_public(row)}


def save_payment_brand(payload: dict) -> dict:
    brand = str(payload.get("brand") or "").strip().lower()
    if brand not in {PaymentCard.BRAND_HUMO, PaymentCard.BRAND_UZCARD}:
        raise ClientError("PAYMENT_INVALID", "Card brand is invalid", 400)
    row = PaymentCard.objects.order_by("id").first()
    if row is None:
        raise ClientError("PAYMENT_NOT_FOUND", "Payment card is not configured", 404)
    row.brand = brand
    row.save(update_fields=["brand", "updated_at"])
    return {"payment": _payment_public(row)}


def save_notify(username: str) -> dict:
    name = normalize_ops_alert_username(username)
    if name and not (1 <= len(name) <= 32):
        raise ClientError("NOTIFY_INVALID", "Telegram username is invalid", 400)
    current = console_notify_get()
    if normalize_ops_alert_username(current["username"]) != name:
        console_notify_set(username=name, telegram_id=None, resolved_for="")
    else:
        console_notify_set(
            username=name,
            telegram_id=current["telegram_id"],
            resolved_for=current["resolved_for"],
        )
    stored = console_notify_get()
    return {
        "notify_telegram": stored["username"],
        "notify_telegram_id": stored["telegram_id"],
    }


def check_notify(username: str) -> dict:
    saved = save_notify(username)
    name = saved["notify_telegram"]
    if not name:
        raise ClientError("NOTIFY_INVALID", "Telegram username is required", 400)
    from .models import User

    user = (
        User.objects.filter(telegram_username__iexact=name)
        .exclude(telegram_id=None)
        .order_by("-id")
        .first()
    )
    if user is None or not user.telegram_id:
        raise ClientError("NOTIFY_UNREACHABLE", "Open the bot and press Start", 400)
    console_notify_set(username=name, telegram_id=int(user.telegram_id), resolved_for=name)
    return {"notify_telegram": name, "notify_telegram_id": int(user.telegram_id)}


def save_wallet(payload: dict | None) -> dict:
    row = Wallet.objects.order_by("id").first() or Wallet()
    if not payload:
        row.set_mnemonic("")
        row.address = ""
        row.save()
        return {"wallet": None}
    version = (payload.get("version") or "").strip()
    address = (payload.get("address") or "").strip()
    mnemonic = " ".join((payload.get("mnemonic") or "").split())
    if version not in UI_TO_STORE or not address:
        raise ClientError("WALLET_INVALID", "Wallet version or address is invalid", 400)
    if mnemonic:
        count = len(mnemonic.split())
        if count < 12 or count > 24:
            raise ClientError("WALLET_INVALID", "Mnemonic is invalid", 400)
        row.set_mnemonic(mnemonic)
    elif not row.mnemonic:
        raise ClientError("WALLET_INVALID", "Mnemonic is required", 400)
    row.wallet_version = UI_TO_STORE[version]
    row.address = address
    row.save()
    return {"wallet": _wallet_public(row)}


def _clean_accounts(items: list) -> list[tuple[str, list[str]]]:
    if len(items) > 2:
        raise ClientError("ACCOUNT_INVALID", "At most two Telegram accounts", 400)
    cleaned: list[tuple[str, list[str]]] = []
    seen_phones: set[str] = set()
    seen_roles: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            raise ClientError("ACCOUNT_INVALID", "Telegram account is invalid", 400)
        phone = (item.get("phone") or "").strip()
        roles = [role for role in (item.get("roles") or []) if role in ROLES]
        if not phone.startswith("+") or not roles:
            raise ClientError("ACCOUNT_INVALID", "Telegram account is invalid", 400)
        if phone in seen_phones or (seen_roles & set(roles)):
            raise ClientError("ACCOUNT_INVALID", "Telegram role is already used", 400)
        seen_phones.add(phone)
        seen_roles.update(roles)
        cleaned.append((phone, roles))
    return cleaned


def _refuse_protected(row: Account | None) -> None:
    if row is not None and _protected(row):
        raise ClientError(
            "ACCOUNT_UNMANAGED",
            "This Telegram account is not managed by the console",
            409,
        )


def apply_accounts(items: list) -> dict:
    cleaned = _clean_accounts(items)
    payment_keys = {_digits(phone) for phone, roles in cleaned if "payment" in roles}
    fragment = [phone for phone, roles in cleaned if "fragment" in roles]
    for row in Account.objects.all():
        if _protected(row) or not row.monitor_enabled:
            continue
        if _digits(row.phone) not in payment_keys:
            row.monitor_enabled = False
            row.save(update_fields=["monitor_enabled", "updated_at"])
    wallet = Wallet.objects.order_by("id").first() or Wallet()
    if fragment:
        phone = fragment[0]
        _refuse_protected(_by_phone(phone))
        if _digits(wallet.fragment_phone) != _digits(phone):
            wallet.fragment_phone = phone
            wallet.save(update_fields=["fragment_phone", "updated_at"])
    elif wallet.pk and (wallet.fragment_phone or "").strip():
        wallet.fragment_phone = ""
        wallet.fragment_authenticated_at = None
        wallet.set_fragment_cookies(None)
        wallet.save()
    for phone, roles in cleaned:
        if "payment" not in roles:
            continue
        row = _by_phone(phone)
        _refuse_protected(row)
        if row is None:
            row = Account(phone=phone)
        else:
            row.phone = phone
        if row.is_authorized:
            row.monitor_enabled = True
        row.save()
    return {"accounts": _console_accounts()}


def remove_account(account_id: str) -> dict:
    token = (account_id or "").strip()
    wallet = Wallet.objects.order_by("id").first()
    row = None
    if token.isdigit():
        row = Account.objects.filter(pk=int(token)).first()
    if row is None and token and token != "fragment":
        row = _by_phone(token)
    if row is not None and _protected(row):
        raise ClientError("ACCOUNT_UNMANAGED", "This Telegram account is not managed by the console", 409)
    cleared = ""
    if row is not None and (row.monitor_enabled or row.ops_payment):
        cleared = _canonical_phone(row.phone) if row.monitor_enabled else ""
        row.monitor_enabled = False
        row.ops_payment = False
        row.save(update_fields=["monitor_enabled", "ops_payment", "updated_at"])
    fragment_phone = (wallet.fragment_phone or "").strip() if wallet else ""
    drop_fragment = token == "fragment" or (
        bool(fragment_phone)
        and (
            (row is not None and _digits(fragment_phone) == _digits(row.phone))
            or (row is None and token not in ("", "fragment") and _digits(fragment_phone) == _digits(token))
        )
    )
    if row is None and not drop_fragment:
        return {"accounts": _console_accounts(), "cleared_phone": ""}
    if drop_fragment and wallet is not None and wallet.pk:
        wallet.fragment_phone = ""
        wallet.fragment_authenticated_at = None
        wallet.set_fragment_cookies(None)
        wallet.save()
    return {"accounts": _console_accounts(), "cleared_phone": cleared}


def _ensure_account(phone: str) -> Account:
    row = _by_phone(phone)
    _refuse_protected(row)
    if row is None:
        row = Account(phone=phone)
        row.save()
    if not row.resolved_api_id() or not row.resolved_api_hash():
        raise ClientError(
            "TELEGRAM_API_MISSING",
            "Telegram API credentials are not set on the server",
            400,
        )
    return row


def _session_bytes(row: Account) -> str:
    base = row.resolved_session_path()
    path = base if base.endswith(".session") else f"{base}.session"
    try:
        with open(path, "rb") as handle:
            return base64.b64encode(handle.read()).decode("ascii")
    except OSError:
        return ""


def _auth_error(exc: Exception) -> ClientError:
    logger.warning("telegram auth failed type=%s", type(exc).__name__)
    from telethon.errors import (
        FloodWaitError,
        PhoneCodeExpiredError,
        PhoneCodeInvalidError,
        PhoneNumberInvalidError,
    )

    if isinstance(exc, PhoneCodeInvalidError):
        return ClientError("CODE_INVALID", "Telegram code was rejected", 400)
    if isinstance(exc, PhoneCodeExpiredError) or (
        isinstance(exc, RuntimeError) and "expired" in str(exc).lower()
    ):
        return ClientError("CODE_EXPIRED", "Telegram code expired", 400)
    if isinstance(exc, PhoneNumberInvalidError):
        return ClientError("PHONE_INVALID", "Telegram rejected the phone number", 400)
    if isinstance(exc, FloodWaitError):
        return ClientError("TELEGRAM_AUTH_FAILED", "Telegram asked to wait", 400)
    return ClientError("TELEGRAM_AUTH_FAILED", "Telegram auth failed", 400)


def _live_authorized(row: Account) -> bool:
    from .telethon_auth import is_session_authorized

    return (
        is_session_authorized(
            api_id=row.resolved_api_id(),
            api_hash=row.resolved_api_hash(),
            session_path=row.resolved_session_path(),
            account_id=row.pk,
        )
        is True
    )


def send_code(phone: str, roles: list[str] | None = None) -> dict:
    from .telethon_auth import send_login_code

    phone = _canonical_phone(phone)
    if not (phone.startswith("+998") and len(_digits(phone)) == 12):
        raise ClientError("PHONE_INVALID", "Telegram rejected the phone number", 400)
    row = _ensure_account(phone)
    selected = [role for role in (roles or []) if role in ROLES]
    if _live_authorized(row):
        _mark_authorized(row, selected)
        return {
            "id": str(row.pk),
            "already_authorized": True,
            "authorized": True,
            "password_required": False,
        }
    try:
        already = send_login_code(
            account_id=row.pk,
            phone=_canonical_phone(row.phone),
            api_id=row.resolved_api_id(),
            api_hash=row.resolved_api_hash(),
            session_path=row.resolved_session_path(),
        )
        if already:
            _mark_authorized(row, selected)
            return {
                "id": str(row.pk),
                "already_authorized": True,
                "authorized": True,
                "password_required": False,
            }
    except ClientError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _auth_error(exc) from exc
    return {"id": str(row.pk), "password_required": False}


def _mark_authorized(row: Account, roles: list[str]) -> None:
    _refuse_protected(row)
    row.is_authorized = True
    row.session_path = row.resolved_session_path()
    if "payment" in roles:
        for other in Account.objects.filter(ops_payment=True):
            if other.pk != row.pk and not _protected(other):
                other.ops_payment = False
                other.monitor_enabled = False
                other.save(update_fields=["ops_payment", "monitor_enabled", "updated_at"])
        for other in Account.objects.filter(monitor_enabled=True):
            if other.pk != row.pk and not _protected(other):
                other.monitor_enabled = False
                other.save(update_fields=["monitor_enabled", "updated_at"])
        row.ops_payment = True
        row.monitor_enabled = True
    row.save()
    if "fragment" in roles:
        _ensure_fragment_login(row)


def confirm_code(phone: str, code: str, roles: list[str]) -> dict:
    from telethon.errors import SessionPasswordNeededError

    from .telethon_auth import confirm_login_code

    phone = _canonical_phone(phone)
    row = _ensure_account(phone)
    selected = [role for role in roles if role in ROLES]
    if _live_authorized(row):
        _mark_authorized(row, selected)
        return _auth_result(row, selected)
    code = _digits(code)
    if not 5 <= len(code) <= 10:
        raise ClientError("CODE_INVALID", "Telegram code was rejected", 400)
    try:
        confirm_login_code(
            account_id=row.pk,
            phone=_canonical_phone(row.phone),
            api_id=row.resolved_api_id(),
            api_hash=row.resolved_api_hash(),
            session_path=row.resolved_session_path(),
            code=code,
        )
    except SessionPasswordNeededError:
        return {"id": str(row.pk), "password_required": True, "authorized": False}
    except ClientError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _auth_error(exc) from exc
    _mark_authorized(row, selected)
    return _auth_result(row, selected)


def confirm_password(phone: str, password: str, roles: list[str]) -> dict:
    from .telethon_auth import confirm_login_password

    phone = _canonical_phone(phone)
    row = _ensure_account(phone)
    selected = [role for role in roles if role in ROLES]
    try:
        confirm_login_password(
            phone=_canonical_phone(row.phone),
            api_id=row.resolved_api_id(),
            api_hash=row.resolved_api_hash(),
            session_path=row.resolved_session_path(),
            password=password,
            account_id=row.pk,
        )
    except ClientError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _auth_error(exc) from exc
    _mark_authorized(row, selected)
    return _auth_result(row, selected)


def _auth_result(row: Account, roles: list[str]) -> dict:
    return {
        "id": str(row.pk),
        "password_required": False,
        "authorized": True,
        "phone": row.phone,
        "roles": roles,
        "session_b64": _session_bytes(row),
        "api_id": row.resolved_api_id(),
        "api_hash": row.resolved_api_hash(),
    }


def _ensure_fragment_login(row: Account) -> None:
    """Start the Fragment Telegram confirmation when this phone is not signed in there."""
    from . import fragment_client

    phone = _canonical_phone(row.phone)
    wallet = Wallet.objects.order_by("id").first()
    if wallet is None:
        fragment_client.authenticate(phone=phone, force=True)
        return
    if _digits(wallet.fragment_phone) != _digits(phone):
        wallet.fragment_phone = phone
        wallet.fragment_authenticated_at = None
        wallet.set_fragment_cookies(None)
        wallet.save()
    elif _fragment_open(wallet, phone):
        return
    fragment_client.authenticate(phone=phone, force=True)


def _lookup_account(phone: str, account_id: str = "") -> tuple[Account | None, str]:
    """Resolve a console account by id. The browser only has a masked phone."""
    wallet = Wallet.objects.order_by("id").first()
    token = (account_id or "").strip()
    row = None
    resolved = ""
    if token.isdigit():
        row = Account.objects.filter(pk=int(token)).first()
        if row is not None and not _protected(row):
            resolved = row.phone
        elif row is not None:
            row = None
    elif token == "fragment" and wallet is not None:
        resolved = (wallet.fragment_phone or "").strip()
        row = _by_phone(resolved) if resolved else None
        if row is not None and _protected(row):
            row = None
    else:
        row = _by_phone(phone)
        if row is not None and _protected(row):
            row = None
        resolved = row.phone if row is not None else phone
    return row, resolved


def _status_payload(row: Account | None, account_id: str) -> dict:
    target = (account_id or "").strip() or (str(row.pk) if row is not None else "fragment")
    for item in _console_accounts():
        if item["id"] == target or (row is not None and item["id"] == str(row.pk)):
            return {
                "id": item["id"],
                "authorized": item["authorized"],
                "fragment_active": item["fragment_active"],
                "payment_active": item["payment_active"],
            }
    raise ClientError("ACCOUNT_NOT_FOUND", "Telegram account was not found", 404)


def check_account(phone: str, account_id: str = "") -> dict:
    from .telethon_auth import is_session_authorized

    row, resolved = _lookup_account(phone, account_id)
    wallet = Wallet.objects.order_by("id").first()
    fragment_phone = (wallet.fragment_phone or "").strip() if wallet else ""
    known = row is not None or bool(fragment_phone and _digits(fragment_phone) == _digits(resolved))
    if not known:
        raise ClientError("ACCOUNT_NOT_FOUND", "Telegram account was not found", 404)
    if row is not None and not row.monitor_enabled:
        live = is_session_authorized(
            api_id=row.resolved_api_id(),
            api_hash=row.resolved_api_hash(),
            session_path=row.resolved_session_path(),
            account_id=row.pk,
        )
        if live is True and not row.is_authorized:
            row.is_authorized = True
            row.save(update_fields=["is_authorized", "updated_at"])
    return _status_payload(row, account_id)


def logout_account(phone: str, account_id: str = "") -> dict:
    from .telethon_auth import logout_session

    row, resolved = _lookup_account(phone, account_id)
    phone = resolved or phone
    wallet = Wallet.objects.order_by("id").first()
    fragment = wallet is not None and _digits(wallet.fragment_phone) == _digits(phone)
    if row is None and not fragment:
        return {"id": (account_id or "").strip() or "fragment", "authorized": False, "cleared_phone": ""}
    cleared = ""
    if row is not None:
        was_running = bool(row.monitor_enabled)
        if was_running:
            cleared = _canonical_phone(row.phone)
            row.monitor_enabled = False
            row.save(update_fields=["monitor_enabled", "updated_at"])
        signed_out = logout_session(
            api_id=row.resolved_api_id(),
            api_hash=row.resolved_api_hash(),
            session_path=row.resolved_session_path(),
            account_id=row.pk,
        )
        if not signed_out:
            if was_running:
                row.monitor_enabled = True
                row.save(update_fields=["monitor_enabled", "updated_at"])
            raise ClientError("LOGOUT_BUSY", "Telegram logout did not finish", 409)
        row.is_authorized = False
        row.monitor_enabled = False
        row.save(update_fields=["is_authorized", "monitor_enabled", "updated_at"])
    return {
        "id": str(row.pk) if row is not None else "fragment",
        "authorized": False,
        "cleared_phone": cleared,
    }


def _require_row(phone: str, account_id: str) -> Account:
    row, _resolved = _lookup_account(phone, account_id)
    if row is None or _protected(row):
        raise ClientError("ACCOUNT_NOT_FOUND", "Telegram account was not found", 404)
    return row


def fragment_login(phone: str, account_id: str = "") -> dict:
    row = _require_row(phone, account_id)
    _ensure_fragment_login(row)
    return _status_payload(row, account_id)


def fragment_check(phone: str, account_id: str = "") -> dict:
    from .fragment_client import probe_fragment_session

    row = _require_row(phone, account_id)
    try:
        probe_fragment_session()
    except Exception:  # noqa: BLE001
        logger.warning("fragment probe failed")
    return _status_payload(row, account_id)


def fragment_logout(phone: str, account_id: str = "") -> dict:
    from .fragment_client import clear_fragment_session

    row = _require_row(phone, account_id)
    wallet = Wallet.objects.order_by("id").first()
    if wallet is not None and _digits(wallet.fragment_phone) == _digits(row.phone):
        clear_fragment_session()
    return _status_payload(row, account_id)


def set_monitor(phone: str, account_id: str = "", *, enabled: bool) -> dict:
    row = _require_row(phone, account_id)
    if enabled and not row.is_authorized:
        raise ClientError("MONITOR_NEEDS_AUTH", "Telegram account is not authorized", 400)
    if enabled:
        for other in Account.objects.filter(monitor_enabled=True):
            if other.pk != row.pk and not _protected(other):
                other.monitor_enabled = False
                other.save(update_fields=["monitor_enabled", "updated_at"])
        row.ops_payment = True
        row.monitor_enabled = True
    else:
        row.monitor_enabled = False
    row.save(update_fields=["ops_payment", "monitor_enabled", "updated_at"])
    return _status_payload(row, account_id)


def export_session(phone: str) -> dict:
    row = _by_phone(phone)
    if row is None or not row.is_authorized or _protected(row):
        return {"session_b64": "", "api_id": "", "api_hash": "", "phone": phone}
    return {
        "phone": row.phone,
        "session_b64": _session_bytes(row),
        "api_id": row.resolved_api_id(),
        "api_hash": row.resolved_api_hash(),
    }


# Partner settings. Everything below reads and writes Partner* rows only:
# never Wallet, PaymentCard, Account, Fragment or the payment monitor.

PARTNER_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")


def get_partner(external_id: str) -> Partner:
    """Lookup only. Partners are created in StarPay admin, never by an ops request."""
    token = (external_id or "").strip()
    if not PARTNER_ID_RE.match(token):
        raise ClientError("PARTNER_REQUIRED", "X-Partner-Id is required", 400)
    partner = Partner.objects.filter(external_id=token).first()
    if partner is None:
        raise ClientError("PARTNER_NOT_FOUND", "Partner is not registered in StarPay", 404)
    return partner


def partner_unavailable() -> None:
    raise ClientError("FEATURE_UNAVAILABLE", "Not available for partners yet", 409)


def _partner_item(manager, item_id: str, code: str):
    token = (item_id or "").strip()
    row = manager.filter(pk=int(token)).first() if token.isdigit() else None
    if row is None:
        raise ClientError(code, "Not found", 404)
    return row


def _partner_cards(partner: Partner) -> list[dict]:
    return [
        {
            "id": str(row.pk),
            "card_number": row.number,
            "holder_first_name": row.first_name,
            "holder_last_name": row.last_name,
            "last4": row.number[-4:],
            "brand": row.brand,
        }
        for row in partner.cards.all()
    ]


def _partner_wallets(partner: Partner) -> list[dict]:
    return [
        {"id": str(row.pk), "version": STORE_TO_UI.get(row.version, ""), "address": row.address}
        for row in partner.wallets.all()
    ]


def _partner_account_public(row: PartnerTelegramAccount) -> dict:
    return {
        "id": str(row.pk),
        "phone": row.masked_phone,
        "roles": list(row.roles),
        "authorized": row.is_authorized,
        "fragment_active": None,
        "payment_active": None,
    }


def _partner_accounts(partner: Partner) -> list[dict]:
    return [_partner_account_public(row) for row in partner.telegram_accounts.all()]


@contextmanager
def _credential_lock():
    """Serialize check-then-save: encrypted values cannot carry a DB unique constraint."""
    with transaction.atomic():
        AppConfigSingleton.objects.select_for_update().get_or_create(singleton_key="default")
        yield


def _wallet_key(address: str) -> str:
    return ton_chain.normalize_address(address) or (address or "").strip()


def partner_settings(partner: Partner) -> dict:
    return {
        "cards": _partner_cards(partner),
        "wallets": _partner_wallets(partner),
        "accounts": _partner_accounts(partner),
        "notify_telegram": partner.notify_telegram,
        "notify_telegram_id": partner.notify_telegram_id,
    }


def partner_add_card(partner: Partner, payload: dict) -> dict:
    number = _digits(payload.get("card_number") or "")
    first = (payload.get("holder_first_name") or "").strip()[:64]
    last = (payload.get("holder_last_name") or "").strip()[:64]
    brand = str(payload.get("brand") or PaymentCard.BRAND_HUMO).strip().lower()
    if len(number) != 16 or len(first) < 2 or len(last) < 2:
        raise ClientError("PAYMENT_INVALID", "Card data is invalid", 400)
    if brand not in {PaymentCard.BRAND_HUMO, PaymentCard.BRAND_UZCARD}:
        raise ClientError("PAYMENT_INVALID", "Card brand is invalid", 400)
    # A partner keeps one payout card. A new number replaces it.
    row = partner.cards.order_by("id").first() or PartnerCard(partner=partner)
    row.number, row.first_name, row.last_name, row.brand = number, first, last, brand
    with _credential_lock():
        core = (_digits(card.number) for card in PaymentCard.objects.all())
        others = (_digits(card.number) for card in PartnerCard.objects.exclude(partner=partner))
        if number in core or number in others:
            raise ClientError("CARD_TAKEN", "This card is already in use", 409)
        row.save()
        partner.cards.exclude(pk=row.pk).delete()
    return {"cards": _partner_cards(partner)}


def partner_remove_card(partner: Partner, item_id: str) -> dict:
    _partner_item(partner.cards, item_id, "CARD_NOT_FOUND").delete()
    return {"cards": _partner_cards(partner)}


def partner_add_wallet(partner: Partner, payload: dict) -> dict:
    version = (payload.get("version") or "").strip()
    address = (payload.get("address") or "").strip()[:128]
    mnemonic = " ".join((payload.get("mnemonic") or "").split())
    if version not in UI_TO_STORE or not address:
        raise ClientError("WALLET_INVALID", "Wallet version or address is invalid", 400)
    if not 12 <= len(mnemonic.split()) <= 24:
        raise ClientError("WALLET_INVALID", "Mnemonic is invalid", 400)
    # The paying wallet comes from the seed, so the address must be one it controls.
    raw = _wallet_key(address)
    if raw not in {_wallet_key(item.address) for item in derive_addresses(mnemonic)}:
        raise ClientError("WALLET_MISMATCH", "Address does not belong to this mnemonic", 400)
    row = partner.wallets.filter(address=address).first() or PartnerWallet(partner=partner, address=address)
    row.version = UI_TO_STORE[version]
    row.set_mnemonic(mnemonic)
    with _credential_lock():
        core = [(item.address, item.mnemonic) for item in Wallet.objects.all()]
        others = [
            (item.address, decrypt_text(item.mnemonic_encrypted) if item.mnemonic_encrypted else "")
            for item in PartnerWallet.objects.exclude(partner=partner)
        ]
        for other_address, other_mnemonic in core + others:
            if (other_address and _wallet_key(other_address) == raw) or other_mnemonic == mnemonic:
                raise ClientError("WALLET_TAKEN", "This wallet is already in use", 409)
        row.save()
    return {"wallets": _partner_wallets(partner)}


def partner_remove_wallet(partner: Partner, item_id: str) -> dict:
    _partner_item(partner.wallets, item_id, "WALLET_NOT_FOUND").delete()
    return {"wallets": _partner_wallets(partner)}


def partner_save_notify(partner: Partner, username: str) -> dict:
    name = normalize_ops_alert_username(username)
    if len(name) > 32:
        raise ClientError("NOTIFY_INVALID", "Telegram username is invalid", 400)
    if name != partner.notify_telegram:
        with _credential_lock():
            core = normalize_ops_alert_username(console_notify_get()["username"])
            taken = Partner.objects.exclude(pk=partner.pk).filter(notify_telegram__iexact=name)
            if name and (name.lower() == core.lower() or taken.exists()):
                raise ClientError("NOTIFY_TAKEN", "This username is already in use", 409)
            partner.notify_telegram = name
            partner.notify_telegram_id = None
            partner.save(update_fields=["notify_telegram", "notify_telegram_id", "updated_at"])
    return {"notify_telegram": partner.notify_telegram, "notify_telegram_id": partner.notify_telegram_id}


def partner_check_notify(partner: Partner, username: str) -> dict:
    from .models import User

    name = partner_save_notify(partner, username)["notify_telegram"]
    if not name:
        raise ClientError("NOTIFY_INVALID", "Telegram username is required", 400)
    user = (
        User.objects.filter(telegram_username__iexact=name)
        .exclude(telegram_id=None)
        .order_by("-id")
        .first()
    )
    if user is None or not user.telegram_id:
        raise ClientError("NOTIFY_UNREACHABLE", "Open the bot and press Start", 400)
    partner.notify_telegram_id = int(user.telegram_id)
    partner.save(update_fields=["notify_telegram_id", "updated_at"])
    return {"notify_telegram": name, "notify_telegram_id": partner.notify_telegram_id}


def _partner_by_phone(partner: Partner, phone: str) -> PartnerTelegramAccount | None:
    target = _digits(phone)
    return next((row for row in partner.telegram_accounts.all() if _digits(row.phone) == target), None)


def _partner_upsert(partner: Partner, phone: str, roles: list[str] | None) -> PartnerTelegramAccount:
    phone = _canonical_phone(phone)
    if not (phone.startswith("+998") and len(_digits(phone)) == 12):
        raise ClientError("PHONE_INVALID", "Telegram rejected the phone number", 400)
    row = _partner_by_phone(partner, phone) or PartnerTelegramAccount(partner=partner)
    row.phone = phone
    selected = [role for role in (roles or []) if role in ROLES]
    if selected:
        row.roles = [role for role in ROLES if role in selected]
    with _credential_lock():
        target = _digits(phone)
        others = PartnerTelegramAccount.objects.exclude(partner=partner)
        if any(_digits(item.phone) == target for item in [*Account.objects.all(), *others]):
            raise ClientError("ACCOUNT_TAKEN", "This Telegram account is already in use", 409)
        row.save()
    return row


def partner_save_accounts(partner: Partner, items: list) -> dict:
    """Upsert only. Removal is explicit, so a partial list never drops accounts."""
    for item in items:
        _partner_upsert(partner, item.get("phone") or "", item.get("roles"))
    return {"accounts": _partner_accounts(partner)}


def partner_remove_account(partner: Partner, item_id: str) -> dict:
    row = _partner_item(partner.telegram_accounts, item_id, "ACCOUNT_NOT_FOUND")
    if row.is_authorized:
        partner_logout(partner, str(row.pk))
    row.delete()
    return {"accounts": _partner_accounts(partner), "cleared_phone": ""}


def _partner_session(row: PartnerTelegramAccount) -> dict:
    """Own session file and negative cache id, so core Account state is never shared."""
    from .telethon_auth import session_dir

    shared = Account()
    api_id, api_hash = shared.resolved_api_id(), shared.resolved_api_hash()
    if not api_id or not api_hash:
        raise ClientError("TELEGRAM_API_MISSING", "Telegram API credentials are not set on the server", 400)
    return {
        "account_id": -row.pk,
        "api_id": api_id,
        "api_hash": api_hash,
        "session_path": os.path.join(session_dir(), f"partner_{row.pk}"),
    }


def _partner_authorized(row: PartnerTelegramAccount) -> dict:
    row.is_authorized = True
    row.save(update_fields=["is_authorized", "updated_at"])
    return {"id": str(row.pk), "authorized": True, "password_required": False}


def partner_send_code(partner: Partner, phone: str, roles: list[str] | None = None) -> dict:
    from .telethon_auth import send_login_code

    row = _partner_upsert(partner, phone, roles)
    session = _partner_session(row)
    try:
        already = send_login_code(phone=row.phone, **session)
    except Exception as exc:  # noqa: BLE001
        raise _auth_error(exc) from exc
    if already:
        return {**_partner_authorized(row), "already_authorized": True}
    return {"id": str(row.pk), "password_required": False}


def partner_confirm_code(partner: Partner, phone: str, code: str, roles: list[str]) -> dict:
    from telethon.errors import SessionPasswordNeededError

    from .telethon_auth import confirm_login_code

    row = _partner_upsert(partner, phone, roles)
    code = _digits(code)
    if not 5 <= len(code) <= 10:
        raise ClientError("CODE_INVALID", "Telegram code was rejected", 400)
    session = _partner_session(row)
    try:
        confirm_login_code(phone=row.phone, code=code, **session)
    except SessionPasswordNeededError:
        return {"id": str(row.pk), "password_required": True, "authorized": False}
    except Exception as exc:  # noqa: BLE001
        raise _auth_error(exc) from exc
    return _partner_authorized(row)


def partner_confirm_password(partner: Partner, phone: str, password: str, roles: list[str]) -> dict:
    from .telethon_auth import confirm_login_password

    row = _partner_upsert(partner, phone, roles)
    session = _partner_session(row)
    try:
        confirm_login_password(phone=row.phone, password=password, **session)
    except Exception as exc:  # noqa: BLE001
        raise _auth_error(exc) from exc
    return _partner_authorized(row)


def partner_check_account(partner: Partner, item_id: str) -> dict:
    from .telethon_auth import is_session_authorized

    row = _partner_item(partner.telegram_accounts, item_id, "ACCOUNT_NOT_FOUND")
    session = _partner_session(row)
    live = is_session_authorized(**session)
    if live is not None and live != row.is_authorized:
        row.is_authorized = live
        row.save(update_fields=["is_authorized", "updated_at"])
    return _partner_account_public(row)


def partner_logout(partner: Partner, item_id: str) -> dict:
    from .telethon_auth import logout_session

    row = _partner_item(partner.telegram_accounts, item_id, "ACCOUNT_NOT_FOUND")
    if not logout_session(**_partner_session(row)):
        raise ClientError("LOGOUT_BUSY", "Telegram logout did not finish", 409)
    row.is_authorized = False
    row.save(update_fields=["is_authorized", "updated_at"])
    return {"id": str(row.pk), "authorized": False, "cleared_phone": ""}
