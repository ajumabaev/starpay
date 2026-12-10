"""Locale helpers for Telegram broadcast messages / preset buttons."""

from __future__ import annotations

from django.conf import settings

SUPPORTED_LOCALES = ("en", "ru", "uz")

# Defaults match bot/i18n.py btn_open_app (keep in sync).
PRESET_OPEN_STARPAY = "open_starpay"

BUTTON_PRESET_CHOICES = [
    (PRESET_OPEN_STARPAY, "Open StarPay"),
]

DEFAULT_BUTTON_LABELS: dict[str, dict[str, str]] = {
    PRESET_OPEN_STARPAY: {
        "en": "📱 Open",
        "ru": "📱 Открыть",
        "uz": "📱 Ochish",
    },
}


def normalize_locale(locale: str | None) -> str:
    raw = (locale or "").strip().lower().replace("_", "-")
    primary = raw.split("-", 1)[0] if raw else ""
    return primary if primary in SUPPORTED_LOCALES else "en"


def webapp_origin() -> str:
    base = (getattr(settings, "WEBAPP_ENTRY_URL", None) or settings.PUBLIC_ORIGIN or "").rstrip("/")
    # Entry defaults to {origin}/shop — strip locale and /shop so page paths are /stars, not /shop/stars.
    strip_tails = (
        "/en/shop",
        "/ru/shop",
        "/uz/shop",
        "/en",
        "/ru",
        "/uz",
        "/shop",
    )
    for tail in strip_tails:
        if base.endswith(tail):
            return base[: -len(tail)].rstrip("/")
    return base.rstrip("/")


def webapp_page_url(locale: str, page_key: str = "home") -> str:
    """Same path rules as bot/main.py WEBAPP_PAGES (locale-less)."""
    _ = locale
    paths = {
        "home": "/shop",
        "stars": "/stars",
        "gifts": "/gifts",
        "orders": "/orders/all",
        "rating": "/rating",
    }
    return f"{webapp_origin()}{paths.get(page_key, '/shop')}"


def pick_locale_text(texts: dict[str, str], locale: str | None) -> str:
    """Prefer user locale, then en, then any non-empty."""
    loc = normalize_locale(locale)
    for key in (loc, "en", "ru", "uz"):
        val = (texts.get(key) or "").strip()
        if val:
            return val
    return ""


def message_texts(message) -> dict[str, str]:
    return {
        "en": (getattr(message, "text_en", None) or "").strip(),
        "ru": (getattr(message, "text_ru", None) or "").strip(),
        "uz": (getattr(message, "text_uz", None) or "").strip(),
    }


def resolve_message_text(message, locale: str | None) -> str:
    return pick_locale_text(message_texts(message), locale)


def button_label_texts(button) -> dict[str, str]:
    return {
        "en": (getattr(button, "label_en", None) or "").strip(),
        "ru": (getattr(button, "label_ru", None) or "").strip(),
        "uz": (getattr(button, "label_uz", None) or "").strip(),
    }


def resolve_button_label(button, locale: str | None) -> str:
    custom = pick_locale_text(button_label_texts(button), locale)
    if custom:
        return custom[:64]
    preset = (getattr(button, "preset", None) or PRESET_OPEN_STARPAY).strip()
    defaults = DEFAULT_BUTTON_LABELS.get(preset) or DEFAULT_BUTTON_LABELS[PRESET_OPEN_STARPAY]
    return pick_locale_text(defaults, locale)[:64]


def rating_reply_markup(
    locale: str | None,
    *,
    url: str | None = None,
    url_labels: dict[str, str] | None = None,
) -> dict | None:
    """Rating web_app button, optional first-row URL (e.g. channel results)."""
    loc = normalize_locale(locale)
    rows: list[list[dict]] = []
    if url and (url or "").strip().lower().startswith("https://"):
        link_labels = url_labels or {
            "en": "📣 Results in channel",
            "ru": "📣 Итоги в канале",
            "uz": "📣 Natijalar kanalda",
        }
        link_text = pick_locale_text(link_labels, loc)
        if link_text:
            rows.append([{"text": link_text[:64], "url": url.strip()}])
    open_labels = DEFAULT_BUTTON_LABELS[PRESET_OPEN_STARPAY]
    open_text = pick_locale_text(open_labels, loc)
    page_url = webapp_page_url(loc, "rating")
    if open_text and (page_url or "").lower().startswith("https://"):
        rows.append([{"text": open_text[:64], "web_app": {"url": page_url}}])
    if not rows:
        return None
    return {"inline_keyboard": rows}


def open_starpay_reply_markup(
    locale: str | None,
    *,
    button_labels: dict[str, str] | None = None,
    page_key: str = "home",
) -> dict | None:
    """Inline web_app open button for transactional bot messages."""
    loc = normalize_locale(locale)
    labels = button_labels or DEFAULT_BUTTON_LABELS[PRESET_OPEN_STARPAY]
    label = pick_locale_text(labels, loc)
    if not label:
        return None
    url = webapp_page_url(loc, page_key)
    if not (url or "").lower().startswith("https://"):
        return None
    return {"inline_keyboard": [[{"text": label, "web_app": {"url": url}}]]}


def resolve_button_cell(button, locale: str | None) -> dict | None:
    """Telegram inline keyboard button dict for a preset."""
    label = resolve_button_label(button, locale)
    if not label:
        return None
    preset = (getattr(button, "preset", None) or PRESET_OPEN_STARPAY).strip()
    if preset == PRESET_OPEN_STARPAY:
        url = webapp_page_url(locale, "home")
        if not (url or "").lower().startswith("https://"):
            raise RuntimeError(
                f"Open StarPay web_app URL must be https:// (WEBAPP_ENTRY_URL / PUBLIC_ORIGIN); got {url!r}"
            )
        return {"text": label, "web_app": {"url": url}}
    return None
