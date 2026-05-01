from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from core.api import api, bad_gateway_view
from apps.users.jwt_refresh import refresh_token_view
from core import admin_views

urlpatterns = [
    path('admin-84f3k2x9/metrics/', admin_views.metrics_dashboard, name='metrics'),
    path('admin-84f3k2x9/', admin.site.urls),
    path('api/v1/', api.urls),
    path('api/v1/bad-gateway/', bad_gateway_view, name='bad_gateway_v1'),
    path('api/v1/users/refresh/', refresh_token_view, name='refresh_token_v1'),

    # Backward-compatibility shim for clients still using the old refresh path.
    path('api/users/refresh/', refresh_token_view, name='refresh_token_legacy'),
]

if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)

handler404 = 'core.views.handler404'
handler500 = 'core.views.handler500'