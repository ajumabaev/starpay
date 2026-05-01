from django.db import models
from django.db.models import Count, Q
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _
from decimal import Decimal
from constance import config


def _default_product_name():
    return config.PRODUCT_STAR_NAME


class Product(models.Model):
    name = models.CharField(max_length=255, default=_default_product_name, verbose_name=_("Name"))
    margin = models.DecimalField(max_digits=5, decimal_places=2, default=20, verbose_name=_("Margin (%)"))

    def __str__(self):
        return str(_(self.name))

    def _get_sale_price_usd(self):
        star_cost = Decimal(str(config.STAR_COST_USD))
        margin_multiplier = Decimal('1') + (self.margin / Decimal('100'))
        return star_cost * margin_multiplier

    @property
    def price_usd(self):
        """Returns the high-precision USD price per star."""
        return self._get_sale_price_usd()

    @property
    def price_uzs(self):
        """Returns the UZS price per star rounded to nearest 10 (Fairness-First)."""
        price_uzs = self._get_sale_price_usd() * Decimal(str(config.USD_TO_UZS))
        # Rounding to nearest 10 provides sensitivity to ~5% margin changes.
        return int(round(price_uzs / 10) * 10)

    def save(self, *args, **kwargs):
        if not self.pk and Product.objects.exists():
            raise ValidationError(_("Only one Product (Star) can exist."))
        
        # Enforce name to be "Star"
        self.name = config.PRODUCT_STAR_NAME
        super().save(*args, **kwargs)

    @classmethod
    def get_star(cls):
        obj, created = cls.objects.get_or_create(name=config.PRODUCT_STAR_NAME)
        return obj

    class Meta:
        db_table = 'products'
        verbose_name = _("Product")
        verbose_name_plural = _("Products")