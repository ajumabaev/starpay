from ninja import Schema
from typing import Optional
from datetime import datetime
from uuid import UUID


class CardOut(Schema):
    number_masked: str
    holder_name: str
    is_active: bool


class TransactionOut(Schema):
    external_id: UUID
    amount: float
    method: str
    status: str
    created_at: datetime
    confirmed_at: datetime
