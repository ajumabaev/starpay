"""Detect display currency from IANA timezone.

Telegram Bot API does not send a timezone. /start therefore creates the user as
UTC + USD. The Mini App later sends the device IANA zone; we upgrade currency
only while it is still that auto-default (never overwrite a manual choice).

Mapping is timezone → country → currency:
  Uzbekistan (Asia/Tashkent, Asia/Samarkand) → UZS
  Russia (IANA RU zones) → RUB
  anything else / unknown / UTC → USD
"""

from __future__ import annotations

# Official IANA zones for UZ (single offset UTC+5, two zone names).
UZ_TIMEZONES = frozenset(
    {
        "Asia/Tashkent",
        "Asia/Samarkand",
    }
)

# IANA zone.tab country=RU (not UA Europe/Simferopol).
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
        "Asia/Khandyga",
        "Asia/Vladivostok",
        "Asia/Ust-Nera",
        "Asia/Sakhalin",
        "Asia/Magadan",
        "Asia/Srednekolymsk",
        "Asia/Kamchatka",
        "Asia/Anadyr",
    }
)

PLACEHOLDER_TIMEZONES = frozenset(
    {
        "",
        "UTC",
        "Etc/UTC",
        "GMT",
        "Etc/GMT",
        "Etc/GMT0",
        "Etc/GMT+0",
        "Etc/GMT-0",
        "Zulu",
        "UCT",
        "Universal",
        "Greenwich",
    }
)


def _norm_tz(name: str | None) -> str:
    return (name or "").strip()


def is_placeholder_timezone(name: str | None) -> bool:
    """True when the zone is missing or a generic UTC/GMT stand-in (bot /start)."""
    tz = _norm_tz(name)
    if not tz:
        return True
    if tz in PLACEHOLDER_TIMEZONES:
        return True
    return tz.startswith("Etc/GMT")


def detect_preferred_currency(*, timezone_name: str | None = None) -> str:
    """Return USD | UZS | RUB from timezone only. Default USD when nothing matches."""
    tz = _norm_tz(timezone_name)
    if tz in UZ_TIMEZONES:
        return "UZS"
    if tz in RU_TIMEZONES:
        return "RUB"
    return "USD"


def auto_currency_upgrade(
    *,
    previous_timezone: str | None,
    previous_currency: str | None,
    new_timezone: str | None,
) -> str | None:
    """First real device timezone may replace UTC-default USD. Manual picks stay.

    Returns the new currency or None when we must not touch preferred_currency.
    """
    if is_placeholder_timezone(new_timezone):
        return None
    if not is_placeholder_timezone(previous_timezone):
        return None
    prev = (_norm_tz(previous_currency) or "USD").upper()
    if prev != "USD":
        return None
    if prev != detect_preferred_currency(timezone_name=previous_timezone):
        return None
    detected = detect_preferred_currency(timezone_name=new_timezone)
    if detected == prev:
        return None
    return detected
