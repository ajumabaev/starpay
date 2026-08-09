"""Custom Django admin widgets."""

from __future__ import annotations

from django import forms
from django.utils.html import format_html, format_html_join
from django.utils.translation import gettext_lazy as _


_INPUT_CLASS = (
    "border border-base-200 bg-white font-medium min-w-20 placeholder-base-400 "
    "rounded-default shadow-xs text-font-default-light text-sm "
    "focus:outline-2 focus:-outline-offset-2 focus:outline-primary-600 "
    "group-[.errors]:border-red-600 focus:group-[.errors]:outline-red-600 "
    "dark:bg-base-900 dark:border-base-700 dark:text-font-default-dark "
    "dark:group-[.errors]:border-red-500 dark:focus:group-[.errors]:outline-red-500 "
    "dark:scheme-dark disabled:!bg-base-50 dark:disabled:!bg-base-800 "
    "px-3 py-2 w-full"
)

_BTN_CLASS = (
    "border border-base-200 dark:border-base-700 rounded-default shadow-xs "
    "px-3 py-2 text-sm font-medium whitespace-nowrap "
    "bg-white dark:bg-base-900 text-font-default-light dark:text-font-default-dark "
    "hover:bg-base-50 dark:hover:bg-base-800 cursor-pointer"
)

_BTN_DANGER_CLASS = (
    "border border-red-300 dark:border-red-700 rounded-default shadow-xs "
    "px-3 py-2 text-sm font-medium whitespace-nowrap "
    "bg-white dark:bg-base-900 text-red-600 dark:text-red-400 "
    "hover:bg-red-50 dark:hover:bg-red-950/40 cursor-pointer"
)


def _split_collection_ids(value: str | None) -> list[str]:
    if not value:
        return []
    out: list[str] = []
    for line in str(value).splitlines():
        token = (line or "").strip()
        if not token or token.startswith("#"):
            continue
        token = token.split("#", 1)[0].strip()
        if token:
            out.append(token)
    return out


class NftCollectionIdsWidget(forms.Widget):
    """One char input per collectible base gift ID, with add/remove controls."""

    class Media:
        js = ("core/js/admin_nft_collections.js",)
        css = {"all": ("core/css/admin_nft_collections.css",)}

    def value_from_datadict(self, data, files, name):
        items = data.getlist(f"{name}_item")
        cleaned: list[str] = []
        seen: set[str] = set()
        for raw in items:
            token = (raw or "").strip()
            if not token or token in seen:
                continue
            seen.add(token)
            cleaned.append(token)
        return "\n".join(cleaned)

    def format_value(self, value):
        if value is None:
            return []
        if isinstance(value, (list, tuple)):
            return [str(v).strip() for v in value if str(v).strip()]
        return _split_collection_ids(value)

    def render(self, name, value, attrs=None, renderer=None):
        ids = self.format_value(value)
        if not ids:
            ids = [""]

        final_attrs = self.build_attrs(attrs or {})
        widget_id = final_attrs.get("id") or f"id_{name}"
        list_id = f"{widget_id}_list"

        rows = format_html_join(
            "",
            (
                '<div class="nft-coll-row">'
                '<input type="text" name="{}_item" value="{}" class="{}" '
                'inputmode="numeric" autocomplete="off" '
                'placeholder="{}" spellcheck="false">'
                '<button type="button" class="nft-coll-remove {}" '
                'aria-label="{}">{}</button>'
                "</div>"
            ),
            (
                (
                    name,
                    item,
                    _INPUT_CLASS,
                    _("Gift type ID"),
                    _BTN_DANGER_CLASS,
                    _("Remove"),
                    _("Remove"),
                )
                for item in ids
            ),
        )

        return format_html(
            '<div class="nft-coll-widget" id="{}" data-name="{}">'
            '<div class="nft-coll-list" id="{}">{}</div>'
            '<button type="button" class="nft-coll-add {}">{}</button>'
            '<p class="nft-coll-hint help">{}</p>'
            "</div>",
            widget_id,
            name,
            list_id,
            rows,
            _BTN_CLASS,
            _("Add collection ID"),
            _(
                "Telegram collectible base gift type ID (long integer). "
                "Not a TON/Fragment address (EQ… / 0:…)."
            ),
        )


class NftCollectionIdsField(forms.CharField):
    """TextField stand-in that validates each collection ID row."""

    widget = NftCollectionIdsWidget

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("required", False)
        kwargs.setdefault("widget", NftCollectionIdsWidget())
        super().__init__(*args, **kwargs)

    def to_python(self, value):
        if value in self.empty_values:
            return ""
        if isinstance(value, (list, tuple)):
            return "\n".join(str(v).strip() for v in value if str(v).strip())
        return str(value)

    def validate(self, value):
        super().validate(value)
        if not value:
            return

        bad: list[str] = []
        for line in str(value).splitlines():
            token = (line or "").strip()
            if not token or token.startswith("#"):
                continue
            token = token.split("#", 1)[0].strip()
            if not token:
                continue
            if token.startswith("EQ") or token.startswith("0:") or ":" in token:
                bad.append(token)
                continue
            try:
                gid = int(token)
            except ValueError:
                bad.append(token)
                continue
            if gid <= 0:
                bad.append(token)
        if bad:
            raise forms.ValidationError(
                _("Invalid collection ID(s): %(ids)s. Use Telegram base gift type IDs only."),
                code="invalid",
                params={"ids": ", ".join(bad[:8])},
            )

    def clean(self, value):
        value = super().clean(value)
        from .telethon_nft import parse_collectible_gift_ids

        return "\n".join(str(i) for i in parse_collectible_gift_ids(value or ""))
