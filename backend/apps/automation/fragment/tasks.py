from .client import get_fragment_api
from django.core.cache import cache

import logging
from django.conf import settings
from playwright.sync_api import sync_playwright
from apps.automation.fragment.client import _BROWSER_HEADERS

from .exceptions import InsufficientBalanceError
from django.utils.translation import gettext_lazy as _
from apps.bot.utils import notify_staff_error_sync, NotificationKeyboard

logger = logging.getLogger(__name__)

def validate_username_task(username: str):
    """Validate username and return recipient address and name."""
    api = get_fragment_api(sync=True)
    try:
        result = api.get_recipient_stars(username)
        if not result or not getattr(result, 'found', False):
            raise ValueError('Invalid username or recipient not found')
        # Cache the recipient address for this username (normalized to lowercase)
        cache.set(f"validated_username:{username.lower()}", {
            'recipient': result.recipient,
            'name': result.name,
            'found': result.found,
            'photo_url': getattr(result, 'avatar', None)
        }, timeout=600)  # 10 minutes
        return {
            'recipient': result.recipient,
            'name': result.name,
            'found': result.found,
            'photo_url': getattr(result, 'avatar', None)
        }
    finally:
        api.close()

def buy_stars_task(recipient_username: str, amount: int, recipient_address: str = None):
    """Buy stars for the given recipient username.
    
    Args:
        recipient_username: Telegram username to send stars to
        amount: Number of stars to buy
        recipient_address: Optional fragment address for the recipient (for future use)
    
    Returns:
        True if stars were successfully sent, False otherwise
    """
    amount = int(amount)

    # Pre-flight check: give a clear actionable error when credentials are incomplete
    # before handing off to the API layer whose error messages are less informative.
    from apps.automation.models import FragmentAccount
    account = FragmentAccount.objects.filter(is_active=True).first()
    if not account:
        inactive = FragmentAccount.objects.filter(is_authorized=True).first()
        if inactive and not inactive.stel_ton_token:
            raise ValueError(
                "Fragment account is missing stel_ton_token. "
                "Go to Django Admin → Fragment Accounts → Connect TON to reconnect the TON wallet."
            )
        raise ValueError(
            "No active Fragment account found. "
            "Go to Django Admin → Fragment Accounts and ensure an account is active and fully authenticated."
        )

    api = get_fragment_api(sync=True)
    try:
        result = api.buy_stars(recipient_username, amount)
        
        if getattr(result, 'success', False) is False:
            error_msg = getattr(result, 'error', 'Purchase failed without error message')
            # Check if it's an insufficient balance error
            if 'insufficient balance' in error_msg.lower():
                raise InsufficientBalanceError(error_msg)
            raise ValueError(error_msg)
        # Explicitly return True on success (ensure boolean value)
        return bool(getattr(result, 'success', False))
    except InsufficientBalanceError as e:
        logger.error("Insufficient balance in Fragment wallet")
        
        # Get wallet address from active Wallet
        from apps.wallet.models import Wallet
        wallet = Wallet.objects.filter(is_active=True).first()
        wallet_address = wallet.address
        
        if not wallet_address:
            logger.error("No active wallet with address found for insufficient balance notification")
        
        # Create TopUp keyboard with TonKeeper link using actual wallet address
        tonkeeper_deeplink = f"https://app.tonkeeper.com/transfer/{wallet_address}"
        
        keyboard = NotificationKeyboard.link_buttons({
            "💰 Top Up Wallet": tonkeeper_deeplink
        })
        
        # Format recipient with Telegram link  
        recipient_link = f"https://t.me/{recipient_username.lstrip('@').lower()}"
        recipient_display = f"@{recipient_username.lstrip('@')} → {recipient_link}"
        
        # Notify admins with TopUp button and recipient link
        try:
            notify_staff_error_sync(
                str(_('Insufficient Fragment Wallet Balance')),
                {
                    str(_('Recipient')): recipient_display,
                    str(_('Amount Needed')): f"{amount} stars",
                    str(_('Action')): str(_('Please top up the Fragment wallet to continue'))
                },
                error_code="INSUFFICIENT_BALANCE",
                keyboard=keyboard,
                wait=False
            )
        except Exception:
            logger.exception("Failed to send insufficient balance notification")
        
        raise
    except Exception as e:
        logger.error("Error in buy_stars_task: %s", e)
        
        # Format recipient with Telegram link
        recipient_link = f"https://t.me/{recipient_username.lstrip('@').lower()}"
        recipient_display = f"@{recipient_username.lstrip('@')} → {recipient_link}"
        
        # Notify admins of the error with recipient link
        try:
            notify_staff_error_sync(
                "Star Purchase Failed",
                {
                    "Recipient": recipient_display,
                    "Amount": f"{amount} stars",
                    "Error": str(e)
                },
                error_code="BUY_STARS_ERROR",
                wait=False
            )
        except Exception:
            logger.exception("Failed to send Fragment purchase error notification")
        
        raise
    finally:
        api.close()
        
