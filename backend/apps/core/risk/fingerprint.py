"""Client action fingerprints / snapshots for antifraud trail."""

from __future__ import annotations

import hashlib
import logging
import re
from typing import Any
from urllib.parse import unquote

from django.utils import timezone

from ..client_ip import client_ip

logger = logging.getLogger(__name__)

KIND_LOGIN = "login"
KIND_SESSION_START = "session_start"
KIND_CREATE_ORDER = "create_order"
KIND_CHECKOUT = "checkout"
KIND_CREATE_TOPUP = "create_topup"
KIND_CREATE_WITHDRAW = "create_withdraw"
KIND_CREATE_SUBSCRIPTION = "create_subscription"
KIND_NFT_WITHDRAW = "nft_withdraw"
KIND_SETTLE_PAYMENT = "settle_payment"
KIND_FULFILL_START = "fulfill_start"
KIND_WITHDRAW_EXECUTE = "withdraw_execute"

SOURCE_API = "api"
SOURCE_WEBHOOK = "webhook"
SOURCE_WORKER = "worker"
SOURCE_HUMO = "humo"

META_KEY = "client_snapshot"


def _header(request, name: str) -> str:
    if request is None:
        return ""
    meta = getattr(request, "META", {}) or {}
    return str(meta.get(name) or "")[:512]


def normalize_device_attrs(snapshot: dict | None) -> dict[str, str]:
    """Lightweight UA parse — no canvas/audio/WebGL (unstable + privacy)."""
    snap = snapshot or {}
    ua = str(snap.get("user_agent") or "")
    lang = str(snap.get("accept_language") or "")[:128]
    platform = str(snap.get("tg_platform") or "")[:32]
    browser_family = "unknown"
    os_family = "unknown"
    device_type = "unknown"
    ua_l = ua.lower()
    if "telegram" in ua_l:
        browser_family = "telegram"
    elif "chrome" in ua_l:
        browser_family = "chrome"
    elif "safari" in ua_l and "chrome" not in ua_l:
        browser_family = "safari"
    elif "firefox" in ua_l:
        browser_family = "firefox"
    if "android" in ua_l:
        os_family = "android"
        device_type = "mobile"
    elif "iphone" in ua_l or "ipad" in ua_l or "ios" in ua_l:
        os_family = "ios"
        device_type = "mobile"
    elif "windows" in ua_l:
        os_family = "windows"
        device_type = "desktop"
    elif "mac os" in ua_l or "macintosh" in ua_l:
        os_family = "macos"
        device_type = "desktop"
    elif "linux" in ua_l:
        os_family = "linux"
        device_type = "desktop"
    if platform in {"ios", "android", "tdesktop", "macos", "windows", "linux"}:
        # Telegram WebApp platform is more reliable than UA when present.
        if platform in {"ios", "android"}:
            os_family = platform
            device_type = "mobile"
        elif platform in {"tdesktop", "macos", "windows", "linux"}:
            device_type = "desktop"
            if platform != "tdesktop":
                os_family = platform
    primary_lang = ""
    if lang:
        primary_lang = re.split(r"[,;]", lang, maxsplit=1)[0].strip()[:16]
    return {
        "browser_family": browser_family,
        "os_family": os_family,
        "device_type": device_type,
        "language": primary_lang,
        "platform": platform or os_family,
    }


