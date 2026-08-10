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
