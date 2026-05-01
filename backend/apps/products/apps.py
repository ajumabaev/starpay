import logging
from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _
from django.db.models.signals import post_migrate
from constance import config

logger = logging.getLogger(__name__)

class ProductsConfig(AppConfig):
    name = 'apps.products'
    label = 'products'
    verbose_name = _('Products')

    def ready(self):
        post_migrate.connect(self.create_default_products, sender=self)

    def create_default_products(self, **kwargs):
        from apps.products.models import Product
        from constance import config
        
        product, created = Product.objects.get_or_create(
            name=config.PRODUCT_STAR_NAME
        )