def fingerprint_hash(snapshot: dict | None) -> str:
    """Stable short hash from device_id + platform + UA family (not raw UA)."""
    snap = snapshot or {}
    attrs = normalize_device_attrs(snap)
    raw = "|".join(
        [
            str(snap.get("device_id") or ""),
            attrs.get("platform") or "",
            attrs.get("browser_family") or "",
            attrs.get("os_family") or "",
        ]
    )
    if not raw.strip("|"):
        return ""
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def relationship_counts(*, device_id: str = "", client_ip: str = "") -> dict[str, int]:
    """How many accounts share this device/IP recently — relationship signal only."""
    from datetime import timedelta

    from ..models import ActionSnapshot

    out = {"device_user_count": 0, "ip_user_count": 0}
    since = timezone.now() - timedelta(days=90)
    try:
        if device_id:
            out["device_user_count"] = (
                ActionSnapshot.objects.filter(device_id=device_id, captured_at__gte=since)
                .values("user_id")
                .distinct()
                .count()
            )
        if client_ip:
            out["ip_user_count"] = (
                ActionSnapshot.objects.filter(client_ip=client_ip, captured_at__gte=since)
                .values("user_id")
                .distinct()
                .count()
            )
    except Exception:  # noqa: BLE001
        logger.exception("relationship_counts_failed")
    return out


def _cloudflare_location(request) -> str:
    """Same source as StoreBox: Cloudflare CF-IPCity and CF-IPCountry."""
    meta = getattr(request, "META", None) or {}
    city = unquote(str(meta.get("HTTP_CF_IPCITY") or "")).replace("+", " ").strip()
    country = str(meta.get("HTTP_CF_IPCOUNTRY") or "").strip().upper()
    if country in {"XX", "T1"}:
        country = ""
    if city and country:
        return f"{city}, {country}"[:128]
    return (country or city)[:128]


def capture_from_request(request, *, user=None, kind: str = "", extra: dict | None = None) -> dict:
    """Build a safe fingerprint dict from a live Django request."""
    ip = ""
    try:
        if request is not None:
            ip = (client_ip(request) or "")[:64]
    except Exception:  # noqa: BLE001
        logger.exception("fingerprint_client_ip_failed")

    device_id = _header(request, "HTTP_X_DEVICE_ID")[:64]
    session_id = _header(request, "HTTP_X_SESSION_ID")[:64]
    tg_platform = _header(request, "HTTP_X_TG_PLATFORM")[:32]
    tg_version = _header(request, "HTTP_X_TG_VERSION")[:32]
    ua = _header(request, "HTTP_USER_AGENT")[:512]
    accept_language = _header(request, "HTTP_ACCEPT_LANGUAGE")[:128]
    location = _cloudflare_location(request)

    snap: dict[str, Any] = {
        "kind": kind or "",
        "client_ip": ip,
        "user_agent": ua,
        "accept_language": accept_language,
        "device_id": device_id,
        "session_id": session_id,
        "tg_platform": tg_platform,
        "tg_version": tg_version,
        "location": location,
        "captured_at": timezone.now().isoformat(),
        "source": SOURCE_API,
    }
    snap.update(normalize_device_attrs(snap))
    fh = fingerprint_hash(snap)
    if fh:
        snap["fingerprint_hash"] = fh
    if user is not None:
        snap["telegram_id"] = getattr(user, "telegram_id", None)
        snap["user_id"] = getattr(user, "id", None)
    if extra:
        for k, v in extra.items():
            if v is None or v == "":
                continue
            snap[str(k)[:64]] = v if not isinstance(v, (dict, list)) else v
    return {k: v for k, v in snap.items() if v not in (None, "")}


def capture_from_stored(meta_or_snapshot: dict | None) -> dict:
    """Reuse a previously stored client_snapshot (webhook/worker path)."""
    raw = meta_or_snapshot if isinstance(meta_or_snapshot, dict) else {}
    nested = raw.get(META_KEY) if META_KEY in raw else raw
    if not isinstance(nested, dict):
        nested = {}
    out = {
        "client_ip": str(nested.get("client_ip") or nested.get("ip") or "")[:64],
        "user_agent": str(nested.get("user_agent") or "")[:512],
        "accept_language": str(nested.get("accept_language") or "")[:128],
        "device_id": str(nested.get("device_id") or "")[:64],
        "session_id": str(nested.get("session_id") or "")[:64],
        "tg_platform": str(nested.get("tg_platform") or "")[:32],
        "tg_version": str(nested.get("tg_version") or "")[:32],
        "location": str(nested.get("location") or "")[:128],
        "telegram_id": nested.get("telegram_id"),
        "user_id": nested.get("user_id"),
        "captured_at": nested.get("captured_at") or timezone.now().isoformat(),
        "source": nested.get("source") or SOURCE_WORKER,
        "kind": nested.get("kind") or "",
    }
    out.update(normalize_device_attrs(out))
    fh = str(nested.get("fingerprint_hash") or "")[:32] or fingerprint_hash(out)
    if fh:
        out["fingerprint_hash"] = fh
    return {k: v for k, v in out.items() if v not in (None, "")}


