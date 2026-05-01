from django.contrib import admin
from django.utils.translation import gettext_lazy as _
from .models import Product

@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'margin')
    list_display_links = ('id', 'name')
    readonly_fields = ('id', 'name')
    
    fieldsets = (
        (None, {
            'fields': ('id', 'name', 'margin')
        }),
    )

    def get_fieldsets(self, request, obj=None):
        if obj:
            return (
                (None, {
                    'fields': ('margin',)
                }),
            )
        return self.fieldsets

    def has_add_permission(self, request):
        return not Product.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False