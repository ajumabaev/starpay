"""Shared admin display helpers."""

from __future__ import annotations

from django.utils.html import format_html
from django.utils.safestring import SafeString
from django.utils.translation import gettext

_STATUS_COLORS: dict[str, str] = {
    "active": "#16A34A",
    "online": "#16A34A",
    "available": "#16A34A",
    "completed": "#16A34A",
    "paid": "#16A34A",
    "succeeded": "#16A34A",
    "confirmed": "#16A34A",
    "credit": "#16A34A",
    "sent": "#16A34A",
    "pending": "#D97706",
    "pending_payment": "#D97706",
    "quote": "#D97706",
    "queued": "#D97706",
    "listed": "#2563EB",
    "fulfilling": "#2563EB",
    "frozen": "#7C3AED",
    "processing": "#2563EB",
    "submitting": "#2563EB",
    "swapping": "#2563EB",
    "sending": "#2563EB",
    "submitted": "#2563EB",
    "running": "#2563EB",
    "debit": "#DC2626",
    "failed": "#DC2626",
    "blocked": "#DC2626",
    "error": "#DC2626",
    "inactive": "#6B7280",
    "offline": "#9CA3AF",
    "stopped": "#D97706",
    "not_created": "#9CA3AF",
    "sold": "#9CA3AF",
    "withdrawn": "#9CA3AF",
    "cancelled": "#9CA3AF",
    "expired": "#9CA3AF",
    "dry_run": "#9CA3AF",
    "skipped": "#9CA3AF",
}

# BuyOrder catalog product types (admin orders list).
ORDER_PRODUCT_TYPE_COLORS: dict[str, str] = {
    "stars": "#F59E0B",
    "premium": "#7C3AED",
    "gifts": "#DB2777",
    "nft": "#2563EB",
}


def status_badge(value: str | None, *, label: str | None = None, colors: dict[str, str] | None = None) -> SafeString:
    raw = (value or "").strip()
    palette = colors or _STATUS_COLORS
    color = palette.get(raw.lower(), "#6B7280")
    text = (label or raw or "—").strip() or "—"
    bg = f"{color}1A" if len(color) == 7 else "#F3F4F6"
    return format_html(
        '<span style="display:inline-flex;align-items:center;border:0;border-radius:9999px;'
        "padding:4px 10px;font-size:12px;font-weight:600;line-height:1.25;"
        'color:{};background:{}">{}</span>',
        color,
        bg,
        gettext(text) if text != "—" else text,
    )


class BrowseOnlyMixin:
    """View detail via GET; block create/edit/delete. All fields readonly on change."""

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return True
        # Allow changelist bulk actions only when explicitly declared.
        if request.method == "POST" and request.POST.get("action") and getattr(self, "actions", None):
            return True
        return False

    def get_readonly_fields(self, request, obj=None):
        readonly = list(super().get_readonly_fields(request, obj))
        if obj is None:
            return readonly
        for field in self.opts.fields:
            if field.name not in readonly and field.name != "id":
                readonly.append(field.name)
        # Include explicit M2M if any are shown.
        for field in self.opts.many_to_many:
            if field.name not in readonly:
                readonly.append(field.name)
        return readonly

    def get_actions(self, request):
        return {}
