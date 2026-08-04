"""Sync bridge around async fragment-api-py (Stars / future digital goods)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
from contextlib import contextmanager
from decimal import Decimal, InvalidOperation
from typing import Any

from django.conf import settings

from .exceptions import ClientError

logger = logging.getLogger(__name__)

FRAGMENT_PAYMENT_METHOD = "usdt_ton"
STARS_MIN = 50
STARS_MAX = 10_000_000


def _run(coro):
    """Run an async coroutine from sync Django/Celery code safely."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    result: dict[str, Any] = {}
    error: list[BaseException] = []

    def _target() -> None:
        try:
            result["value"] = asyncio.run(coro)
        except BaseException as exc:  # noqa: BLE001
            error.append(exc)

    thread = threading.Thread(target=_target, daemon=True)
    thread.start()
    thread.join()
    if error:
        raise error[0]
    return result.get("value")


def _map_fragment_error(exc: BaseException) -> ClientError:
    name = exc.__class__.__name__
    message = str(exc) or name
    if name in {"UserNotFoundError"}:
        return ClientError("INVALID_RECIPIENT", "Telegram user not found", 400)
    if name in {"CookieError", "VerificationError"}:
        return ClientError("FRAGMENT_AUTH_REQUIRED", "Fragment session expired — re-authenticate in admin", 503)
    if name in {"ConfigError"}:
        return ClientError("FRAGMENT_CONFIG", message[:200], 400)
    if name in {"WalletError", "TransactionError", "OperationError"}:
        return ClientError("FRAGMENT_FULFILL_FAILED", message[:200], 502)
    return ClientError("FRAGMENT_ERROR", message[:200], 502)


def _parse_usd(value: str | float | int | None) -> Decimal:
    raw = str(value or "0").replace("$", "").replace(",", "").strip()
    if not raw:
        return Decimal("0")
    try:
        return Decimal(raw)
    except (InvalidOperation, ValueError):
        return Decimal("0")


def _wallet_row():
    from .models import Wallet

    return Wallet.objects.order_by("id").first()


def is_configured() -> bool:
    wallet = _wallet_row()
    if wallet is None:
        return False
    return bool((wallet.mnemonic or "").strip())


def has_session() -> bool:
    wallet = _wallet_row()
    if wallet is None:
        return False
    return bool(wallet.fragment_cookies)


def execution_ready() -> bool:
    wallet = _wallet_row()
    if wallet is None:
        return False
    return bool(wallet.can_execute_swaps() and wallet.fragment_cookies)


def _client_kwargs(*, require_cookies: bool = False) -> dict[str, Any]:
    wallet = _wallet_row()
    if wallet is None or not (wallet.mnemonic or "").strip():
        raise ClientError("FRAGMENT_NOT_CONFIGURED", "Fragment wallet is not configured", 503)
    cookies = wallet.fragment_cookies
    if require_cookies and not cookies:
        raise ClientError("FRAGMENT_AUTH_REQUIRED", "Fragment session required — authenticate in admin", 503)
    version = (wallet.wallet_version or "V5R1").strip() or "V5R1"
    # Library expects V4R2 / V5R1.
    if version.upper() in {"W5", "V5", "V5R1"}:
        version = "V5R1"
    elif version.upper() in {"V4", "V4R2"}:
        version = "V4R2"
    kwargs: dict[str, Any] = {
        "seed": wallet.mnemonic.strip(),
        "wallet_version": version,
        "stats_enabled": False,
    }
    if cookies:
        kwargs["cookies"] = cookies
    return kwargs


async def _with_client(fn, *, client_kwargs: dict[str, Any]):
    from FragmentAPI import FragmentClient

    async with FragmentClient(**client_kwargs) as client:
        return await fn(client)


def _run_with_client(fn, *, require_cookies: bool = False):
    """Build Fragment client kwargs in sync context, then run ``fn(client)`` async."""
    kwargs = _client_kwargs(require_cookies=require_cookies)
    return _run(_with_client(fn, client_kwargs=kwargs))