def update_star_cost_usd_from_fragment():
    """
    Fetch the current USD price and number of stars from the Fragment web page, calculate per-star USD price, and update settings or cache.
    Uses robust Playwright context and DOM querying as in client.py.
    """
    FRAGMENT_STARS_BUY_URL = "https://fragment.com/stars/buy"
    try:
        from apps.automation.models import FragmentAccount
        from django.core.exceptions import ObjectDoesNotExist
        try:
            fragment_account = FragmentAccount.objects.get(is_active=True)
        except ObjectDoesNotExist:
            raise RuntimeError("No active FragmentAccount found in the database.")
        if not fragment_account.browser_state:
            raise RuntimeError("Active FragmentAccount does not have a browser_state.")

        # Connect to the Browserless microservice via CDP WebSocket.
        # The browser_state dict is passed directly — no temp file needed.
        from django.conf import settings
        _ws_base = getattr(settings, 'BROWSERLESS_URL')
        _ws_token = getattr(settings, 'BROWSERLESS_TOKEN')
        ws_endpoint = f"{_ws_base}?token={_ws_token}" if _ws_token else _ws_base

        with sync_playwright() as p:
            browser = p.chromium.connect_over_cdp(ws_endpoint)
            context = browser.new_context(
                user_agent=_BROWSER_HEADERS["User-Agent"],
                device_scale_factor=2,
                permissions=['clipboard-read', 'clipboard-write'],
                locale="en-US",
                storage_state=fragment_account.browser_state,
            )
            page = context.new_page()
            page.goto(FRAGMENT_STARS_BUY_URL, timeout=30000)

            # Wait for the price radio buttons to load
            page.wait_for_selector('.tm-form-radio-item-wrap', timeout=10000)

            # Use Playwright selectors to extract the first stars and USD price
            radio_item = page.query_selector('.tm-form-radio-item-wrap')
            if not radio_item:
                logger.error("Could not find .tm-form-radio-item-wrap on Fragment page")
                browser.close()
                return False

            # Extract stars
            stars_label = radio_item.query_selector('.tm-radio-label')
            if not stars_label:
                logger.error("Could not find .tm-radio-label inside radio_item")
            stars_text = stars_label.inner_text() if stars_label else ''
            import re
            stars_match = re.search(r'(\d+)\s*Stars', stars_text)
            stars = int(stars_match.group(1)) if stars_match else 0

            # Extract USD price
            usd_label = radio_item.query_selector('.tm-radio-desc.wide-only')
            if not usd_label:
                logger.error("Could not find .tm-radio-desc.wide-only inside radio_item")
            usd_text = usd_label.inner_text() if usd_label else ''
            usd_match = re.search(r'\$(\d+\.\d+)', usd_text)
            usd_value = float(usd_match.group(1)) if usd_match else 0.0

            browser.close()

            if not stars or not usd_value:
                logger.error("Could not extract stars or USD price")
                return False
            usd_per_star = usd_value / stars

            # Store in Django cache or settings as needed
            from django.core.cache import cache
            cache.set('STAR_COST_USD', usd_per_star, timeout=3600)  # 1 hour
            # Set 2% commission value in cache as STAR_COST_USD_COMMISSION
            commission = round(usd_per_star * 1.02, 6)
            cache.set('STAR_COST_USD_COMMISSION', commission, timeout=3600)
            return usd_per_star
    except Exception:
        logger.exception("Failed to fetch STAR_COST_USD from Fragment")
        return False

