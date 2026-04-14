from ninja import Schema
from typing import Optional


class UserMeOut(Schema):
    id: int
    username: str
    is_active: bool


class TgLoginIn(Schema):
    initData: str


class TgLoginOut(Schema):
    success: bool
    error: Optional[str] = None