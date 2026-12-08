from django.urls import path, re_path
from django.views.i18n import JavaScriptCatalog
from apps.core.admin_site import admin_site
from apps.core.media_views import media_serve
from apps.core.api import api
from config import env as envcfg
from config import handlers

admin_path = f"{envcfg.admin_url_path()}/"

urlpatterns = [
    path(admin_path, admin_site.urls),
    path("api/", api.urls),
    path("jsi18n/", JavaScriptCatalog.as_view(), name="javascript-catalog"),
    # Media must work in production too — Caddy proxies /media* here.
    # (django.conf.urls.static.static() is DEBUG-only and would 404 uploads.)
    re_path(r"^media/(?P<path>.*)$", media_serve),
]

handler400 = handlers.handler400
handler403 = handlers.handler403
handler404 = handlers.handler404
handler500 = handlers.handler500
