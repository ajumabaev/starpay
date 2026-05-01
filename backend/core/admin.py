from django.contrib import admin
from django.contrib.auth.models import Group
from django.utils.translation import gettext_lazy as _

admin.site.unregister(Group)

admin.site.site_header = "Premium Service"
admin.site.site_title = _("Admin Portal")
admin.site.index_title = _("Welcome to %(name)s Management") % {"name": "Premium Service"}