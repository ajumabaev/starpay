"""Offline TON address derivation from a mnemonic (multiple wallet versions)."""

from __future__ import annotations

from typing import NamedTuple
from unittest.mock import MagicMock


class DerivedAddress(NamedTuple):
    version: str
    address: str

    @property
    def label(self) -> str:
        from .masking import mask_ton_address

        return f"{self.version} · {mask_ton_address(self.address)}"


def _non_bounceable(address: str) -> str:
    return (address or "").strip()


def addresses_equal(a: str, b: str) -> bool:
    """Compare TON addresses ignoring EQ/UQ (bounceable) encoding differences."""
    left = (a or "").strip()
    right = (b or "").strip()
    if not left or not right:
        return False
    if left == right:
        return True
    try:
        from pytoniq_core import Address as PytoniqAddress

        return PytoniqAddress(left) == PytoniqAddress(right)
    except Exception:  # noqa: BLE001
        pass
    try:
        from tonsdk.utils import Address as TonsdkAddress

        return TonsdkAddress(left).to_string(False) == TonsdkAddress(right).to_string(False)
    except Exception:  # noqa: BLE001
        return False


def _derive_w5r1(words: list[str]) -> str | None:
    """Tonkeeper W5 (Wallet V5R1, mainnet). tonsdk has no v5 — use tonutils offline."""
    try:
        from tonutils.contracts.wallet.versions.v5 import NetworkGlobalID, WalletV5R1
    except ImportError:
        return None

    client = MagicMock()
    client.network = NetworkGlobalID.MAINNET
    try:
        wallet, *_rest = WalletV5R1.from_mnemonic(client, words, validate=True)
        return wallet.address.to_str(
            is_user_friendly=True,
            is_url_safe=True,
            is_bounceable=False,
        )
    except Exception:  # noqa: BLE001
        # Retry without BIP39 checksum — some legacy seeds still work in Tonkeeper.
        try:
            wallet, *_rest = WalletV5R1.from_mnemonic(client, words, validate=False)
            return wallet.address.to_str(
                is_user_friendly=True,
                is_url_safe=True,
                is_bounceable=False,
            )
        except Exception:  # noqa: BLE001
            return None


def derive_addresses(mnemonic: str) -> list[DerivedAddress]:
    """Return user-friendly non-bounceable addresses for common Tonkeeper wallet versions."""
    words = [w for w in (mnemonic or "").strip().split() if w]
    if len(words) < 12:
        return []

    out: list[DerivedAddress] = []
    seen: set[str] = set()

    w5 = _derive_w5r1(words)
    if w5:
        seen.add(w5)
        out.append(DerivedAddress(version="W5", address=w5))

    try:
        from tonsdk.contract.wallet import WalletVersionEnum, Wallets
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("tonsdk is required for wallet address derivation") from exc

    versions = (
        ("v4r2", WalletVersionEnum.v4r2),
        ("v4r1", WalletVersionEnum.v4r1),
        ("v3r2", WalletVersionEnum.v3r2),
        ("v3r1", WalletVersionEnum.v3r1),
    )
    for name, version in versions:
        try:
            _mnemonics, _pub, _priv, wallet = Wallets.from_mnemonics(words, version, 0)
            address = _non_bounceable(wallet.address.to_string(True, True, False))
        except Exception:  # noqa: BLE001
            continue
        if not address or address in seen:
            continue
        seen.add(address)
        out.append(DerivedAddress(version=name, address=address))
    return out


def address_choices(mnemonic: str) -> list[tuple[str, str]]:
    return [(item.address, item.label) for item in derive_addresses(mnemonic)]


def resolve_wallet_version(mnemonic: str, address: str) -> str | None:
    """Return wallet version whose derived address matches ``address``, or None."""
    target = (address or "").strip()
    if not target or not (mnemonic or "").strip():
        return None
    for item in derive_addresses(mnemonic):
        if addresses_equal(item.address, target):
            return item.version
    return None
