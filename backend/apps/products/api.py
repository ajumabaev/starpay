from django.http import HttpRequest
from ninja import Router
from constance import config

from .models import Product
from .schemas import StarsConfigOut, PackageOut

router = Router(tags=["Shop"])

MIN_STARS = 50
MAX_STARS = 3000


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
    price_per_star = product.price_uzs

    packages = _generate_packages(MIN_STARS, MAX_STARS, price_per_star)

    return StarsConfigOut(
        min_stars=MIN_STARS,
        max_stars=MAX_STARS,
        price_per_star=price_per_star,
        packages=packages,
    )