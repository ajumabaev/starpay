from django.http import HttpRequest
from ninja import Router
from constance import config

from .models import Product
from .schemas import StarsConfigOut, PackageOut, TonConfigOut

router = Router(tags=["Shop"])


def _generate_packages(min_amount: int, max_amount: int, price_per_star: int):
    """Generate predefined star packages using the same logic as BuyStarsView."""
    bases = [1, 1.5, 2.5, 3.5, 5, 7.5]
    packages = []
    pkg_id = 1
    n = 0
    while True:
        for b in bases:
            amount = int(b * (10 ** n))
            if min_amount <= amount <= max_amount:
                packages.append(PackageOut(
                    id=pkg_id,
                    amount=amount,
                    price=amount * price_per_star,
                ))
                pkg_id += 1
            if amount > max_amount:
                return packages
        n += 1
    return packages


@router.get("/stars/config/", response=StarsConfigOut, auth=None)
def get_stars_config(request: HttpRequest):
    """GET /api/shop/stars/config/ — returns pricing config and package list."""
    product = Product.get_star()
    star_config = product.config
    
    price_per_star = product.price_uzs
    min_stars = int(star_config.min_quantity) if star_config else 50
    max_stars = int(star_config.max_quantity) if star_config else 3000

    packages = _generate_packages(min_stars, max_stars, price_per_star)

    return StarsConfigOut(
        min_stars=min_stars,
        max_stars=max_stars,
        price_per_star=price_per_star,
        packages=packages,
    )


@router.get("/ton/config/", response=TonConfigOut, auth=None)
def get_ton_config(request: HttpRequest):
    """GET /api/shop/ton/config/ — returns TON pricing limitations."""
    product = Product.get_ton()
    ton_config = product.config

    price_per_ton = product.price_uzs
    min_ton = float(ton_config.min_quantity) if ton_config else 0.1
    max_ton = float(ton_config.max_quantity) if ton_config else 100.0

    return TonConfigOut(
        min_ton=min_ton,
        max_ton=max_ton,
        price_per_ton=price_per_ton,
    )