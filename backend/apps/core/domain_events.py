"""Domain event names for realtime SSE.

Backend emits structured state changes only — no toast copy, titles, or UI hints.
The frontend maps ``event`` → refresh / toast / navigation.
"""

from __future__ import annotations

ORDER_STATUS_CHANGED = "order.status_changed"
TREASURY_BALANCE_CHANGED = "treasury.balance_changed"
WALLET_BALANCE_CHANGED = "wallet.balance_changed"
