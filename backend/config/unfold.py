from django.templatetags.static import static
from django.urls import reverse_lazy
from django.utils.translation import gettext_lazy as _

from apps.core.admin_navigation import admin_sidebar_navigation

UNFOLD = {
    "SITE_TITLE": _("Bitz"),
    "SITE_HEADER": _("Bitz"),
    "SITE_URL": "/",
    "SITE_SYMBOL": "toll",
    "SITE_ICON": {
        "light": lambda request: static("core/brand/bitz-icon.svg"),
        "dark": lambda request: static("core/brand/bitz-icon.svg"),
    },
    # Do not set SITE_LOGO — Unfold then hides the title next to the icon.
    "SITE_FAVICONS": [
        {
            "rel": "icon",
            "sizes": "any",
            "type": "image/svg+xml",
            "href": lambda request: static("core/brand/bitz-icon.svg"),
        },
    ],
    "THEME": "dark",
    "BORDER_RADIUS": "6px",
    "SHOW_HISTORY": True,
    "SHOW_VIEW_ON_SITE": False,
    "SHOW_LANGUAGES": True,
    "LANGUAGES": {
        "action": reverse_lazy("admin:set_language"),
    },
    "ENVIRONMENT": "apps.core.admin_dashboard.environment_callback",
    "DASHBOARD_CALLBACK": "apps.core.admin_dashboard.dashboard_callback",
    "LOGIN": {
        "redirect_after": lambda request: reverse_lazy("admin:index"),
    },
    "COLORS": {
        # Cyber Shoke–inspired electric blue + dark navy surfaces.
        "primary": {
            "50": "#eef1fe",
            "100": "#dce3fd",
            "200": "#b9c7fb",
            "300": "#96abf9",
            "400": "#738ff7",
            "500": "#5a77f3",
            "600": "#4560d9",
            "700": "#3549b0",
            "800": "#283687",
            "900": "#1c2560",
            "950": "#121840",
        },
        "base": {
            "50": "#f4f5f8",
            "100": "#e6e8f0",
            "200": "#c9cde0",
            "300": "#a0a6cc",
            "400": "#7a839e",
            "500": "#5c647f",
            "600": "#454b66",
            "700": "#2a2f45",
            "800": "#1b1e2e",
            "900": "#0e101b",
            "950": "#0a0c14",
        },
    },
    "STYLES": [
        lambda request: static("core/css/admin_bitz.css"),
    ],
    "SCRIPTS": [
        lambda request: static("core/js/admin_timezone_detect.js"),
    ],
    "SIDEBAR": {
        "show_search": False,
        "show_all_applications": False,
        "navigation": admin_sidebar_navigation(),
    },
}
