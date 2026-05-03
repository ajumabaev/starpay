from ninja import Schema
from typing import Optional
from datetime import datetime


class OrderLineOut(Schema):
    recipient: str
    quantity: float
    price: float
    product_type: str = "star"


class OrderOut(Schema):
    id: int
    status: str
    created_at: datetime
    expires_at: datetime
    line: OrderLineOut
    payment_amount: float
    payment_card_number: str
    payment_card_holder: str


class OrderCreateIn(Schema):
    product_type: str = "star"
    recipient: str
    quantity: float
    product_id: Optional[int] = None


class OrderCancelIn(Schema):
    pass