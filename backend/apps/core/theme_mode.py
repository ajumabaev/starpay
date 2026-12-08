"""User UI theme preference (Mini App)."""

from __future__ import annotations

THEME_SYSTEM = "system"
THEME_LIGHT = "light"
THEME_DARK = "dark"

THEME_MODES = frozenset({THEME_SYSTEM, THEME_LIGHT, THEME_DARK})


def normalize_theme_mode(raw: str | None) -> str:
    mode = (raw or "").strip().lower()
    if mode in THEME_MODES:
        return mode
    return THEME_SYSTEM