"""Plain decimal display — never scientific notation (e.g. ``0E-18``)."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any


def format_decimal_plain(value: Any, *, max_places: int | None = 8) -> str:
    """Fixed-point string without trailing zeros or scientific notation.

    Postgres/Django ``DecimalField(decimal_places=18)`` zeros often stringify as
    ``0E-18`` via ``Decimal.normalize()`` — bad for admin STARS amounts.
    """
    if value is None or value == "":
        return "—"
    try:
        d = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return str(value)
    if d.is_nan() or d.is_infinite():
        return str(d)
    if d == 0:
        return "0"
    # Always fixed-point (never 'E' notation).
    text = format(d, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
        if max_places is not None and "." in text:
            whole, frac = text.split(".", 1)
            text = whole if not frac[:max_places] else f"{whole}.{frac[:max_places].rstrip('0')}"
            text = text.rstrip(".")
    return text or "0"


def format_stars_amount(value: Any) -> str:
    """Whole-Stars friendly amount for admin (dust rounds toward plain 0)."""
    if value is None or value == "":
        return "—"
    try:
        d = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return str(value)
    if abs(d) < Decimal("0.000001"):
        return "0"
    # Prefer integer Stars when the value is integral.
    if d == d.to_integral_value():
        return format(d.to_integral_value(), "f")
    return format_decimal_plain(d, max_places=4)


def _space_thousands(digits: str) -> str:
    parts: list[str] = []
    while digits:
        parts.append(digits[-3:])
        digits = digits[:-3]
    return " ".join(reversed(parts)) if parts else "0"


def format_uzs_spaced(value: Any, *, max_places: int = 2) -> str:
    """UZS admin input: ``100 000`` / ``100 000.01`` (no trailing ``.00``)."""
    if value is None or value == "":
        return ""
    try:
        d = value if isinstance(value, Decimal) else Decimal(str(value).replace(" ", "").replace(",", "."))
    except (InvalidOperation, ValueError, TypeError):
        return str(value)
    if d.is_nan() or d.is_infinite():
        return str(d)
    negative = d < 0
    d = abs(d)
    quant = Decimal("1").scaleb(-max_places) if max_places > 0 else Decimal("1")
    d = d.quantize(quant)
    text = format(d, "f")
    if "." in text:
        whole, frac = text.split(".", 1)
        frac = frac.rstrip("0")
        spaced = _space_thousands(whole)
        out = f"{spaced}.{frac}" if frac else spaced
    else:
        out = _space_thousands(text)
    return f"-{out}" if negative else out


def parse_uzs_amount(value: Any) -> Decimal | None:
    """Parse spaced / comma amounts into ``Decimal`` (``None`` if empty).

    Accepts leading-dot fractions (``.01``, ``.002``) and thousand spaces.
    """
    if value is None:
        return None
    if isinstance(value, Decimal):
        return value
    text = str(value).strip()
    if not text:
        return None
    cleaned = text.replace("\u00a0", " ").replace(" ", "").replace(",", ".")
    if cleaned.startswith("."):
        cleaned = f"0{cleaned}"
    elif cleaned.startswith("-."):
        cleaned = f"-0{cleaned[1:]}"
    try:
        return Decimal(cleaned)
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"invalid UZS amount: {value!r}") from exc