def attach_to_metadata(obj, snapshot: dict | None) -> dict:
    """Merge snapshot into obj.metadata['client_snapshot'] and save if model-like."""
    snap = dict(snapshot or {})
    if not snap:
        return {}
    meta = obj.metadata if isinstance(getattr(obj, "metadata", None), dict) else {}
    meta = dict(meta)
    prev = meta.get(META_KEY) if isinstance(meta.get(META_KEY), dict) else {}
    merged = {**prev, **snap}
    meta[META_KEY] = merged
    if hasattr(obj, "metadata"):
        obj.metadata = meta
        if getattr(obj, "pk", None):
            try:
                obj.save(update_fields=["metadata", "updated_at"] if hasattr(obj, "updated_at") else ["metadata"])
            except Exception:  # noqa: BLE001
                try:
                    obj.save(update_fields=["metadata"])
                except Exception:  # noqa: BLE001
                    logger.exception("attach_snapshot_save_failed")
    return merged


def subject_ref(obj) -> tuple[str, str]:
    if obj is None:
        return "", ""
    name = obj.__class__.__name__
    mapping = {
        "BuyOrder": "order",
        "Payment": "payment",
        "CryptoOperation": "crypto_operation",
        "SubscriptionOrder": "subscription_order",
        "UserNft": "user_nft",
    }
    st = mapping.get(name, name.lower())
    sid = str(getattr(obj, "pk", "") or getattr(obj, "id", "") or "")
    return st, sid


def persist_action_snapshot(
    *,
    user,
    kind: str,
    snapshot: dict | None,
    subject=None,
    payment_provider: str = "",
    provider_ref: str = "",
    card_id: str | int | None = None,
    source: str = "",
) -> dict:
    """Persist ActionSnapshot row and return the fingerprint dict used."""
    from ..models import ActionSnapshot

    snap = dict(snapshot or {})
    if not snap and subject is not None:
        meta = getattr(subject, "metadata", None)
        if isinstance(meta, dict):
            snap = capture_from_stored(meta)

    st, sid = subject_ref(subject)
    src = (source or snap.get("source") or SOURCE_API)[:16]

    try:
        ActionSnapshot.objects.create(
            user=user,
            kind=(kind or snap.get("kind") or "")[:32],
            subject_type=st[:32],
            subject_id=sid[:64],
            client_ip=str(snap.get("client_ip") or "")[:64],
            user_agent=str(snap.get("user_agent") or "")[:512],
            accept_language=str(snap.get("accept_language") or "")[:128],
            device_id=str(snap.get("device_id") or "")[:64],
            session_id=str(snap.get("session_id") or "")[:64],
            tg_platform=str(snap.get("tg_platform") or "")[:32],
            tg_version=str(snap.get("tg_version") or "")[:32],
            telegram_id=snap.get("telegram_id"),
            auth_date=str(snap.get("auth_date") or "")[:32],
            payment_provider=(payment_provider or str(snap.get("payment_provider") or ""))[:32],
            provider_ref=(provider_ref or str(snap.get("provider_ref") or ""))[:128],
            card_id=str(card_id if card_id is not None else snap.get("card_id") or "")[:64],
            raw={k: v for k, v in snap.items() if k not in {"user_agent"} or True},
            source=src,
        )
    except Exception:  # noqa: BLE001
        logger.exception("persist_action_snapshot_failed kind=%s user=%s", kind, getattr(user, "id", None))

    return snap


