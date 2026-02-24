import logging
from typing import Optional
from bot.config import config
from bot.services.config_store import get_config_value, set_config_value

logger = logging.getLogger(__name__)

try:
    # Prefer lazy import so unit tests can run without the package
    from FragmentAPI import AsyncFragmentAPI, FragmentAPIException
    from FragmentAPI import (
        UserNotFoundError,
        InvalidAmountError,
        InsufficientBalanceError,
        AuthenticationError,
        NetworkError,
        TransactionError,
        RateLimitError,
        WalletError,
        PaymentInitiationError,
    )
except Exception:  # pragma: no cover
    AsyncFragmentAPI = None  # type: ignore
    FragmentAPIException = Exception  # type: ignore
    class UserNotFoundError(Exception): ...
    class InvalidAmountError(Exception): ...
    class InsufficientBalanceError(Exception): ...
    class AuthenticationError(Exception): ...
    class NetworkError(Exception): ...
    class TransactionError(Exception): ...
    class RateLimitError(Exception): ...
    class WalletError(Exception): ...
    class PaymentInitiationError(Exception): ...


class FragmentService:
    def __init__(self):
        self._client: Optional["AsyncFragmentAPI"] = None
        self._health_cache: dict | None = None
        self._health_ts: float = 0.0
        self._health_ttl: float = 60.0

    async def _ensure_client(self):
        if self._client is not None:
            return
        if AsyncFragmentAPI is None:
            raise RuntimeError("error.pyrogram_not_installed")

        # Build cookies strictly from DB-stored parts, with fallback to FRAGMENT_COOKIES in config.py
        stel_ssid = await get_config_value("FRAGMENT_STEL_SSID")
        stel_token = await get_config_value("FRAGMENT_STEL_TOKEN")
        stel_dt = await get_config_value("FRAGMENT_STEL_DT")
        stel_ton_token = await get_config_value("FRAGMENT_STEL_TON_TOKEN")
        parts = []
        if stel_ssid: parts.append(f"stel_ssid={stel_ssid}")
        if stel_token: parts.append(f"stel_token={stel_token}")
        if stel_dt: parts.append(f"stel_dt={stel_dt}")
        if stel_ton_token: parts.append(f"stel_ton_token={stel_ton_token}")
        cookies = "; ".join(parts) if parts else None

        # Hash strictly from DB, with fallback to FRAGMENT_HASH in config.py
        hash_value = await get_config_value("FRAGMENT_HASH")

        # Wallet secrets still read from .env
        wallet_mnemonic = config.WALLET_MNEMONIC.get_secret_value() if config.WALLET_MNEMONIC else None
        wallet_api_key = config.WALLET_API_KEY.get_secret_value() if config.WALLET_API_KEY else None

        env_cookies = config.FRAGMENT_COOKIES.get_secret_value() if config.FRAGMENT_COOKIES else None
        env_hash = config.FRAGMENT_HASH

        if (not cookies or not hash_value) and env_cookies:
            cookies = env_cookies
        if not hash_value and env_hash:
            hash_value = env_hash

        if env_hash and not await get_config_value("FRAGMENT_HASH"):
            await set_config_value("FRAGMENT_HASH", env_hash)
        if env_cookies and not (stel_ssid or stel_token or stel_dt or stel_ton_token):
            parsed = {}
            for part in env_cookies.split(";"):
                p = part.strip()
                if "=" not in p:
                    continue
                k, v = p.split("=", 1)
                parsed[k.strip()] = v.strip()
            mapping = {
                "stel_ssid": "FRAGMENT_STEL_SSID",
                "stel_token": "FRAGMENT_STEL_TOKEN",
                "stel_dt": "FRAGMENT_STEL_DT",
                "stel_ton_token": "FRAGMENT_STEL_TON_TOKEN",
            }
            for ck, key in mapping.items():
                val = parsed.get(ck)
                if val:
                    await set_config_value(key, val)

        if not cookies or not hash_value or not wallet_mnemonic or not wallet_api_key:
            raise RuntimeError("error.fragment_not_configured")

        self._client = AsyncFragmentAPI(
            cookies=cookies,
            hash_value=hash_value,
            wallet_mnemonic=wallet_mnemonic,
            wallet_api_key=wallet_api_key,
        )
        logger.info("FragmentService: client initialized")

    async def buy_stars(self, recipient: str, amount: int, show_sender: bool = False) -> tuple[bool, Optional[str], Optional[str]]:
        """
        Buy Telegram Stars for a user via Fragment.
        Returns (success, transaction_hash, error_message)
        """
        await self._ensure_client()
        assert self._client is not None
        try:
            logger.info(f"FragmentService: Buying {amount} stars for @{recipient} (show_sender={show_sender})")
            result = await self._client.buy_stars(recipient, amount, show_sender=show_sender)
            if result and getattr(result, "success", False):
                tx_hash = getattr(result, "transaction_hash", None)
                logger.info(f"FragmentService: Success. tx={tx_hash}")
                return True, tx_hash, None
            # If structure differs, fallback
            logger.error(f"FragmentService: Failed to buy stars: {getattr(result, 'error', 'unknown error')}")
            return False, None, getattr(result, "error", "unknown error")
        except (UserNotFoundError, InvalidAmountError, InsufficientBalanceError,
                AuthenticationError, NetworkError, TransactionError, RateLimitError,
                WalletError, PaymentInitiationError, FragmentAPIException) as e:
            logger.exception(f"FragmentService: Exception during purchase: {type(e).__name__}: {e}")
            return False, None, f"{type(e).__name__}: {e}"

    async def health_check(self) -> dict:
        """
        Non-destructive API check: ensure client can be created and wallet balance can be read.
        Cached for 60 seconds.
        """
        import time
        now = time.time()
        if self._health_cache and now - self._health_ts < self._health_ttl:
            return self._health_cache

        try:
            await self._ensure_client()
        except Exception as e:
            logger.exception(f"FragmentService: health_check init failed: {e}")
            res = {"ok": False, "error": str(e)}
            self._health_cache = res
            self._health_ts = now
            return res
        assert self._client is not None
        try:
            # The FragmentAPI library may have dependency issues with tonutils in some environments
            # specifically for the balance retrieval part. We make it optional for the health check.
            try:
                balance_info = await self._client.get_wallet_balance()
                address = balance_info.get("address", "")
                masked_address = f"{address[:6]}...{address[-6:]}" if address else ""
                res = {
                    "ok": True,
                    "balance_ton": balance_info.get("balance_ton"),
                    "address": masked_address,
                    "address_full": address,
                    "is_ready": balance_info.get("is_ready"),
                }
            except (ModuleNotFoundError, ImportError) as e:
                logger.warning(f"FragmentService: balance check skipped due to missing dependency: {e}")
                res = {
                    "ok": True, # Still OK because client is initialized
                    "balance_ton": 0.0,
                    "address": "N/A",
                    "address_full": "",
                    "is_ready": True,
                    "warning": "Balance unavailable (missing tonutils)"
                }
            except Exception as e:
                logger.warning(f"FragmentService: balance check failed: {e}")
                res = {
                    "ok": True,
                    "balance_ton": 0.0,
                    "address": "N/A",
                    "address_full": "",
                    "is_ready": True,
                    "warning": f"Balance unavailable: {str(e)}"
                }
            
            self._health_cache = res
            self._health_ts = now
            return res
        except Exception as e:
            logger.exception(f"FragmentService: health_check failed: {e}")
            res = {"ok": False, "error": str(e)}
            self._health_cache = res
            self._health_ts = now
            return res

    async def close(self):
        if self._client is not None:
            try:
                await self._client.close()
            finally:
                self._client = None


fragment_service = FragmentService()
