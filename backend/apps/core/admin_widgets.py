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


def _normalize_volume_tiers(value) -> list[dict[str, float | int]]:
    """Coerce widget / JSON / list into [{min_qty, percent}, ...]."""
    from .services import parse_volume_discount_tiers

    tiers = parse_volume_discount_tiers(value)
    return [{"min_qty": int(min_qty), "percent": float(percent)} for min_qty, percent in tiers]


_PREMIUM_MONTHS = (3, 6, 12)


class StarsVolumeMaxWidget(forms.NumberInput):
    """Single max %% input + live preview of auto-spread package tiers."""

    class Media:
        js = ("core/js/admin_volume_discounts.js",)
        css = {"all": ("core/css/admin_volume_discounts.css",)}

    def __init__(self, attrs=None, *, package_quantities: list[int] | None = None, hint: str = ""):
        default_attrs = {
            "min": "0",
            "max": "50",
            "step": "0.5",
            "inputmode": "decimal",
            "class": _INPUT_CLASS,
        }
        if attrs:
            default_attrs.update(attrs)
        super().__init__(attrs=default_attrs)
        self.package_quantities = [int(q) for q in (package_quantities or []) if int(q) > 0]
        self.hint = hint

    def render(self, name, value, attrs=None, renderer=None):
        from decimal import Decimal

        from .services import build_auto_stars_volume_tiers

        final_attrs = self.build_attrs(attrs or {}, {"name": name})
        widget_id = final_attrs.get("id") or f"id_{name}"
        final_attrs["id"] = widget_id
        try:
            max_pct = Decimal(str(value if value not in (None, "") else "0"))
        except (ArithmeticError, ValueError, TypeError):
            max_pct = Decimal("0")
        from django.templatetags.static import static

        tiers = build_auto_stars_volume_tiers(max_pct, quantities=self.package_quantities)
        packages_csv = ",".join(str(q) for q in self.package_quantities)
        star_src = static("core/img/telegram-star.svg")
        star_img = format_html(
            '<img class="vol-disc-preview-star" src="{}" alt="" width="14" height="14" '
            'loading="lazy" />',
            star_src,
        )

        input_html = super().render(name, value, final_attrs, renderer)
        if tiers:
            preview_rows = format_html_join(
                "",
                '<li><span class="vol-disc-preview-qty">{}{}</span>'
                '<span class="vol-disc-preview-pct">−{}%</span></li>',
                ((qty, star_img, f"{percent:g}") for qty, percent in tiers),
            )
        else:
            preview_rows = format_html(
                '<li class="vol-disc-preview-empty">{}</li>',
                _("No volume discount (max is 0)."),
            )

        hint_html = (
            format_html('<p class="vol-disc-hint help">{}</p>', self.hint) if self.hint else ""
        )
        return format_html(
            '<div class="vol-disc-max-widget" data-packages="{}" data-input-id="{}" '
            'data-star-src="{}">'
            '<div class="vol-disc-max-input">{}</div>'
            "{}"
            '<ul class="vol-disc-preview" aria-live="polite">{}</ul>'
            "</div>",
            packages_csv,
            widget_id,
            star_src,
            input_html,
            hint_html,
            preview_rows,
        )