def health_check_task():
    """
    Health check task for Fragment wallet - retrieves balance and wallet address.
    Used by the /balance bot command to display wallet status.
    
    Returns:
        dict: Contains balance_ton, address_full, and optional warning if balance is low
    """
    from apps.wallet.models import Wallet
    from apps.automation.models import FragmentAccount
    
    health_data = {
        "balance_ton": None,
        "address_full": None,
        "warning": None
    }
    
    try:
        # Get active wallet address
        wallet = Wallet.objects.filter(is_active=True).first()
        if wallet:
            health_data["address_full"] = wallet.address
        
        # Get Fragment API and check balance
        api = get_fragment_api(sync=True)
        try:
            result = api.get_wallet_balance()
            logger.debug(f"get_wallet_balance() returned: {result} (type: {type(result).__name__})")
            
            if result is None:
                logger.warning("get_wallet_balance() returned None")
                health_data["warning"] = "Wallet balance unavailable (API returned None)"
            elif isinstance(result, dict):
                logger.debug(f"Result keys: {result.keys()}")
                # Check balance_ton first, then balance, avoiding falsy value issue with 0.0
                balance = result.get('balance_ton') if result.get('balance_ton') is not None else result.get('balance')
                if balance is not None:
                    try:
                        health_data["balance_ton"] = float(balance)
                        
                        # Add warning if balance is low (less than 5 TON)
                        if float(balance) < 5.0:
                            health_data["warning"] = f"⚠️ Low balance: {health_data['balance_ton']:.2f} TON (minimum recommended: 5 TON)"
                    except (ValueError, TypeError) as parse_err:
                        logger.warning(f"Could not parse balance value: {balance}, {parse_err}")
                        health_data["warning"] = "Could not parse wallet balance"
                else:
                    logger.warning(f"No balance keys in response: {list(result.keys())}")
                    health_data["warning"] = "No balance information in API response"
            elif isinstance(result, (int, float)):
                # Sometimes API might return balance directly as a number
                try:
                    health_data["balance_ton"] = float(result)
                    if float(result) < 5.0:
                        health_data["warning"] = f"⚠️ Low balance: {health_data['balance_ton']:.2f} TON"
                except (ValueError, TypeError) as parse_err:
                    logger.warning(f"Could not parse numeric balance: {result}, {parse_err}")
                    health_data["warning"] = "Could not parse wallet balance"
            else:
                # Try to get balance as object attribute
                try:
                    balance = getattr(result, 'balance_ton', None) or getattr(result, 'balance', None)
                    if balance is not None:
                        health_data["balance_ton"] = float(balance)
                        if float(balance) < 5.0:
                            health_data["warning"] = f"⚠️ Low balance: {health_data['balance_ton']:.2f} TON"
                    else:
                        logger.warning(f"Result object has no balance attributes: {dir(result)}")
                        health_data["warning"] = "Could not find balance in API response"
                except Exception as attr_err:
                    logger.warning(f"Error accessing balance as object attribute: {attr_err}")
                    health_data["warning"] = f"Error reading balance: {str(attr_err)}"
        finally:
            api.close()
            
    except Exception as e:
        logger.error(f"Health check failed: {str(e)[:200]}")
        health_data["warning"] = f"Health check error: {str(e)}"
    
    return health_data


def topup_ton_task(recipient_address: str, amount_ton: float) -> bool:
    """Top up Telegram Ads TON balance for the given recipient address.

    Args:
        recipient_address: Fragment/Telegram username or TON address to top up
        amount_ton: Amount of TON to send

    Returns:
        True if the top-up was successfully initiated.
    """
    from apps.automation.models import FragmentAccount
    account = FragmentAccount.objects.filter(is_active=True).first()
    if not account:
        raise ValueError(
            "No active Fragment account found. "
            "Go to Django Admin \u2192 Fragment Accounts and ensure an account is active and fully authenticated."
        )

    api = get_fragment_api(sync=True)
    try:
        result = api.transfer_ton(recipient_address, amount_ton)

        if getattr(result, 'success', False) is False:
            error_msg = getattr(result, 'error', 'TON transfer failed without error message')
            if 'insufficient balance' in error_msg.lower():
                raise InsufficientBalanceError(error_msg)
            raise ValueError(error_msg)
        return bool(getattr(result, 'success', False))

    except InsufficientBalanceError:
        logger.error("Insufficient balance in Fragment wallet for TON top-up")

        from apps.wallet.models import Wallet
        wallet = Wallet.objects.filter(is_active=True).first()
        wallet_address = wallet.address if wallet else ""

        tonkeeper_deeplink = f"https://app.tonkeeper.com/transfer/{wallet_address}"
        keyboard = NotificationKeyboard.link_buttons({"💰 Top Up Wallet": tonkeeper_deeplink})

        try:
            notify_staff_error_sync(
                str(_('Insufficient Fragment Wallet Balance')),
                {
                    str(_('Recipient')): recipient_address,
                    str(_('Amount Needed')): f"{amount_ton} TON",
                    str(_('Action')): str(_('Please top up the Fragment wallet to continue'))
                },
                error_code="INSUFFICIENT_BALANCE",
                keyboard=keyboard,
                wait=False
            )
        except Exception:
            logger.exception("Failed to send insufficient balance notification")
        raise

    except Exception as e:
        logger.error("Error in topup_ton_task: %s", e)
        try:
            notify_staff_error_sync(
                "TON Top-Up Failed",
                {
                    "Recipient": recipient_address,
                    "Amount": f"{amount_ton} TON",
                    "Error": str(e)
                },
                error_code="TOPUP_TON_ERROR",
                wait=False
            )
        except Exception:
            logger.exception("Failed to send TON top-up error notification")
        raise

    finally:
        api.close()
