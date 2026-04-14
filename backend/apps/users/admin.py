from django.contrib import admin
from django.utils.translation import gettext_lazy as _
from .models import User

@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ('id', 'get_telegram_id', 'language', 'is_superuser', 'is_staff', 'is_active', 'is_test', 'last_login', 'date_joined')
    list_display_links = ('id', 'get_telegram_id')
    list_filter = ('is_staff', 'is_superuser', 'is_active', 'language', 'is_test')
    search_fields = ('telegram_id', 'id',)
    ordering = ('-date_joined',)
    filter_horizontal = ('groups', 'user_permissions',)

    readonly_fields = ('id', 'get_telegram_id', 'language', 'is_test', 'is_superuser', 'last_login', 'date_joined')

    fieldsets = (
        (None, {'fields': ('id', 'get_telegram_id', 'language')}),
        (_('Status'), {'fields': ('is_test', 'is_superuser', 'is_staff', 'is_active')}),
        (_('Timestamps'), {'fields': ('last_login', 'date_joined')}),
    )

    def get_fieldsets(self, request, obj=None):
        if obj:
            return (
                (_('Status'), {'fields': ('is_staff', 'is_active')}),
            )
        return self.fieldsets

    @admin.display(description=_("Telegram ID"), ordering='telegram_id')
    def get_telegram_id(self, obj):
        if obj.telegram_id:
            return str(obj.telegram_id)
        return "-"

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False