class PremiumMonthsVolumeWidget(forms.Widget):
    """Fixed 3 / 6 / 12 month discount %% inputs (no free-form tiers)."""

    class Media:
        css = {"all": ("core/css/admin_volume_discounts.css",)}

    def __init__(self, attrs=None, *, hint: str = ""):
        super().__init__(attrs)
        self.hint = hint

    def value_from_datadict(self, data, files, name):
        rows: list[dict[str, float | int]] = []
        for months in _PREMIUM_MONTHS:
            raw = (data.get(f"{name}_{months}") or "").strip()
            if raw == "":
                continue
            try:
                percent = float(raw.replace(",", "."))
            except (TypeError, ValueError):
                continue
            percent = max(0.0, min(percent, 50.0))
            rows.append({"min_qty": months, "percent": percent})
        rows.sort(key=lambda r: int(r["min_qty"]))
        return rows

    def format_value(self, value):
        by_months = {3: 0.0, 6: 0.0, 12: 0.0}
        for row in _normalize_volume_tiers(value):
            m = int(row["min_qty"])
            if m in by_months:
                by_months[m] = float(row["percent"])
        return by_months

    def render(self, name, value, attrs=None, renderer=None):
        by_months = self.format_value(value)
        final_attrs = self.build_attrs(attrs or {})
        widget_id = final_attrs.get("id") or f"id_{name}"

        labels = {
            3: _("3 months"),
            6: _("6 months"),
            12: _("12 months"),
        }
        rows = format_html_join(
            "",
            (
                '<div class="vol-disc-premium-row">'
                '<label class="vol-disc-premium-label" for="{0}_{1}">{2}</label>'
                '<input type="number" name="{0}_{1}" id="{0}_{1}" value="{3}" '
                'class="{4}" min="0" max="50" step="0.5" inputmode="decimal" '
                'autocomplete="off" placeholder="%">'
                "</div>"
            ),
            (
                (
                    name,
                    months,
                    labels[months],
                    "" if not by_months.get(months) else by_months.get(months),
                    _INPUT_CLASS,
                )
                for months in _PREMIUM_MONTHS
            ),
        )
        hint_html = (
            format_html('<p class="vol-disc-hint help">{}</p>', self.hint) if self.hint else ""
        )
        return format_html(
            '<div class="vol-disc-premium-widget" id="{}">'
            "{}"
            "{}"
            "</div>",
            widget_id,
            rows,
            hint_html,
        )


class PremiumMonthsVolumeField(forms.Field):
    """JSONField stand-in for Premium 3/6/12 volume percents."""

    def __init__(self, *args, hint: str = "", **kwargs):
        kwargs.setdefault("required", False)
        kwargs.setdefault("widget", PremiumMonthsVolumeWidget(hint=hint))
        super().__init__(*args, **kwargs)

    def to_python(self, value):
        if value in self.empty_values:
            return []
        return _normalize_volume_tiers(value)

    def validate(self, value):
        super().validate(value)
        if not value:
            return
        for row in value:
            try:
                min_qty = int(row.get("min_qty"))
                percent = float(row.get("percent") or 0)
            except (TypeError, ValueError, AttributeError):
                raise forms.ValidationError(_("Invalid Premium volume discounts."), code="invalid") from None
            if min_qty not in _PREMIUM_MONTHS:
                raise forms.ValidationError(
                    _("Premium discounts only support 3, 6, or 12 months."),
                    code="invalid",
                )


