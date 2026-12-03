"""Purchase visibility — always public (no user opt-out in Mini App)."""

from __future__ import annotations


def purchases_are_public(_user=None) -> bool:
    """Channel purchase logs and leaderboards always include eligible orders."""
    return True


def user_privacy_payload() -> dict[str, bool]:
    """Serialized /me privacy fields — always visible for API clients."""
    return {
        "privacy_transparent": True,
        "privacy_show_channel": True,
        "privacy_show_leaderboard": True,
        "privacy_show_purchases_stars": True,
        "privacy_show_purchases_premium": True,
        "privacy_show_purchases_gifts": True,
        "privacy_show_purchases_nft": True,
    }