@contextmanager
def _fragment_auth_compat_patch():
    """Make fragment-api-py auth work with tonutils 2.x / ton_core key types.

    Upstream ``_generate_proof`` still assumes:
    - ``from_mnemonic(client=None, ...)`` is valid
    - ``priv_key`` / ``pub_key`` are raw bytes / hex-able

    tonutils 2.x requires ``client.network`` for V5 wallets and returns
    ``PrivateKey`` / ``PublicKey`` objects (``.as_bytes`` / ``.as_hex``).
    """
    import base64
    import hashlib
    import struct
    import time
    from types import SimpleNamespace

    from FragmentAPI.types.constants import WALLET_CLASSES
    from FragmentAPI.utils import auth as fragment_auth
    from nacl.signing import SigningKey
    from ton_core import NetworkGlobalID

    dummy = SimpleNamespace(network=NetworkGlobalID.MAINNET)
    original = fragment_auth._generate_proof

    def _generate_proof(mnemonic, wallet_version, ton_proof_payload):
        wallet_cls = WALLET_CLASSES.get(
            wallet_version.upper(),
            WALLET_CLASSES["V5R1"],
        )
        wallet, pub_key, priv_key, _ = wallet_cls.from_mnemonic(
            client=dummy,
            mnemonic=" ".join(mnemonic) if isinstance(mnemonic, list) else mnemonic,
        )

        priv_bytes = bytes(getattr(priv_key, "as_bytes", None) or priv_key)
        if len(priv_bytes) > 32:
            priv_bytes = priv_bytes[:32]
        pub_hex = getattr(pub_key, "as_hex", None) or (
            pub_key.hex() if hasattr(pub_key, "hex") else bytes(pub_key).hex()
        )

        raw_address = wallet.address.to_str(is_user_friendly=False)
        workchain, addr_hash_hex = raw_address.split(":")

        state_init_boc = wallet.state_init.serialize().to_boc()
        state_init_b64 = base64.b64encode(state_init_boc).decode("utf-8")

        domain = "fragment.com"
        timestamp = int(time.time())
        domain_bytes = domain.encode("utf-8")
        payload_bytes = ton_proof_payload.encode("utf-8")

        msg = b"ton-proof-item-v2/"
        msg += struct.pack(">i", int(workchain))
        msg += bytes.fromhex(addr_hash_hex)
        msg += struct.pack("<I", len(domain_bytes))
        msg += domain_bytes
        msg += struct.pack("<Q", timestamp)
        msg += payload_bytes

        msg_hash = hashlib.sha256(msg).digest()
        sign_payload = b"\xff\xff" + b"ton-connect" + msg_hash
        final_hash = hashlib.sha256(sign_payload).digest()

        signing_key = SigningKey(priv_bytes)
        signature = signing_key.sign(final_hash).signature
        signature_b64 = base64.b64encode(signature).decode("utf-8")

        account_data = {
            "address": raw_address,
            "chain": "-239",
            "walletStateInit": state_init_b64,
            "publicKey": pub_hex,
        }
        device_data = {
            "platform": "android",
            "appName": "Tonkeeper",
            "appVersion": "26.04.3",
            "maxProtocolVersion": 2,
            "features": [
                "SendTransaction",
                {"name": "SignData", "types": ["text", "binary", "cell"]},
                {"name": "SendTransaction", "maxMessages": 255},
            ],
        }
        proof_data = {
            "timestamp": timestamp,
            "domain": {"lengthBytes": len(domain_bytes), "value": domain},
            "payload": ton_proof_payload,
            "signature": signature_b64,
        }
        return account_data, device_data, proof_data

    fragment_auth._generate_proof = _generate_proof
    try:
        yield
    finally:
        fragment_auth._generate_proof = original


def authenticate(*, phone: str | None = None) -> dict[str, str]:
    """Obtain Fragment cookies via TON wallet proof + Telegram phone/QR."""
    from FragmentAPI import FragmentClient

    wallet = _wallet_row()
    if wallet is None or not (wallet.mnemonic or "").strip():
        raise ClientError("FRAGMENT_NOT_CONFIGURED", "Fragment wallet is not configured", 503)
    version = (wallet.wallet_version or "V5R1").strip() or "V5R1"
    if version.upper() in {"W5", "V5", "V5R1"}:
        version = "V5R1"
    elif version.upper() in {"V4", "V4R2"}:
        version = "V4R2"
    phone_clean = (phone or wallet.fragment_phone or "").strip() or None
    seed = wallet.mnemonic.strip()

    async def _auth():
        with _fragment_auth_compat_patch():
            return await FragmentClient.authenticate(
                seed=seed,
                wallet_version=version,
                phone=phone_clean,
                print_qr=False,
            )

    try:
        cookies = _run(_auth())
    except ClientError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _map_fragment_error(exc) from exc

    if not isinstance(cookies, dict) or not cookies:
        raise ClientError("FRAGMENT_AUTH_FAILED", "Fragment authentication returned no cookies", 502)

    wallet.set_fragment_cookies(cookies)
    if phone_clean:
        wallet.fragment_phone = phone_clean
    from django.utils import timezone

    wallet.fragment_authenticated_at = timezone.now()
    wallet.save(
        update_fields=[
            "fragment_cookies_encrypted",
            "fragment_phone",
            "fragment_authenticated_at",
            "updated_at",
        ]
    )
    return cookies


def get_wallet_balances() -> dict[str, Decimal]:
    async def _fn(client):
        info = await client.get_wallet()
        return {
            "balance_ton": Decimal(str(getattr(info, "balance_ton", 0) or 0)),
            "balance_usdt": Decimal(str(getattr(info, "balance_usdt", 0) or 0)),
        }

    try:
        return _run_with_client(_fn, require_cookies=False)
    except ClientError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _map_fragment_error(exc) from exc


def get_stars_usd_price(quantity: int) -> Decimal:
    """USD price for a Stars quantity (Fragment Full Mode)."""
    qty = int(quantity)
    if qty < STARS_MIN or qty > STARS_MAX:
        raise ClientError(
            "AMOUNT_OUT_OF_RANGE",
            f"Stars amount must be between {STARS_MIN} and {STARS_MAX}",
            400,
        )

    async def _fn(client):
        price = await client.get_stars_price(qty)
        return _parse_usd(getattr(price, "usd_price", None))

    try:
        usd = _run_with_client(_fn, require_cookies=True)
    except ClientError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _map_fragment_error(exc) from exc

    if usd <= 0:
        raise ClientError("QUOTE_UNAVAILABLE", "Fragment returned an empty Stars price", 503)
    return usd.quantize(Decimal("0.000001"))