class DepositGiftGuideMediaWidget(forms.Widget):
    """Ordered deposit-guide images with preview, upload, title, and remove."""

    needs_multipart_form = True

    class Media:
        js = ("core/js/admin_deposit_gift_guide.js",)
        css = {"all": ("core/css/admin_deposit_gift_guide.css",)}

    def value_from_datadict(self, data, files, name):
        indices: set[str] = set()
        prefix = f"{name}_"
        for key in data:
            if key.startswith(prefix) and key.endswith("_frame_id"):
                indices.add(key[len(prefix) : -len("_frame_id")])
        for key in files:
            if key.startswith(prefix) and "_file_" in key:
                idx = key.rsplit("_", 1)[-1]
                if idx.isdigit():
                    indices.add(idx)

        # No widget keys in POST → field not submitted (do not wipe frames on save).
        if not indices:
            return None

        rows: list[dict[str, object]] = []
        for idx in sorted(indices, key=lambda value: int(value)):
            removed = data.get(f"{name}_removed_{idx}") == "1"
            rows.append(
                {
                    "frame_id": (data.get(f"{name}_frame_id_{idx}") or "").strip(),
                    "media_id": (data.get(f"{name}_media_id_{idx}") or "").strip(),
                    "title": (data.get(f"{name}_title_{idx}") or "").strip(),
                    "file": files.get(f"{name}_file_{idx}"),
                    "removed": removed,
                }
            )
        return rows

    def format_value(self, value):
        if not value:
            return []
        if isinstance(value, list):
            return value
        return []

    def render(self, name, value, attrs=None, renderer=None):
        rows = self.format_value(value)
        final_attrs = self.build_attrs(attrs or {})
        widget_id = final_attrs.get("id") or f"id_{name}"
        list_id = f"{widget_id}_list"
        next_index = len(rows)

        cards = format_html_join(
            "",
            (
                '<div class="deposit-guide-row" data-index="{}">'
                '<input type="hidden" name="{}_frame_id_{}" value="{}">'
                '<input type="hidden" name="{}_media_id_{}" value="{}">'
                '<input type="hidden" name="{}_removed_{}" value="0" class="deposit-guide-removed-flag">'
                '<div class="deposit-guide-preview">{}</div>'
                '<div class="deposit-guide-fields">'
                '<label class="deposit-guide-label">{}'
                '<input type="text" name="{}_title_{}" value="{}" class="{}" '
                'maxlength="128" autocomplete="off" placeholder="{}">'
                "</label>"
                '<label class="deposit-guide-label">{}'
                '<input type="file" name="{}_file_{}" accept="image/*" class="deposit-guide-file">'
                "</label>"
                '<div class="deposit-guide-actions">'
                '<button type="button" class="deposit-guide-move-up {}" aria-label="{}">↑</button>'
                '<button type="button" class="deposit-guide-move-down {}" aria-label="{}">↓</button>'
                '<button type="button" class="deposit-guide-remove {}">{}</button>'
                "</div>"
                "</div>"
                "</div>"
            ),
            (
                (
                    idx,
                    name,
                    idx,
                    row.get("frame_id") or "",
                    name,
                    idx,
                    row.get("media_id") or "",
                    name,
                    idx,
                    format_html(
                        '<img src="{}" alt="" class="deposit-guide-thumb">',
                        row.get("url") or "",
                    )
                    if row.get("url")
                    else format_html(
                        '<span class="deposit-guide-thumb-empty">{}</span>',
                        _("File missing — upload again")
                        if row.get("file_missing")
                        else _("No image"),
                    ),
                    _("Title"),
                    name,
                    idx,
                    row.get("title") or "",
                    _INPUT_CLASS,
                    _("Optional label"),
                    _("Upload / replace"),
                    name,
                    idx,
                    _BTN_CLASS,
                    _("Move up"),
                    _BTN_CLASS,
                    _("Move down"),
                    _BTN_DANGER_CLASS,
                    _("Remove"),
                )
                for idx, row in enumerate(rows)
            ),
        )

        return format_html(
            '<div class="deposit-guide-widget" id="{}" data-name="{}" data-next-index="{}">'
            '<div class="deposit-guide-list" id="{}">{}</div>'
            '<button type="button" class="deposit-guide-add {}">{}</button>'
            '<p class="deposit-guide-hint help">{}</p>'
            "</div>",
            widget_id,
            name,
            next_index,
            list_id,
            cards,
            _BTN_CLASS,
            _("Add image"),
            _(
                "Carousel images for step 2 of the deposit guide in the Mini App. "
                "Square 1:1 works best. Order is left-to-right in the app."
            ),
        )


class DepositGiftGuideMediaField(forms.Field):
    """Virtual AppConfig field — persists DepositGiftGuideFrame + MediaAsset rows."""

    widget = DepositGiftGuideMediaWidget

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("required", False)
        kwargs.setdefault("widget", DepositGiftGuideMediaWidget())
        super().__init__(*args, **kwargs)

    def to_python(self, value):
        # None = widget not in POST (skip sync). [] = explicit empty carousel.
        if value is None:
            return None
        if value in self.empty_values:
            return []
        if not isinstance(value, list):
            return []
        return value

    def validate(self, value):
        super().validate(value)
        if value is None or not value:
            return
        active = [row for row in value if not row.get("removed")]
        for row in active:
            has_file = bool(row.get("file"))
            has_media = bool((row.get("media_id") or "").strip())
            if not has_file and not has_media:
                raise forms.ValidationError(
                    _("Each guide image needs an upload or an existing media file."),
                    code="invalid",
                )


