"""Which order freezes a partner may lift.

Audit of freeze origins:

soft (partner may unfreeze)
    - source ``partner``: the partner's own hold
    - source ``system`` + a wallet funding code: nothing was sent, funding the wallet fixes it

critical (StarPay admin only) - everything else, including
    - source ``risk_engine``: risk, new-account, amount and volume holds
    - source ``admin``: manual StarPay holds and account-wide freezes
    - ``USER_BLOCKED``, ``ACCOUNT_FROZEN``, ``RISK_HOLD``
    - ``LIVE_EXECUTION_REQUIRED`` (kill switch), ``PARTNER_PRODUCT_UNSUPPORTED``
    - Fragment and payout errors, where a send may already have happened

Unknown codes are critical.
"""

from __future__ import annotations

FREEZE_SOURCE_PARTNER = "partner"
FREEZE_CODE_PARTNER = "PARTNER_FREEZE"

SOFT_SYSTEM_CODES = frozenset(
    {
        "TREASURY_NOT_FUNDED",
        "INSUFFICIENT_TREASURY",
        "TREASURY_BALANCE_UNKNOWN",
        "PARTNER_WALLET_UNAVAILABLE",
    }
)


def is_soft(code: str, source: str) -> bool:
    if source == FREEZE_SOURCE_PARTNER:
        return True
    return source == "system" and code in SOFT_SYSTEM_CODES


def partner_can_unfreeze(order) -> bool:
    return order.status == "frozen" and is_soft(order.freeze_code, order.freeze_source)
