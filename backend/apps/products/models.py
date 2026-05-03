from decimal import Decimal

from constance import config
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _

from .constants import ProductType


def _default_product_name():
    return config.PRODUCT_STAR_NAME


class Product(models.Model):
    name = models.CharField(max_length=255, default=_default_product_name, verbose_name=_("Name"))
    type = models.CharField(max_length=20, choices=ProductType.choices, default=ProductType.STAR, verbose_name=_("Type"))
    margin = models.DecimalField(max_digits=5, decimal_places=2, default=20, verbose_name=_("Margin (%)"))

    def __str__(self):
        return str(_(self.name))

    @property
    def config(self):
        if self.type == ProductType.STAR:
            return getattr(self, 'star_config', None)
        if self.type == ProductType.TON:
            return getattr(self, 'ton_config', None)
        return None

    @property
    def price_usd(self):
        return self.config.calculate_price_usd() if self.config else Decimal('0')

    @property
    def price_uzs(self):
        return self.config.calculate_price_uzs() if self.config else Decimal('0')

    def save(self, *args, **kwargs):
        if not self.pk:
            if Product.objects.filter(type=self.type).exists():
                raise ValidationError(
                    _("Product with type '%(type)s' already exists. Only one per type is allowed.") 
                    % {'type': self.type}
                )
        
        if self.type == ProductType.STAR:
            self.name = config.PRODUCT_STAR_NAME
        elif self.type == ProductType.TON:
            self.name = config.PRODUCT_TON_NAME
            
        super().save(*args, **kwargs)

    @classmethod
    def get_star(cls):
        obj, _ = cls.objects.get_or_create(type=ProductType.STAR, defaults={
            "name": config.PRODUCT_STAR_NAME,
        })
        # Ensure config exists natively to prevent NoneType Exceptions
        from apps.products.models import StarProductConfig
        StarProductConfig.objects.get_or_create(product=obj)
        return obj
    
    @classmethod
    def get_ton(cls):
        obj, _ = cls.objects.get_or_create(type=ProductType.TON, defaults={
            "name": config.PRODUCT_TON_NAME,
        })
        from apps.products.models import TonProductConfig
        TonProductConfig.objects.get_or_create(product=obj)
        return obj

    class Meta:
        db_table = 'products'
        verbose_name = _("Product")
        verbose_name_plural = _("Products")

class StarProductConfig(models.Model):
    product = models.OneToOneField(
        Product, on_delete=models.CASCADE, related_name='star_config'
    )
    
    min_quantity = models.PositiveIntegerField(default=50, verbose_name=_("Minimum quantity"))    
    max_quantity = models.PositiveIntegerField(default=3000, verbose_name=_("Maximum quantity"))

    created_at = models.DateTimeField(auto_now_add=True, verbose_name=_("Created at"))
    updated_at = models.DateTimeField(auto_now=True, db_index=True, verbose_name=_("Updated at"))

    class Meta:
        verbose_name = _("Star Configuration")

    def calculate_price_usd(self):
        base_cost = Decimal(str(config.STAR_COST_USD))
        margin_multiplier = Decimal('1') + (self.product.margin / Decimal('100'))
        return base_cost * margin_multiplier

    def calculate_price_uzs(self):
        price_uzs = self.calculate_price_usd() * Decimal(str(config.USD_TO_UZS))
        return int(round(price_uzs / 10) * 10)

class TonProductConfig(models.Model):
    product = models.OneToOneField(
        Product, on_delete=models.CASCADE, related_name='ton_config'
    )

    min_quantity = models.DecimalField(
        max_digits=20,
        decimal_places=9,
        default=Decimal('0.1'),
        verbose_name=_("Minimum TON amount")
    )

    max_quantity = models.DecimalField(
        max_digits=20,
        decimal_places=9,
        default=Decimal('100.0'),
        verbose_name=_("Maximum TON amount")
    )

    created_at = models.DateTimeField(auto_now_add=True, verbose_name=_("Created at"))
    updated_at = models.DateTimeField(auto_now=True, db_index=True, verbose_name=_("Updated at"))

    def calculate_price_usd(self):
        market_price = Decimal(str(config.TON_PRICE_USD))
        margin_multiplier = Decimal('1') + (self.product.margin / Decimal('100'))
        return market_price * margin_multiplier

    def calculate_price_uzs(self):
        price_uzs = self.calculate_price_usd() * Decimal(str(config.USD_TO_UZS))
        return int(round(price_uzs / 100) * 100)

    class Meta:
        verbose_name = _("Ton Configuration")