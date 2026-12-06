from django.templatetags.static import static
from django.urls import reverse_lazy
from django.utils.translation import gettext_lazy as _

from apps.core.admin_navigation import admin_sidebar_navigation

UNFOLD = {
    "SITE_TITLE": _("StarPay"),
    "SITE_HEADER": _("StarPay"),
    "SITE_URL": "/",
    "SITE_SYMBOL": "star",
    "SITE_ICON": {
        "light": lambda request: static("core/brand/starpay-icon.svg"),
        "dark": lambda request: static("core/brand/starpay-icon.svg"),
    },
    # Do not set SITE_LOGO — Unfold then hides the title next to the icon.
    "SITE_FAVICONS": [
        {
            "rel": "icon",
            "sizes": "any",
            "type": "image/svg+xml",
            "href": lambda request: static("core/brand/starpay-icon.svg"),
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
    # No ENVIRONMENT badge (Production / Development) in the admin chrome.
    "DASHBOARD_CALLBACK": "apps.core.admin_dashboard.dashboard_callback",
    "LOGIN": {
        "redirect_after": lambda request: reverse_lazy("admin:index"),
    },
    "COLORS": {
        # Premium-service palette: near-black surfaces + gold accent.
        "primary": {
            "50": "#fff8eb",
            "100": "#ffefd1",
            "200": "#fedba3",
            "300": "#fdc46b",
            "400": "#fbb142",
            "500": "#f9a42f",
            "600": "#e08c1a",
            "700": "#b56d12",
            "800": "#8f5512",
            "900": "#6b4010",
            "950": "#3d2408",
        },
        "base": {
            "50": "#f5f5f4",
            "100": "#e7e7e6",
            "200": "#cfcfcb",
            "300": "#a0a0a0",
            "400": "#7a7a7a",
            "500": "#5c5c5c",
            "600": "#454545",
            "700": "#3a3833",
            "800": "#262520",
            "900": "#080808",
            "950": "#050505",
        },
    },
    "STYLES": [
        lambda request: static("core/css/admin_starpay.css"),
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