def merge_payment_fingerprint(payment, metadata: dict | None = None) -> dict:
    """Provider fields + stored client snapshot for settle assessments."""
    fp: dict[str, Any] = {}
    meta = dict(metadata or {})
    if payment is not None:
        pmeta = payment.metadata if isinstance(payment.metadata, dict) else {}
        meta = {**pmeta, **meta}
        fp["provider"] = payment.provider or ""
        fp["provider_ref"] = (payment.provider_ref or "")[:128]
        fp["payment_id"] = str(payment.id)
        if getattr(payment, "card_id", None):
            fp["card_id"] = str(payment.card_id)
    stored = capture_from_stored(meta)
    fp.update(stored)
    for key in ("ip", "client_ip", "user_agent", "card_id", "device_id"):
        if meta.get(key) and key not in fp:
            fp[key] = str(meta[key])[:256]
    return {k: v for k, v in fp.items() if v not in (None, "")}


def latest_device_and_ip(user_id: int) -> tuple[str, str]:
    """Most recent non-empty device_id and client_ip for a user."""
    from ..models import ActionSnapshot

    device = ""
    ip = ""
    qs = ActionSnapshot.objects.filter(user_id=user_id).order_by("-captured_at")[:20]
    for row in qs:
        if not device and row.device_id:
            device = row.device_id
        if not ip and row.client_ip:
            ip = row.client_ip
        if device and ip:
            break
    return device, ip


def fingerprint_signals(user, snapshot: dict | None) -> dict:
    """Extra scoring flags from device/IP change, payment method novelty, failures."""
    from datetime import timedelta

    from django.db.models import Q

    from ..models import Payment

    snap = snapshot or {}
    device = str(snap.get("device_id") or "")
    ip = str(snap.get("client_ip") or "")
    flags: dict[str, Any] = dict(snap)
    if not user or not getattr(user, "id", None):
        return flags
    prev_device, prev_ip = latest_device_and_ip(user.id)
    # Skip first-ever snapshot (no previous).
    if prev_device and device and prev_device != device:
        flags["unusual_device"] = True
    if prev_ip and ip and prev_ip != ip:
        flags["new_ip"] = True
        flags["unusual_device"] = flags.get("unusual_device") or False

    card_id = str(snap.get("card_id") or "")
    provider = str(snap.get("provider") or snap.get("payment_provider") or "")
    if card_id or provider:
        prior_q = Payment.objects.filter(status=Payment.STATUS_SUCCEEDED).filter(
            Q(order__user_id=user.id)
            | Q(crypto_operation__user_id=user.id)
            | Q(subscription_order__user_id=user.id)
        )
        if card_id:
            seen = prior_q.filter(card_id=card_id).exists()
            if not seen:
                flags["new_payment_method"] = True
        elif provider:
            seen = prior_q.filter(provider=provider).exists()
            if not seen:
                flags["new_payment_method"] = True

    # Recent failed / cancelled / expired payments in a short window.
    since = timezone.now() - timedelta(hours=6)
    failed = (
        Payment.objects.filter(
            status__in=[
                Payment.STATUS_FAILED,
                Payment.STATUS_EXPIRED,
                Payment.STATUS_CANCELLED,
            ],
            created_at__gte=since,
        )
        .filter(
            Q(order__user_id=user.id)
            | Q(crypto_operation__user_id=user.id)
            | Q(subscription_order__user_id=user.id)
        )
        .count()
    )
    if failed >= 3:
        flags["failed_attempts"] = failed

    rel = relationship_counts(device_id=device, client_ip=ip)
    flags["device_user_count"] = rel.get("device_user_count") or 0
    flags["ip_user_count"] = rel.get("ip_user_count") or 0
    # Soft relationship flags — Decision Engine can use later; not auto-ban.
    if flags["device_user_count"] >= 4:
        flags["shared_device"] = True
    if flags["ip_user_count"] >= 8:
        flags["shared_ip"] = True

    return flags
