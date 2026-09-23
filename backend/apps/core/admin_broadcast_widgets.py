"""Locale tab widgets for broadcast admin (en / ru / uz), nikovella-style."""

from __future__ import annotations

import json

from django import forms
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.utils.translation import gettext_lazy as _

BROADCAST_LOCALES: tuple[tuple[str, str], ...] = (
    ("en", "English"),
    ("ru", "Русский"),
    ("uz", "Oʻzbekcha"),
)
BASE_LANG = "en"


class LocaleTabsWidget(forms.Widget):
    """Fixed en/ru/uz tabs; value is dict[str, str]."""

    def __init__(self, attrs=None, *, textarea: bool = True, rows: int = 6, maxlength: int = 0):
        super().__init__(attrs)
        self.textarea = textarea
        self.rows = rows
        self.maxlength = maxlength

    @property
    def media(self):
        return forms.Media(
            js=("core/js/admin_locale_tabs.js",),
            css={"all": ("core/css/admin_locale_tabs.css",)},
        )

    def value_from_datadict(self, data, files, name):
        out: dict[str, str] = {}
        for code, _label in BROADCAST_LOCALES:
            out[code] = (data.get(f"{name}_{code}") or "").strip()
        return out

    def format_value(self, value):
        out = {code: "" for code, _ in BROADCAST_LOCALES}
        if isinstance(value, dict):
            for code, _ in BROADCAST_LOCALES:
                out[code] = (value.get(code) or "").strip()
        elif isinstance(value, str) and value.strip():
            out[BASE_LANG] = value.strip()
        return out

    def render(self, name, value, attrs=None, renderer=None):
        value = self.format_value(value)
        tabs = []
        panels = []
        for i, (code, label) in enumerate(BROADCAST_LOCALES):
            active = " is-active" if i == 0 else ""
            hidden = "" if i == 0 else " hidden"
            tab_id = f"id_{name}_tab_{code}"
            panel_id = f"id_{name}_panel_{code}"
            field_id = f"id_{name}_{code}"
            input_name = f"{name}_{code}"
            val = value.get(code, "")
            tabs.append(
                format_html(
                    '<button type="button" class="sp-locale-tab{}" id="{}" data-panel="{}" '
                    'role="tab" aria-selected="{}">{}</button>',
                    active,
                    tab_id,
                    panel_id,
                    "true" if i == 0 else "false",
                    label,
                )
            )
            if self.textarea:
                control = format_html(
                    '<textarea name="{}" id="{}" rows="{}" class="sp-locale-input vLargeTextField">{}</textarea>',
                    input_name,
                    field_id,
                    self.rows,
                    val,
                )
            else:
                attrs_extra = {}
                if self.maxlength:
                    attrs_extra["maxlength"] = str(self.maxlength)
                control = format_html(
                    '<input type="text" name="{}" id="{}" value="{}" '
                    'class="sp-locale-input vTextField" autocomplete="off"{}>',
                    input_name,
                    field_id,
                    val,
                    mark_safe(
                        "".join(f' {k}="{v}"' for k, v in attrs_extra.items())
                    ),
                )
            panels.append(
                format_html(
                    '<div class="sp-locale-panel{}" id="{}" role="tabpanel"{}>{}</div>',
                    active,
                    panel_id,
                    mark_safe(hidden),
                    control,
                )
            )
        meta = json.dumps({"name": name})
        return format_html(
            '<div class="sp-locale-tabs" data-sp-locale-tabs="1">'
            '<div class="sp-locale-tablist" role="tablist">{}</div>'
            '<div class="sp-locale-panels">{}</div>'
            '<script type="application/json" class="sp-locale-tabs-data">{}</script>'
            "</div>",
            mark_safe("".join(str(t) for t in tabs)),
            mark_safe("".join(str(p) for p in panels)),
            mark_safe(meta),
        )


class LocaleTabsField(forms.Field):
    def __init__(self, *, textarea: bool = True, rows: int = 6, maxlength: int = 0, **kwargs):
        kwargs.setdefault("required", False)
        kwargs["widget"] = LocaleTabsWidget(textarea=textarea, rows=rows, maxlength=maxlength)
        super().__init__(**kwargs)

    def clean(self, value):
        value = value or {}
        if not isinstance(value, dict):
            raise forms.ValidationError(_("Invalid locale payload."))
        cleaned = {code: (value.get(code) or "").strip() for code, _ in BROADCAST_LOCALES}
        if self.required and not cleaned.get(BASE_LANG):
            raise forms.ValidationError(_("English text is required."))
        return cleaned
