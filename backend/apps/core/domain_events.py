"""Domain event names for realtime SSE.

Backend emits structured state changes only — no toast copy, titles, or UI hints.
The frontend maps ``event`` → refresh / toast / navigation.
"""

from __future__ import annotations

ORDER_STATUS_CHANGED = "order.status_changed"
TREASURY_BALANCE_CHANGED = "treasury.balance_changed"
WALLET_BALANCE_CHANGED = "wallet.balance_changed"
REWARD_BALANCE_CHANGED = "reward.balance_changed"
REWARD_CLAIMED = "reward.claimed"
SUBSCRIPTION_STATUS_CHANGED = "subscription.status_changed"
CRYPTO_OPERATION_STATUS_CHANGED = "crypto.operation_status_changed"
INVENTORY_CHANGED = "inventory.changed"
SPEND_GIFT_CLAIM_STATUS_CHANGED = "spend_gift.claim_status_changed"
GIVEAWAY_TICKETS_CREDITED = "giveaway.tickets_credited"
GIVEAWAY_TICKETS_SPENT = "giveaway.tickets_spent"
GIVEAWAY_COMPLETED = "giveaway.completed"
GIVEAWAY_CANCELLED = "giveaway.cancelled"
LEADERBOARD_UPDATED = "leaderboard.updated"
OPS_ORDER_CHANGED = "ops.order_changed"
OPS_CUSTOMER_CHANGED = "ops.customer_changed"