def validate_stars_recipient(username: str) -> dict[str, Any]:
    """Resolve a Telegram Stars recipient via Fragment (name + photo).

    Fragment intermittently returns empty payloads (e.g. Cloudflare 522) for
    valid usernames — we retry and try both ``@user`` / ``user`` query forms.
    """
    handle = normalize_username(username)
    # Premium-service always queries with @; bare handle also works when healthy.
    queries = (f"@{handle}", handle)

    async def _fn(client):
        import httpx
        from FragmentAPI.types.constants import STARS_PAGE
        from FragmentAPI.utils.http import build_headers, fetch_fragment_hash, post_FragmentAPI

        cookies = client._require_cookies()
        headers = build_headers(STARS_PAGE)
        last_fragment_error = ""

        for attempt in range(3):
            try:
                fragment_hash = await fetch_fragment_hash(
                    cookies,
                    headers,
                    STARS_PAGE,
                    client.timeout,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Fragment hash fetch failed (attempt %s): %s", attempt + 1, exc)
                if attempt < 2:
                    await asyncio.sleep(0.4 * (attempt + 1))
                    continue
                raise

            async with httpx.AsyncClient(cookies=cookies, timeout=client.timeout) as session:
                for query in queries:
                    try:
                        result = await post_FragmentAPI(
                            session,
                            fragment_hash,
                            headers,
                            {
                                "method": "searchStarsRecipient",
                                "query": query,
                                "quantity": "",
                            },
                        )
                    except Exception as exc:  # noqa: BLE001
                        logger.warning(
                            "Fragment searchStarsRecipient failed for %s (attempt %s): %s",
                            query,
                            attempt + 1,
                            exc,
                        )
                        last_fragment_error = str(exc)[:200]
                        continue

                    if not isinstance(result, dict):
                        continue

                    err = str(result.get("error") or "").strip()
                    if err:
                        last_fragment_error = err
                        # Hard "not a user" from Fragment — try alternate query form.
                        continue

                    found = result.get("found") or {}
                    recipient = found.get("recipient") or ""
                    if not recipient:
                        # Empty payload (often after 5xx / CF blips) — retry.
                        continue

                    photo_html = found.get("photo") or ""
                    photo_match = re.search(r'src="([^"]+)"', photo_html)
                    photo_url = photo_match.group(1) if photo_match else None
                    if photo_url and photo_url.startswith("//"):
                        photo_url = f"https:{photo_url}"

                    return {
                        "username": handle,
                        "name": (found.get("name") or "").strip(),
                        "recipient": recipient,
                        "photo_url": photo_url,
                        "myself": bool(found.get("myself")),
                    }

            if attempt < 2:
                await asyncio.sleep(0.45 * (attempt + 1))

        if last_fragment_error:
            logger.info(
                "Fragment recipient lookup failed for @%s: %s",
                handle,
                last_fragment_error,
            )
        return None

    try:
        found = _run_with_client(_fn, require_cookies=True)
    except ClientError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _map_fragment_error(exc) from exc

    if not found:
        raise ClientError("INVALID_RECIPIENT", "Telegram user not found", 400)
    return found


def purchase_stars(*, username: str, quantity: int) -> dict[str, Any]:
    handle = normalize_username(username)
    qty = int(quantity)
    # Fragment purchase path is more reliable with the @ prefix (premium-service).
    fragment_username = f"@{handle}"

    async def _fn(client):
        result = await client.purchase_stars(
            fragment_username,
            qty,
            show_sender=True,
            payment_method=FRAGMENT_PAYMENT_METHOD,
        )
        return {
            "transaction_id": getattr(result, "transaction_id", "") or "",
            "username": getattr(result, "username", handle) or handle,
            "amount": int(getattr(result, "amount", qty) or qty),
            "payment_method": getattr(result, "payment_method", FRAGMENT_PAYMENT_METHOD),
            "raw_type": result.__class__.__name__,
        }

    try:
        return _run_with_client(_fn, require_cookies=False)
    except ClientError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _map_fragment_error(exc) from exc


def normalize_username(value: str) -> str:
    handle = (value or "").strip().lstrip("@")
    if not handle or len(handle) < 5 or len(handle) > 32:
        raise ClientError("INVALID_RECIPIENT", "Enter a valid Telegram username", 400)
    if not handle.replace("_", "").isalnum():
        raise ClientError("INVALID_RECIPIENT", "Enter a valid Telegram username", 400)
    if not handle[0].isalpha():
        raise ClientError("INVALID_RECIPIENT", "Enter a valid Telegram username", 400)
    return handle


def cookies_json_safe(cookies: dict[str, str] | None) -> str:
    return json.dumps(cookies or {}, separators=(",", ":"), sort_keys=True)
