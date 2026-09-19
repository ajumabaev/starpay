"""Immutable feature context for RiskAssessment — freeze-what-we-saw-at-decision-time."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from django.utils import timezone

from .constants import ENGINE_VERSION, POLICY_VERSION
from .fingerprint import fingerprint_hash, normalize_device_attrs, relationship_counts


def _dec(v: Any) -> str:
    try:
        return str(Decimal(str(v or 0)))
    except Exception:  # noqa: BLE001
        return "0"


def build_context_snapshot(
    *,
    user,
    profile,
    kind: str,
    amount_uzs: Decimal | None,
    amount_stars: Decimal | None,
    fingerprint: dict | None,
    features: dict[str, Any] | None,
    assessments: list | None,
    payment=None,
    order=None,
    crypto_operation=None,
    reason_codes: tuple[str, ...] | list[str] | None = None,
    limit_stage: str = "",
    arm_account_hold: bool = False,
    decision: str = "",
) -> dict[str, Any]:
    """Compact immutable layers for audit — only signals used in decisions."""
    snap = dict(fingerprint or {})
    feat = features or {}
    vel = feat.get("velocity") if isinstance(feat.get("velocity"), dict) else {}
    device_attrs = normalize_device_attrs(snap)
    rel = relationship_counts(
        device_id=str(snap.get("device_id") or ""),
        client_ip=str(snap.get("client_ip") or ""),
    )

    account_age_s = 0
    created = getattr(user, "date_joined", None)
    if created:
        account_age_s = max(0, int((timezone.now() - created).total_seconds()))

    modules: dict[str, Any] = {}
    for a in assessments or []:
        if hasattr(a, "to_factor"):
            f = a.to_factor()
        elif isinstance(a, dict):
            f = a
        else:
            continue
        modules[str(f.get("module") or "")] = {
            "score": f.get("score"),
            "level": f.get("level"),
            "reasons": list(f.get("reasons") or [])[:8],
        }

    payment_block: dict[str, Any] = {}
    if payment is not None:
        payment_block = {
            "provider": str(getattr(payment, "provider", "") or "")[:32],
            "provider_ref": str(getattr(payment, "provider_ref", "") or "")[:64],
            "status": str(getattr(payment, "status", "") or "")[:32],
            "amount": _dec(getattr(payment, "amount_fiat", None)),
            "currency": str(getattr(payment, "fiat_currency", "") or "")[:8],
            "card_id": str(getattr(payment, "card_id", "") or "")[:64],
        }

    tx: dict[str, Any] = {
        "kind": kind,
        "amount_uzs": _dec(amount_uzs) if amount_uzs is not None else None,
        "amount_stars": _dec(amount_stars) if amount_stars is not None else None,
    }
    if order is not None:
        tx["order_id"] = str(getattr(order, "id", "") or "")
        tx["order_number"] = getattr(order, "number", None)
        tx["recipient"] = str(getattr(order, "recipient", "") or "")[:64]
    if crypto_operation is not None:
        tx["op_id"] = str(getattr(crypto_operation, "id", "") or "")
        tx["op_type"] = str(getattr(crypto_operation, "op_type", "") or "")[:32]
        tx["destination"] = str(
            getattr(crypto_operation, "destination_address", None)
            or getattr(crypto_operation, "to_address", None)
            or ""
        )[:64]

    return {
        "engine_version": ENGINE_VERSION,
        "policy_version": POLICY_VERSION,
        "captured_at": timezone.now().isoformat(),
        "decision": decision,
        "reason_codes": list(reason_codes or ()),
        "limit_stage": limit_stage or "",
        "arm_account_hold": bool(arm_account_hold),
        "device": {
            **device_attrs,
            "fingerprint_hash": fingerprint_hash(snap),
            "device_id": str(snap.get("device_id") or "")[:64],
            "session_id": str(snap.get("session_id") or "")[:64],
            "tg_platform": str(snap.get("tg_platform") or "")[:32],
            "tg_version": str(snap.get("tg_version") or "")[:32],
            "unusual_device": bool(snap.get("unusual_device")),
            "new_ip": bool(snap.get("new_ip")),
        },
        "network": {
            "client_ip": str(snap.get("client_ip") or "")[:64],
            "new_ip": bool(snap.get("new_ip")),
            # Geo/VPN enrichment is optional later — do not invent fields.
        },
        "payment": {
            **payment_block,
            "new_payment_method": bool(snap.get("new_payment_method")),
            "failed_attempts_6h": snap.get("failed_attempts"),
        },
        "account": {
            "user_id": getattr(user, "id", None),
            "telegram_id": getattr(user, "telegram_id", None),
            "account_age_seconds": account_age_s,
            "is_blocked": bool(getattr(user, "is_blocked", False)),
            "successful_settles": int(feat.get("successful_settles") or getattr(profile, "successful_money_settles", 0) or 0),
            "risk_score": int(getattr(profile, "risk_score", 0) or 0),
            "risk_level": str(getattr(profile, "risk_level", "") or ""),
            "risk_hold_active": bool(getattr(profile, "risk_hold_active", False)),
            "rehab_required": bool(getattr(profile, "rehab_required", False)),
            "limit_bonus_bp": int(getattr(profile, "limit_bonus_bp", 10000) or 10000),
            "limit_penalty_bp": int(getattr(profile, "limit_penalty_bp", 10000) or 10000),
        },
        "velocity": {
            "payments_5m": vel.get("payments_5m"),
            "payments_1h": vel.get("payments_1h"),
            "payments_24h": vel.get("payments_24h"),
            "large_payments_5m": vel.get("large_payments_5m"),
            "large_payments_1h": vel.get("large_payments_1h"),
            "amount_uzs_5m": vel.get("amount_uzs_5m"),
            "amount_uzs_1h": vel.get("amount_uzs_1h"),
            "amount_uzs_24h": vel.get("amount_uzs_24h"),
            "large_amount_uzs_1h": vel.get("large_amount_uzs_1h"),
            "orders_24h": vel.get("orders_24h"),
            "large_orders_24h": vel.get("large_orders_24h"),
            "withdraws_24h": vel.get("withdraws_24h"),
            "large_withdraws_24h": vel.get("large_withdraws_24h"),
            "daily_volume_uzs_live": feat.get("daily_volume_uzs_live"),
            "daily_withdraw_stars": feat.get("daily_withdraw_stars"),
        },
        "transaction": tx,
        "relationship": rel,
        "risk_modules": modules,
    }
