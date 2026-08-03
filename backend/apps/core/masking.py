"""Display masking for secrets shown in Django admin."""

from __future__ import annotations


def mask_phone(value: str | None) -> str:
    raw = (value or "").strip()
    if not raw:
        return ""
    if len(raw) <= 6:
        return "••••••"
    return f"{raw[:3]}••••{raw[-2:]}"


def mask_secret(value: str | None) -> str:
    raw = (value or "").strip()
    if not raw:
        return ""
    if len(raw) <= 4:
        return "••••••••"
    return f"{raw[:2]}••••{raw[-2:]}"


def mask_card_number(value: str | None) -> str:
    digits = "".join(ch for ch in (value or "") if ch.isdigit())
    if not digits:
        return ""
    if len(digits) <= 4:
        return "••••"
    return f"•••• •••• •••• {digits[-4:]}"


def mask_ton_address(value: str | None) -> str:
    raw = (value or "").strip()
    if not raw:
        return ""
    if len(raw) <= 10:
        return "••••••••"
    return f"{raw[:4]}…{raw[-4:]}"
