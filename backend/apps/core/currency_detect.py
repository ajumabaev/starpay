"""Detect display currency from IANA timezone (create-time only)."""

from __future__ import annotations

RU_TIMEZONES = frozenset(
    {
        "Europe/Moscow",
        "Europe/Samara",
        "Europe/Volgograd",
        "Europe/Kaliningrad",
        "Europe/Saratov",
        "Europe/Ulyanovsk",
        "Europe/Astrakhan",
        "Europe/Kirov",
        "Asia/Yekaterinburg",
        "Asia/Omsk",
        "Asia/Novosibirsk",
        "Asia/Barnaul",
        "Asia/Tomsk",
        "Asia/Novokuznetsk",
        "Asia/Krasnoyarsk",
        "Asia/Irkutsk",
        "Asia/Chita",
        "Asia/Yakutsk",
        "Asia/Vladivostok",
        "Asia/Sakhalin",
        "Asia/Magadan",
        "Asia/Kamchatka",
        "Asia/Anadyr",
    }
)


def detect_preferred_currency(*, timezone_name: str | None = None) -> str:
    """Return USD | UZS | RUB from timezone only. Default USD when nothing matches."""
    tz = (timezone_name or "").strip()

    if tz == "Asia/Tashkent":
        return "UZS"
    if tz in RU_TIMEZONES:
        return "RUB"
    return "USD"
