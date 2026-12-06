"""Uzbekistan admin phone helpers: ``+998`` + national ``XX XXX XX XX``."""

from __future__ import annotations

from typing import Any

UZ_COUNTRY_CODE = "998"
UZ_NATIONAL_LEN = 9


def digits_only(value: Any) -> str:
    return "".join(ch for ch in str(value or "") if ch.isdigit())


def national_digits(value: Any) -> str:
    """Return up to 9 national digits (strip ``998`` / leading ``8`` if present)."""
    digits = digits_only(value)
    if digits.startswith(UZ_COUNTRY_CODE):
        digits = digits[len(UZ_COUNTRY_CODE) :]
    elif len(digits) == 10 and digits.startswith("8"):
        digits = digits[1:]
    return digits[:UZ_NATIONAL_LEN]


def format_uz_phone_national(value: Any) -> str:
    """``901234567`` → ``90 123 45 67`` (partial OK while typing)."""
    digits = national_digits(value)
    if not digits:
        return ""
    parts: list[str] = []
    if len(digits) <= 2:
        return digits
    parts.append(digits[:2])
    rest = digits[2:]
    if rest:
        parts.append(rest[:3])
        rest = rest[3:]
    if rest:
        parts.append(rest[:2])
        rest = rest[2:]
    if rest:
        parts.append(rest[:2])
    return " ".join(parts)


def to_e164_uz(value: Any) -> str:
    """Normalize to ``+998XXXXXXXXX`` or ``""`` when empty.

    Raises ``ValueError`` when digits are present but not exactly 9 national digits.
    """
    text = str(value or "").strip()
    if not text:
        return ""
    digits = national_digits(text)
    if not digits:
        return ""
    if len(digits) != UZ_NATIONAL_LEN:
        raise ValueError("invalid uz phone")
    return f"+{UZ_COUNTRY_CODE}{digits}"
