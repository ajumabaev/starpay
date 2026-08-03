"""Admin site tweaks — curated ops console."""


def configure_admin_site() -> None:
    from django.contrib.auth.models import Group

    from apps.core.admin_site import admin_site

    if admin_site.is_registered(Group):
        admin_site.unregister(Group)

    # Sidebar is curated; keep secondary apps reachable by URL / dashboard only.
    _hide_apps_from_sidebar(
        admin_site,
        {
            "axes",
            "auth",
            "core",
        },
    )


def _hide_apps_from_sidebar(site, hidden_app_labels: set[str]) -> None:
    """Drop secondary apps from the full app list; URLs stay reachable."""
    original_get_app_list = site.get_app_list

    def get_app_list(request, app_label=None):
        app_list = original_get_app_list(request, app_label)
        if app_label is None:
            app_list = [app for app in app_list if app.get("app_label") not in hidden_app_labels]
        return app_list

    site.get_app_list = get_app_list
