"""Bot UI strings — en / ru / uz."""

from __future__ import annotations

from typing import Any

SUPPORTED = ("en", "ru", "uz")

MESSAGES: dict[str, dict[str, str]] = {
    "en": {
        "welcome": "Welcome, {first_name} {last_name}!",
        "welcome_first": "Welcome, {first_name}!",
        "welcome_anon": "Welcome!",
        "open_app": "Open App",
        "not_configured": "App URL is not configured.",
    },
    "ru": {
        "welcome": "Добро пожаловать, {first_name} {last_name}!",
        "welcome_first": "Добро пожаловать, {first_name}!",
        "welcome_anon": "Добро пожаловать!",
        "open_app": "Открыть приложение",
        "not_configured": "URL приложения не настроен.",
    },
    "uz": {
        "welcome": "Xush kelibsiz, {first_name} {last_name}!",
        "welcome_first": "Xush kelibsiz, {first_name}!",
        "welcome_anon": "Xush kelibsiz!",
        "open_app": "Ilovani ochish",
        "not_configured": "Ilova manzili sozlanmagan.",
    },
}


def normalize_locale(language_code: str | None) -> str:
    raw = (language_code or "").strip().lower().replace("_", "-")
    if not raw:
        return "en"
    primary = raw.split("-", 1)[0]
    if primary in SUPPORTED:
        return primary
    return "en"


def t(locale: str, key: str, **kwargs: Any) -> str:
    lang = locale if locale in MESSAGES else "en"
    template = MESSAGES[lang].get(key) or MESSAGES["en"][key]
    return template.format(**kwargs) if kwargs else template


def welcome_text(*, locale: str, first_name: str | None, last_name: str | None) -> str:
    first = (first_name or "").strip()
    last = (last_name or "").strip()
    if first and last:
        return t(locale, "welcome", first_name=first, last_name=last)
    if first:
        return t(locale, "welcome_first", first_name=first)
    if last:
        return t(locale, "welcome_first", first_name=last)
    return t(locale, "welcome_anon")
