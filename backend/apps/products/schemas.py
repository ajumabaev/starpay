from ninja import Schema
from typing import List


class PackageOut(Schema):
    id: int
    amount: int
    price: int


class StarsConfigOut(Schema):
    min_stars: int
    max_stars: int
    price_per_star: int
    packages: List[PackageOut]


class TonConfigOut(Schema):
    min_ton: float
    max_ton: float
    price_per_ton: int