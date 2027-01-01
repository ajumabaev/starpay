"""Bind Fragment spending to the partner that owns an order.

Inside :func:`for_order` the Fragment client signs with the partner's TON seed and
never with main StarPay's. The Fragment session cookies stay StarPay's.
"""

from __future__ import annotations

import contextvars
from contextlib import contextmanager
from decimal import Decimal
from typing import Iterator


class Signer:
    """Stands in for ``models.Wallet``. An empty mnemonic means "cannot pay"."""

    fragment_phone = ""  # no auto-login while a partner seed is active

    def __init__(self, wallet, main) -> None:
        from .crypto import decrypt_text

        self.mnemonic = decrypt_text(wallet.mnemonic_encrypted) if wallet and wallet.mnemonic_encrypted else ""
        self.wallet_version = wallet.version if wallet else "V5R1"
        self.address = wallet.address if wallet else ""
        self.fragment_cookies = main.fragment_cookies if main else {}
        self.swap_execution_enabled = bool(main and main.swap_execution_enabled)

    def can_execute_swaps(self) -> bool:
        return bool(self.mnemonic) and self.swap_execution_enabled


_SIGNER: contextvars.ContextVar[Signer | None] = contextvars.ContextVar("partner_signer", default=None)


def current() -> Signer | None:
    return _SIGNER.get()


def _pick_wallet(partner, need_usdt: Decimal):
    from .partner_routing import wallet_balance

    wallets = [row for row in partner.wallets.all() if row.mnemonic_encrypted]
    for row in wallets:
        balance = wallet_balance(row.address)
        if balance is not None and balance >= need_usdt:
            return row
    # Still bound to the partner: the balance check then fails with an explicit error.
    return wallets[0] if wallets else None


@contextmanager
def for_order(order_id) -> Iterator[Signer | None]:
    """No-op for main StarPay orders."""
    from .models import BuyOrder, Wallet

    order = (
        BuyOrder.objects.filter(id=order_id, assigned_partner__isnull=False)
        .select_related("assigned_partner")
        .first()
    )
    if order is None:
        yield None
        return
    wallet = _pick_wallet(order.assigned_partner, Decimal(order.amount_usdt_cost or 0))
    signer = Signer(wallet, Wallet.objects.order_by("id").first())
    token = _SIGNER.set(signer)
    try:
        yield signer
    finally:
        _SIGNER.reset(token)