class ShopAnnouncementMediaWidget(forms.Widget):
    """Ordered shop announcement slides — image upload + link, mobile carousel."""

    needs_multipart_form = True

    class Media:
        js = ("core/js/admin_shop_announcement.js",)
        css = {"all": ("core/css/admin_deposit_gift_guide.css",)}

    def value_from_datadict(self, data, files, name):
        indices: set[str] = set()
        prefix = f"{name}_"
        for key in data:
            if key.startswith(prefix) and key.endswith("_frame_id"):
                indices.add(key[len(prefix) : -len("_frame_id")])
        for key in files:
            if key.startswith(prefix) and "_file_" in key:
                idx = key.rsplit("_", 1)[-1]
                if idx.isdigit():
                    indices.add(idx)

        if not indices:
            return None

        rows: list[dict[str, object]] = []
        for idx in sorted(indices, key=lambda value: int(value)):
            removed = data.get(f"{name}_removed_{idx}") == "1"
            rows.append(
                {
                    "frame_id": (data.get(f"{name}_frame_id_{idx}") or "").strip(),
                    "media_id": (data.get(f"{name}_media_id_{idx}") or "").strip(),
                    "href": (data.get(f"{name}_href_{idx}") or "").strip(),
                    "file": files.get(f"{name}_file_{idx}"),
                    "removed": removed,
                }
            )
        return rows

    def format_value(self, value):
        if not value:
            return []
        if isinstance(value, list):
            return value
        return []

    def render(self, name, value, attrs=None, renderer=None):
        rows = self.format_value(value)
        final_attrs = self.build_attrs(attrs or {})
        widget_id = final_attrs.get("id") or f"id_{name}"
        list_id = f"{widget_id}_list"
        next_index = len(rows)

        cards = format_html_join(
            "",
            (
                '<div class="deposit-guide-row" data-index="{}">'
                '<input type="hidden" name="{}_frame_id_{}" value="{}">'
                '<input type="hidden" name="{}_media_id_{}" value="{}">'
                '<input type="hidden" name="{}_removed_{}" value="0" class="deposit-guide-removed-flag">'
                '<div class="deposit-guide-preview">{}</div>'
                '<div class="deposit-guide-fields">'
                '<label class="deposit-guide-label">{}'
                '<input type="url" name="{}_href_{}" value="{}" class="{}" '
                'maxlength="512" autocomplete="off" placeholder="https://..." required>'
                "</label>"
                '<label class="deposit-guide-label">{}'
                '<input type="file" name="{}_file_{}" accept="image/*" class="deposit-guide-file">'
                "</label>"
                '<div class="deposit-guide-actions">'
                '<button type="button" class="deposit-guide-move-up {}" aria-label="{}">↑</button>'
                '<button type="button" class="deposit-guide-move-down {}" aria-label="{}">↓</button>'
                '<button type="button" class="deposit-guide-remove {}">{}</button>'
                "</div>"
                "</div>"
                "</div>"
            ),
            (
                (
                    idx,
                    name,
                    idx,
                    row.get("frame_id") or "",
                    name,
                    idx,
                    row.get("media_id") or "",
                    name,
                    idx,
                    format_html(
                        '<img src="{}" alt="" class="deposit-guide-thumb deposit-guide-thumb--wide">',
                        row.get("url") or "",
                    )
                    if row.get("url")
                    else format_html(
                        '<span class="deposit-guide-thumb-empty">{}</span>',
                        _("File missing — upload again")
                        if row.get("file_missing")
                        else _("No image"),
                    ),
                    _("Link"),
                    name,
                    idx,
                    row.get("href") or "",
                    _INPUT_CLASS,
                    _("Upload / replace"),
                    name,
                    idx,
                    _BTN_CLASS,
                    _("Move up"),
                    _BTN_CLASS,
                    _("Move down"),
                    _BTN_DANGER_CLASS,
                    _("Remove"),
                )
                for idx, row in enumerate(rows)
            ),
        )

        return format_html(
            '<div class="deposit-guide-widget shop-announcement-widget" id="{}" data-name="{}" data-next-index="{}">'
            '<div class="deposit-guide-list" id="{}">{}</div>'
            '<button type="button" class="deposit-guide-add {}">{}</button>'
            '<p class="deposit-guide-hint help">{}</p>'
            "</div>",
            widget_id,
            name,
            next_index,
            list_id,
            cards,
            _BTN_CLASS,
            _("Add slide"),
            _(
                "Mobile shop carousel only (hidden on desktop). Images are center-cropped to "
                "1200×322 on upload. Order is left-to-right in the app."
            ),
        )


