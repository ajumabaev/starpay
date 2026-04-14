from django.contrib import admin
from .models import Order, Line
from django.utils.translation import gettext_lazy as _

class LineInline(admin.StackedInline):
    model = Line
    extra = 0
    fields = ("product", "recipient_username", "recipient_address", "quantity", "subtotal")
    readonly_fields = ("product", "recipient_username", "recipient_address", "quantity", "subtotal")
    
    can_delete = False
    max_num = 1

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

from django.utils.html import format_html
from django.urls import path, reverse
from django.shortcuts import redirect
from django.contrib import messages
from .constants import OrderStatus

@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'get_recipient_username', 'masked_recipient_address', 'get_quantity', 'total', 'status_tag', 'retry_action')
    list_display_links = ('id', 'user')
    list_select_related = ('lines', 'user')
    list_filter = ('status', 'created_at')
    search_fields = ('id', 'user__telegram_id')

    history_list_display = ['status']
    
    readonly_fields = ('id', 'created_at', 'user', 'retry_action')

    inlines = [LineInline]

    fieldsets = (
        ('', {
            'fields': ('id', 'user', 'status')
        }),
        (_('Timestamps'), {
            'fields': ('created_at', 'updated_at'),
        }),
    )

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_add_permission(self, request):
        return False

    def status_tag(self, obj):
        colors = {
            OrderStatus.PENDING:   {'bg': '#0284C7', 'fg': '#FFFFFF'},
            OrderStatus.PAID:      {'bg': '#059669', 'fg': '#FFFFFF'},
            OrderStatus.COMPLETED: {'bg': '#15803D', 'fg': '#FFFFFF'},
            OrderStatus.EXPIRED:   {'bg': '#4B5563', 'fg': '#FFFFFF'},
            OrderStatus.CANCELLED: {'bg': '#B91C1C', 'fg': '#FFFFFF'},
            OrderStatus.FAILED:    {'bg': '#EA580C', 'fg': '#FFFFFF'},
        }
    
        config = colors.get(obj.status, {'bg': '#333333', 'fg': '#FFFFFF'})
    
        return format_html(
            '<span style="background-color: {}; color: {}; '
            'padding: 4px 12px; border-radius: 4px; font-weight: bold; '
            'font-size: 11px; text-transform: uppercase; '
            'display: inline-block; min-width: 90px; text-align: center; '
            'box-shadow: 0 1px 2px rgba(0,0,0,0.1);">{}</span>',
            config['bg'], config['fg'], obj.get_status_display()
        )

    status_tag.short_description = _("Status")
    status_tag.admin_order_field = 'status'

    def _get_masked_value(self, value, max_full_chars=4, min_total_len=8):
        if not value:
            return _('Not set')
        val_str = str(value)
        if "🔒" in val_str:
            return val_str
        return val_str[:max_full_chars] + '****' + val_str[-max_full_chars:] if len(val_str) > min_total_len else '****'

    def get_recipient_username(self, obj):
        return obj.lines.recipient_username if hasattr(obj, 'lines') else "-"
    get_recipient_username.short_description = _("Recipient Username")

    def masked_recipient_address(self, obj):
        return self._get_masked_value(obj.lines.recipient_address) if hasattr(obj, 'lines') else "-"
    masked_recipient_address.short_description = _("Recipient Address")

    def get_quantity(self, obj):
        return obj.lines.quantity if hasattr(obj, 'lines') else 0
    get_quantity.short_description = _("Quantity")

    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path(
                '<int:order_id>/retry/',
                self.admin_site.admin_view(self.retry_order_view),
                name='orders_order_retry',
            ),
        ]
        return custom_urls + urls

    def retry_action(self, obj):
        if obj and obj.pk and obj.status == OrderStatus.FAILED:
            url = reverse('admin:orders_order_retry', args=[obj.pk])
            return format_html(
                '<a class="button" style="background-color: #f57c00; color: white; padding: 5px 10px; border-radius: 4px;" href="{}">{}</a>',
                url, _("Retry")
            )
        return "-"
    retry_action.short_description = _('Retry')

    def retry_order_view(self, request, order_id):
        order = self.get_object(request, order_id)
        if order and order.status == OrderStatus.FAILED:
            order.status = OrderStatus.PAID
            order.save(update_fields=['status', 'updated_at'])
            msg = _("Order #%(id)s status changed to PAID for retry.") % {'id': order.id}
            self.message_user(request, msg, messages.SUCCESS)
        elif order:
            msg = _("Order #%(id)s is not FAILED, cannot retry.") % {'id': order.id}
            self.message_user(request, msg, level=messages.ERROR)
        
        return redirect('admin:orders_order_changelist')