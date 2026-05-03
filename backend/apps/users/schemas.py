from typing import Optional

from ninja import Schema


class UserMeOut(Schema):
    id: int
    username: str
    is_active: bool
    language: Optional[str] = None


class LanguageUpdateIn(Schema):
    language: str


class TgLoginIn(Schema):
    initData: str


class TgLoginOut(Schema):
    success: bool
    error: Optional[str] = None


class RanksOut(Schema):
    completed_orders_count: int
    current_percentage: float
    next_percentage: float
    claimable_self_stars: int


class FriendItemOut(Schema):
    id: int
    telegram_id: str
    username: Optional[str] = None
    first_name: Optional[str] = None
    completed_orders: int
    claimable_stars: int
    activeness_level: int = 0


class ReferrerOut(Schema):
    id: int
    telegram_id: str
    username: Optional[str] = None
    first_name: Optional[str] = None
    claimable_stars: int = 0
    completed_orders: int = 0
    max_orders: int = 8


class ReferralSummaryOut(Schema):
    percentage: float
    level: str
    active_friends_count: int
    days_since_last_newbie: Optional[int] = None


class ReferralOut(Schema):
    referral_code: str
    bot_username: str
    claimable_invited_stars: int
    referred_by: Optional[ReferrerOut] = None
    referrer_max_pct: float = 10.0
    summary: ReferralSummaryOut
    friends: list[FriendItemOut]


class RankCategoryItem(Schema):
    id: int
    telegram_id: str
    score: int


class LeaderboardsOut(Schema):
    buyers: list[RankCategoryItem]
    referrers: list[RankCategoryItem]
    earners: list[RankCategoryItem]
    weekly: list[RankCategoryItem]
    me: dict


class ClaimIn(Schema):
    types: list[str] = ["self", "invited", "referral"]
    invited_ids: Optional[list[int]] = None
    username: Optional[str] = None


class ClaimOut(Schema):
    total_claimed: int
    claimed: dict
    payout_order_id: Optional[int]
    error: Optional[str] = None