class ShopAnnouncementMediaField(forms.Field):
    """Virtual AppConfig field — persists ShopAnnouncementFrame + MediaAsset rows."""

    widget = ShopAnnouncementMediaWidget

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("required", False)
        kwargs.setdefault("widget", ShopAnnouncementMediaWidget())
        super().__init__(*args, **kwargs)

    def to_python(self, value):
        if value is None:
            return None
        if value in self.empty_values:
            return []
        if not isinstance(value, list):
            return []
        return value

    def validate(self, value):
        super().validate(value)
        if value is None or not value:
            return
        from .shop_announcements import normalize_announcement_href

        active = [row for row in value if not row.get("removed")]
        for row in active:
            has_file = bool(row.get("file"))
            has_media = bool((row.get("media_id") or "").strip())
            href = (row.get("href") or "").strip()
            if not href:
                raise forms.ValidationError(
                    _("Each announcement slide needs a link."),
                    code="invalid",
                )
            try:
                normalize_announcement_href(href)
            except ValueError as exc:
                raise forms.ValidationError(
                    _("Enter a valid http(s) link."),
                    code="invalid",
                ) from exc
            if not has_file and not has_media:
                raise forms.ValidationError(
                    _("Each announcement slide needs an upload or an existing image."),
                    code="invalid",
                )


class UzPhoneWidget(forms.TextInput):
    """Readonly ``+998`` prefix + national ``XX XXX XX XX`` input."""

    class Media:
        js = ("core/js/admin_uz_phone.js",)
        css = {"all": ("core/css/admin_uz_phone.css",)}

    def __init__(self, attrs=None):
        default = {
            "autocomplete": "tel-national",
            "inputmode": "numeric",
            "spellcheck": "false",
            "data-starpay-uz-phone": "1",
            "maxlength": "14",
            "placeholder": "90 123 45 67",
            "class": _INPUT_CLASS,
        }
        if attrs:
            default.update(attrs)
        super().__init__(attrs=default)

    def format_value(self, value):
        from .phone_uz import format_uz_phone_national

        if value in (None, ""):
            return ""
        if isinstance(value, str) and " " in value and not value.strip().startswith("+"):
            return value
        return format_uz_phone_national(value)

    def render(self, name, value, attrs=None, renderer=None):
        final_attrs = self.build_attrs(attrs or {}, {"name": name})
        widget_id = final_attrs.get("id") or f"id_{name}"
        final_attrs["id"] = widget_id
        input_html = super().render(name, value, final_attrs, renderer)
        return format_html(
            '<div class="starpay-uz-phone">'
            '<span class="starpay-uz-phone__prefix" aria-hidden="true">+998</span>'
            '<div class="starpay-uz-phone__input">{}</div>'
            "</div>",
            input_html,
        )


class UzPhoneField(forms.CharField):
    """Stores E.164 ``+998…``; shows national digits with spaces."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", UzPhoneWidget())
        kwargs.setdefault("required", False)
        super().__init__(*args, **kwargs)

    def prepare_value(self, value):
        from .phone_uz import format_uz_phone_national

        if value in self.empty_values:
            return ""
        if isinstance(value, str) and " " in value and not value.strip().startswith("+"):
            return value
        return format_uz_phone_national(value)

    def to_python(self, value):
        from .phone_uz import to_e164_uz

        text = super().to_python(value)
        if text in self.empty_values:
            return ""
        try:
            return to_e164_uz(text)
        except ValueError as exc:
            raise forms.ValidationError(
                _("Enter a valid Uzbekistan phone number (9 digits)."),
                code="invalid",
            ) from exc
