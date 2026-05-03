from django.contrib import admin
from django.utils.translation import gettext_lazy as _
from .models import Product, StarProductConfig, TonProductConfig
from .constants import ProductType

class StarProductConfigInline(admin.StackedInline):
    model = StarProductConfig
    extra = 1
    max_num = 1
    can_delete = False

class TonProductConfigInline(admin.StackedInline):
    model = TonProductConfig
    extra = 1
    max_num = 1
    can_delete = False

@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'type', 'margin')
    list_display_links = ('id', 'name', 'type')
    
    def get_readonly_fields(self, request, obj=None):
        if obj:
            return ('id', 'name', 'type')
        return ('id', 'name')
    
    def get_fieldsets(self, request, obj=None):
        if obj:
            return (
                (None, {
                    'fields': ('name', 'margin')
                }),
            )
        return (
            (None, {
                'fields': ('name', 'type', 'margin')
            }),
        )

    def get_inlines(self, request, obj=None):
        if obj:
            if obj.type == ProductType.STAR:
                return [StarProductConfigInline]
            elif obj.type == ProductType.TON:
                return [TonProductConfigInline]
        return []

    def has_add_permission(self, request):
        return Product.objects.count() < len(ProductType.choices)

    def has_delete_permission(self, request, obj=None):
        return False