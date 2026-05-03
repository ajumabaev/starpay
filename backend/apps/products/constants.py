from django.db import models
from django.utils.translation import gettext_lazy as _

PRODUCTS_CONFIG = {
    'PRODUCT_STAR_NAME': ("Star", _('Product star name'), str),
    'PRODUCT_TON_NAME': ("Ton", _('Product ton name'), str),
}

class ProductType(models.TextChoices):
    STAR = 'star', _('Star')
    TON = 'ton', _('Ton')