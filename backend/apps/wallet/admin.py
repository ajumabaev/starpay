from django.contrib import admin

from .models import Wallet, Card, Transaction
from django.utils.translation import gettext_lazy as _


@admin.register(Card)
class CardAdmin(admin.ModelAdmin):
	list_display = ("id", "masked_number", "holder_first_name", "holder_last_name", "is_active")
	list_display_links = ("id", "masked_number")
	list_filter = ("is_active",)
	search_fields = ("number", "holder_first_name", "holder_last_name")
	readonly_fields = ("id",)
	fieldsets = (
		(None, {"fields": ("id", "number", "holder_first_name", "holder_last_name", "is_active")}),
	)

	def _get_masked_value(self, value, max_full_chars=4, min_total_len=8):
		if not value:
			return _('Not set')
		val_str = str(value)
		if "🔒" in val_str:
			return val_str
		return val_str[:max_full_chars] + '****' + val_str[-max_full_chars:] if len(val_str) > min_total_len else '****'

	def get_fieldsets(self, request, obj=None):
		if obj is None:
			return ((None, {"fields": ("number", "holder_first_name", "holder_last_name")}),)
		else:
			return ((None, {"fields": ("is_active",)}),)

	def masked_number(self, obj):
		return self._get_masked_value(obj.number)
	masked_number.short_description = _("Card number")
	masked_number.admin_order_field = 'number'
        
@admin.register(Wallet)
class WalletAdmin(admin.ModelAdmin):
	list_display = ("id", "masked_address", "masked_mnemonic", "is_active", "created_at", "updated_at")
	list_display_links = ("id",)
	list_filter = ("is_active",)
	readonly_fields = ("id", "created_at", "updated_at")
	fieldsets = (
		(None, {"fields": ("id", "address", "mnemonic", "is_active")}),
		(_("Timestamps"), {"fields": ("created_at", "updated_at")}),
	)
	
	def get_fieldsets(self, request, obj=None):
		if obj is None:
			return ((None, {"fields": ("address", "mnemonic",)}),)
		else:
			return ((None, {"fields": ("is_active",)}),)

	def _get_masked_value(self, value, max_full_chars=4, min_total_len=8):
		if not value:
			return _('Not set')
		val_str = str(value)
		if "🔒" in val_str:
			return val_str
		return val_str[:max_full_chars] + '****' + val_str[-max_full_chars:] if len(val_str) > min_total_len else '****'

	def masked_address(self, obj):
		return self._get_masked_value(obj.address)
	masked_address.short_description = _("Address")
	masked_address.admin_order_field = 'address'

	def masked_mnemonic(self, obj):
		return self._get_masked_value(obj.mnemonic)
	masked_mnemonic.short_description = _("Mnemonic")
	masked_mnemonic.admin_order_field = 'mnemonic'

	def get_readonly_fields(self, request, obj=None):
		fields = list(super().get_readonly_fields(request, obj))
		if obj and obj.is_active:
			fields.append('mnemonic')
		return fields

@admin.register(Transaction)
class TransactionAdmin(admin.ModelAdmin):
	list_display = ("id", "user", "order", "card", "amount", "method", "status", "created_at", "confirmed_at")
	list_display_links = ("id",)
	list_filter = ("status", "method", "created_at")
	search_fields = ("id", "user__id", "order__id", "card__number")
	readonly_fields = ("id", "external_id", "created_at", "confirmed_at")
	fieldsets = (
		(None, {"fields": ("id", "user", "order", "card", "external_id", "amount", "method", "status")}),
		(_("Timestamps"), {"fields": ("created_at", "confirmed_at")}),
	)

	def has_add_permission(self, request):
		return False

	def has_change_permission(self, request, obj=None):
		return False

	def has_delete_permission(self, request, obj=None):
		return False