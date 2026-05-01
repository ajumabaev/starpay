import asyncio
import threading
import logging
import os
import json
from urllib.parse import urlparse, parse_qsl, urlencode, urlunparse
from typing import Optional, Tuple, Any, Dict
from django.conf import settings
from asgiref.sync import sync_to_async
from django.utils import timezone
from datetime import timedelta, datetime
from contextlib import asynccontextmanager
from .exceptions import FragmentAuthError, FragmentConnectionError

try:
    from playwright.async_api import async_playwright
except ImportError:
    async_playwright = None

@asynccontextmanager
async def get_browser_context(browser_state=None, proxy=None):
    """
    Context manager that connects to the Browserless CDP microservice and
    creates an isolated browser context.  Django never launches Chrome locally.
    """
    if async_playwright is None:
        yield None
        return

    from django.conf import settings
    _ws_base = getattr(settings, 'BROWSERLESS_URL')
    _ws_token = getattr(settings, 'BROWSERLESS_TOKEN')
    parsed_ws = urlparse(_ws_base)
    # Remove token-like query params to avoid accidental token leaks in logs.
    filtered_query = [
        (k, v) for (k, v) in parse_qsl(parsed_ws.query, keep_blank_values=True)
        if k.lower() not in {"token", "auth", "apikey", "api_key"}
    ]
    ws_endpoint = urlunparse(parsed_ws._replace(query=urlencode(filtered_query)))
    connect_kwargs = {}
    if _ws_token:
        # Prefer header-based auth so tokens do not appear in proxy/access logs.
        connect_kwargs["headers"] = {
            "Authorization": f"Bearer {_ws_token}",
            "X-Token": _ws_token,
        }

    # Simple validation for the browser state dict
    is_valid_state = False
    if isinstance(browser_state, dict):
        if 'cookies' in browser_state or 'origins' in browser_state:
            is_valid_state = True
        elif '_vault_status' in browser_state:
            logger.warning(f"Browser state is locked: {browser_state['_vault_status']}. Proceeding without state.")
            browser_state = None
        else:
            # Unknown dict format
            browser_state = None
    elif isinstance(browser_state, str) and not browser_state.startswith("v2:"):
        # Could be a file path
        is_valid_state = os.path.exists(browser_state)
    
    logger.info(f"Connecting to Browserless: {ws_endpoint}")
    async with async_playwright() as p:
        try:
            browser = await p.chromium.connect_over_cdp(ws_endpoint, **connect_kwargs)
            logger.info("Connected to Browserless.")
        except Exception as e:
            logger.error(f"Failed to connect to Browserless: {e}")
            raise
        
        context = await browser.new_context(
            storage_state=browser_state if is_valid_state else None,
            user_agent=_BROWSER_HEADERS["User-Agent"],
            proxy={"server": proxy} if proxy else None,
            device_scale_factor=2,
            permissions=['clipboard-read', 'clipboard-write'],
        )
        try:
            yield context
        finally:
            await context.close()
try:
    from telethon import TelegramClient, events
    from telethon.errors import SessionExpiredError
except ImportError:
    TelegramClient = None

logger = logging.getLogger(__name__)

FRAGMENT_BASE_URL = "https://fragment.com"
FRAGMENT_STARS_BUY_URL = "https://fragment.com/stars/buy"

_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Connection": "keep-alive",
}


class FragmentBrowserAuth:
    """Playwright + Telethon Fragment authentication"""
    
    def __init__(self):
        self.base_dir = settings.BASE_DIR
        self.auth_state_path = settings.BASE_DIR / "sessions" / "playwright_fragment_auth.json"

    async def get_fresh_keys(self, telegram_account, auth_state=None) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str], Optional[str], Optional[dict]]:
        """
        Full authentication flow: Get fresh connection, approve via Telethon, extract credentials.
        Uses TelegramAccount's api_id and api_hash.
        Returns: (stel_ssid, stel_token, stel_dt, stel_ton_token, frag_hash, browser_state)
        """
        if async_playwright is None:
            logger.error("Playwright not installed")
            return None, None, None, None, None, None

        from django.conf import settings

        proxy = getattr(settings, "FRAGMENT_PROXY", None)
        
        # Use existing authenticated Telegram account
        if not telegram_account.is_authorized:
            logger.error("Telegram account is not authorized. Please authenticate Telegram account first.")
            return None, None, None, None, None, None
        
        # Setup Telethon for auto-approval using the Telegram account's credentials
        phone = str(telegram_account.phone)
        fragment_client = None
        telethon_task = None
        
        if TelegramClient and phone:
            try:
                session_path = os.path.join(settings.BASE_DIR, telegram_account.session_file_path) if telegram_account.session_file_path else None
                if not session_path:
                    logger.error("No session file path for Telegram account")
                    return None, None, None, None, None, None
                # Restore missing variables
                api_id = int(telegram_account.api_id)
                api_hash = str(telegram_account.api_hash)
                
                from apps.automation.telegram.singleton import get_client
                from apps.automation.rate_limiter import TelegramRateLimiter
                
                await TelegramRateLimiter.async_check_and_wait(telegram_account.pk, 'connect')
                fragment_client = await get_client(telegram_account.pk, session_path, api_id, api_hash)
                # Client returned by get_client is already connected
                
                # We need to listen for the Telegram verification message
                auth_message_handled = False
                
                @fragment_client.on(events.NewMessage(chats=777000))
                async def handler(event):
                    nonlocal auth_message_handled
                    msg = event.message.message
                    
                    # Broaden check: catch Fragment login even if 'login' word is different or in another language
                    msg_lower = msg.lower()
                    is_fragment = 'fragment' in msg_lower
                    is_login_attempt = any(word in msg_lower for word in ['login', 'sign in', 'вход', 'кириш', 'авторизац', 'принять'])
                    
                    if is_fragment and is_login_attempt:
                        if event.message.buttons:
                            try:
                                # Find the correct button: 'Confirm', 'Allow', 'Принять', etc.
                                target_button = None
                                for row in event.message.buttons:
                                    for btn in row:
                                        btn_text = getattr(btn, 'text', '').lower()
                                        if any(word in btn_text for word in ['confirm', 'allow', 'accept', 'принять', 'да', 'ok']):
                                            target_button = btn
                                            break
                                    if target_button:
                                        break
                                
                                # Fallback to first button if no keyword match
                                target_button = target_button or event.message.buttons[0][0]
                                
                                await target_button.click()
                                auth_message_handled = True
                            except Exception as click_err:
                                logger.exception("Failed to click confirmation button")
                                
                    telethon_task = asyncio.create_task(fragment_client.run_until_disconnected())
            except Exception as e:
                logger.exception("Telethon setup failed")

        # Now start playwright
        from django.conf import settings
        proxy = getattr(settings, "FRAGMENT_PROXY", None)

        async with get_browser_context(auth_state, proxy) as context:
            if context is None:
                return None, None, None, None, None, None
            
            try:
                page = await context.new_page()
                logger.info("Navigating to Fragment for auth...")
                # Reduce timeout to 20s to stay within Daphne's 60s limit
                await page.goto("https://fragment.com/", wait_until="load", timeout=20000)
                # Render wait: taking a screenshot (discarded) forces Playwright to sync the render tree
                await asyncio.sleep(5)
                try:
                    await page.screenshot(type="png") 
                except:
                    pass

                # Wait and click 'Connect Telegram'
                popup_page = page
                try:
                    connect_btn = page.locator(
                        "button:has-text('Connect'), a:has-text('Connect')"
                    ).first
                    if await connect_btn.is_visible(timeout=5000):
                        try:
                            async with page.expect_popup(timeout=8000) as popup_info:
                                await connect_btn.click()
                            popup_page = await popup_info.value
                            await popup_page.wait_for_load_state(timeout=10000)
                        except Exception as popup_err:
                            await asyncio.sleep(2)
                            for frame in page.frames:
                                if "oauth.telegram.org" in (frame.url or ""):
                                    popup_page = frame
                                    logger.info("Found Telegram login iframe")
                                    break
                    else:
                        logger.warning("Connect button not visible")
                except Exception as e:
                    logger.warning(f"Connect Telegram button flow failed: {e}")
                    popup_page = page

                # Enter phone number and login
                try:
                    phone_input = None
                    for selector in ["input[type='tel']", "input[name='phone']"]:
                        try:
                            elem = popup_page.locator(selector).first
                            if await elem.is_visible(timeout=5000):
                                phone_input = elem
                                break
                        except Exception:
                            pass
                    
                    if phone_input:
                        await phone_input.fill(phone)
                        
                        # Click submit
                        for selector in [
                            "button:has-text('Next')",
                            "button:has-text('Continue')",
                            "button:has-text('Далее')",
                        ]:
                            try:
                                btn = popup_page.locator(selector).first
                                if await btn.is_visible(timeout=2000):
                                    await btn.click()
                                    break
                            except Exception:
                                pass
                    else:
                        logger.warning("Phone input not found on popup or main page")
                except Exception as e:
                    logger.warning(f"Phone input flow failed: {e}")

                # Wait for Telethon auto-approval: use event-based and polling backup
                for i in range(300):
                    if auth_message_handled:
                        await asyncio.sleep(2)
                        break
                    
                    # Every 3 seconds, perform a manual poll as a backup
                    if i > 0 and i % 30 == 0:
                        try:
                            async for message in fragment_client.iter_messages(777000, limit=1):
                                msg_text = message.message or ""
                                msg_lower = msg_text.lower()
                                is_fragment = 'fragment' in msg_lower
                                is_login_attempt = any(word in msg_lower for word in ['login', 'sign in', 'вход', 'кириш', 'авторизац', 'принять'])
                                
                                if is_fragment and is_login_attempt and message.buttons:
                                    target_button = None
                                    for row in message.buttons:
                                        for btn in row:
                                            btn_text = getattr(btn, 'text', '').lower()
                                            if any(word in btn_text for word in ['confirm', 'allow', 'accept', 'принять', 'да', 'ok']):
                                                target_button = btn
                                                break
                                        if target_button:
                                            break
                                    
                                    target_button = target_button or message.buttons[0][0]
                                    await target_button.click()
                                    auth_message_handled = True
                                    await asyncio.sleep(2)
                                    break
                        except Exception as poll_err:
                            logger.debug("Backup poll encountered a transient issue")
                    
                    if auth_message_handled:
                        break
                    await asyncio.sleep(0.1)

                if not auth_message_handled:
                    logger.warning("Auto-approval timed out after 30s")

                # Navigate to the buy page
                try:
                    logger.info("Navigating to Fragment buy page to capture authenticated hash...")
                    # Reduce timeout to 15s
                    await page.goto(FRAGMENT_STARS_BUY_URL, wait_until="load", timeout=15000)
                    await asyncio.sleep(1)
                except Exception:
                    logger.warning("Could not navigate to buy page after auth, using current page state")

                # Extract credentials
                stel_ssid = None
                stel_token = None
                stel_dt = None
                stel_ton_token = None
                
                cookies = await context.cookies()
                for c in cookies:
                    if 'fragment.com' in c.get('domain', ''):
                        if c['name'] == 'stel_ssid':
                            stel_ssid = c['value']
                        elif c['name'] == 'stel_token':
                            stel_token = c['value']
                        elif c['name'] == 'stel_dt':
                            stel_dt = c['value']
                        elif c['name'] == 'stel_ton_token':
                            stel_ton_token = c['value']

                frag_hash = await self._extract_hash_from_page(page)
                
                browser_state_data = None
                try:
                    browser_state_data = await context.storage_state()
                except:
                    logger.warning("Failed to extract browser state")

                logger.info("Fragment credentials extracted")

                # CLEANUP: Remove our handler but DO NOT disconnect the singleton client
                if fragment_client:
                    try:
                        fragment_client.remove_event_handler(handler)
                        logger.info("Telethon auth handler removed")
                    except Exception as e:
                        logger.warning(f"Error removing handler: {e}")

                if telethon_task and not telethon_task.done():
                    telethon_task.cancel()

                return stel_ssid, stel_token, stel_dt, stel_ton_token, frag_hash, browser_state_data

            except Exception as e:
                logger.exception("Auth flow error")
                if fragment_client:
                    try:
                        fragment_client.remove_event_handler(handler)
                    except:
                        pass
                if telethon_task and not telethon_task.done():
                    telethon_task.cancel()
                return None, None, None, None, None, None

    async def get_ton_connect_info(
        self,
        browser_state: dict,
        on_qr_ready=None,
    ) -> Tuple[Optional[str], Optional[str], Optional[Any]]:
        """
        Modified TON Connect flow: 
        1. Launches a background thread that opens the browser and stays open for 15 mins.
        2. Waits for the thread to extract the QR code and Link.
        3. Returns the QR/Link and the background thread to the caller.
        """
        if async_playwright is None or not browser_state:
            return None, None, None

        import threading
        qr_ready_event = threading.Event()
        qr_container = {'link': None, 'code': None}
        
        account_id = getattr(self, '_fragment_account_id', None)
        if account_id is None:
            logger.warning("No _fragment_account_id set — cannot start persistent connect flow")
            return None, None, None

        from django.conf import settings
        proxy = getattr(settings, "FRAGMENT_PROXY", None)

        # Launch the single persistent background thread
        thread = threading.Thread(
            target=self._poll_ton_token_background,
            args=(account_id, browser_state, proxy, on_qr_ready, qr_ready_event, qr_container),
            daemon=True,
            name=f"ton-connect-persistent-{account_id}",
        )
        thread.start()
        logger.info("Persistent TON connect thread started")

        # Wait for the thread to extract the QR (max 45s)
        success = qr_ready_event.wait(timeout=45.0)
        if success:
            logger.info("QR received from background thread!")
            return qr_container['link'], qr_container['code'], thread
        else:
            logger.warning("Timed out waiting for QR from background thread")
            return None, None, thread

    @staticmethod
    def _poll_ton_token_background(
        fragment_account_id: int, 
        browser_state: dict, 
        proxy: Optional[str],
        on_qr_ready_cb=None,
        qr_ready_event: Optional[Any] = None,
        qr_container: Optional[dict] = None
    ):
        """
        Persistent background daemon thread: 
        1. Opens Playwright browser (visible if headless=False).
        2. Navigates to Fragment and extracts QR/Link.
        3. Signals readiness so Admin UI can refresh.
        4. Stays open and polls for stel_ton_token for 15 min.
        """
        import asyncio as _asyncio

        async def _run():
            if async_playwright is None:
                return

            WAIT_TIMEOUT_SECONDS = 15 * 60
            POLL_INTERVAL_SECONDS = 5
            stel_ton_token = None
            updated_state = browser_state

            try:
                async with get_browser_context(browser_state, proxy) as context:
                    if context is None:
                        if qr_ready_event: qr_ready_event.set()
                        return None, browser_state
                    page = await context.new_page()

                    # ── Clipboard intercept ──────────────────────────────────
                    await page.add_init_script("""
                        window.__capturedLink = "";
                        if (navigator.clipboard) {
                            const _orig = navigator.clipboard.writeText.bind(navigator.clipboard);
                            navigator.clipboard.writeText = async (text) => {
                                window.__capturedLink = text;
                                return true;
                            };
                        }
                        const _origExec = document.execCommand.bind(document);
                        document.execCommand = function(cmd, showUI, value) {
                            if (cmd.toLowerCase() === 'copy') {
                                const sel = window.getSelection();
                                if (sel && sel.toString()) window.__capturedLink = sel.toString();
                            }
                            return _origExec(cmd, showUI, value);
                        };
                    """)

                    logger.info("[bg] Navigating to Fragment Stars Buy page…")
                    await page.goto(FRAGMENT_STARS_BUY_URL, wait_until="load", timeout=30000)

                    await page.screenshot(type="png")

                    # ── Click Connect TON Wallet ─────────────────────────────
                    ton_selectors = [
                        "button:has-text('Connect TON')",
                        "button:has-text('Подключить TON')",
                        "button:has-text('Connect Wallet')",
                        "button:has-text('Подключить кошелек')",
                        "text=Connect TON",
                        "text=Connect Wallet",
                        "[data-testid*='connect']",
                        ".connect-wallet",
                        "#connect-wallet",
                    ]
                    clicked = False
                    for selector in ton_selectors:
                        try:
                            elem = page.locator(selector).first
                            if await elem.is_visible(timeout=5000):
                                await elem.click()
                                logger.info("TON connect button clicked")
                                clicked = True
                                break
                        except Exception:
                            logger.debug("TON connect selector failed")

                    if not clicked:
                        logger.warning("[bg] No TON connect button found — aborting")
                        if qr_ready_event: qr_ready_event.set()
                        return None, browser_state

                    # ── Wait for modal ───────────────────────────────────────
                    logger.info("[bg] Waiting for TON connect modal…")
                    try:
                        modal = page.locator('div[data-tc-wallets-modal-universal-desktop="true"]').first
                        await modal.wait_for(state="attached", timeout=15000)
                        await _asyncio.sleep(2)
                        logger.info("TON connect modal appeared")
                    except Exception:
                        logger.warning("TON connect modal not found")
                        if qr_ready_event: qr_ready_event.set()
                        return None, browser_state

                    # ── Extract QR (screenshot the SVG) ─────────────────────
                    qr_link = None
                    qr_img = None
                    qr_selectors = [
                        "svg[width*='244']",
                        "svg[width*='256']",
                        "div[data-tc-wallets-modal-universal-desktop='true'] svg",
                        "tc-root svg",
                    ]
                    for selector in qr_selectors:
                        try:
                            qr_svg = page.locator(selector).first
                            if await qr_svg.count() > 0 and await qr_svg.is_visible(timeout=2000):
                                await qr_svg.evaluate(
                                    "el => { el.style.padding='24px'; el.style.background='white'; el.style.borderRadius='16px'; }"
                                )
                                png_bytes = await qr_svg.screenshot(type="png", scale="css")
                                if png_bytes:
                                    import base64
                                    qr_img = "data:image/png;base64," + base64.b64encode(png_bytes).decode()
                                    logger.info("TON QR extracted")
                                    break
                        except Exception:
                            logger.debug("TON QR selector failed")

                    # ── Extract connect link via copy button ─────────────────
                    try:
                        copy_btn = modal.locator("button").first
                        if await copy_btn.count() > 0 and await copy_btn.is_visible(timeout=5000):
                            await copy_btn.click(force=True)
                            await _asyncio.sleep(1)
                            qr_link = await page.evaluate("window.__capturedLink") or None
                            if qr_link:
                                logger.info("TON connect link captured")
                            else:
                                logger.warning("TON connect link not captured")
                        else:
                            logger.warning("TON copy button not found in modal")
                    except Exception:
                        logger.warning("TON copy button interaction failed")

                    # ── Signal Readiness ─────────────────────────────────────
                    if on_qr_ready_cb is not None:
                        try:
                            # on_qr_ready_cb might be an async function from a different loop, 
                            # but we can await it if we are in an async run loop.
                            # In our context (Django admin), it's usually sync_to_async wrapped.
                            await on_qr_ready_cb(qr_link, qr_img)
                            logger.info("TON QR ready callback completed")
                        except Exception:
                            logger.exception("TON QR ready callback failed")

                    if qr_container is not None:
                        qr_container['link'] = qr_link
                        qr_container['code'] = qr_img
                    if qr_ready_event is not None:
                        qr_ready_event.set()

                    # ── Now Poll for 15 mins (Keeping Browser Open) ──────────
                    logger.info("Polling for TON token")
                    elapsed = 0
                    while elapsed < WAIT_TIMEOUT_SECONDS:
                        await _asyncio.sleep(POLL_INTERVAL_SECONDS)
                        elapsed += POLL_INTERVAL_SECONDS

                        try:
                            cookies = await context.cookies()
                            for c in cookies:
                                if 'fragment.com' in c.get('domain', '') and c["name"] == "stel_ton_token":
                                    stel_ton_token = c["value"]
                                    break
                        except Exception as poll_err:
                            if "has been closed" in str(poll_err):
                                logger.error("Browser context closed during TON token polling")
                                break
                            logger.warning("TON token cookie poll failed")

                        if stel_ton_token:
                            logger.info("TON token acquired in cookies. Waiting 3s to check for mismatch modal...")
                            await _asyncio.sleep(3)
                            
                            # Check for the wallet mismatch warning modal that Fragment shows 
                            # if the wallet is already linked to a different Telegram account
                            try:
                                warning_text = "You cannot use this wallet with the current account"
                                warning_locator = page.locator(f"text={warning_text}")
                                if await warning_locator.count() > 0 and await warning_locator.is_visible(timeout=2000):
                                    logger.error("Fragment rejected the wallet: It is already linked to another account.")
                                    stel_ton_token = None
                                else:
                                    logger.info("TON token validated successfully.")
                            except Exception as loc_err:
                                logger.debug(f"Error checking for mismatch modal: {loc_err}")
                                logger.info("Proceeding with TON token.")
                            
                            break

                        if elapsed % 60 == 0:
                            logger.info("Still waiting for TON token")

                    # Capture updated cookies/storage
                    try:
                        updated_state = await context.storage_state()
                    except Exception:
                        pass
            
            except Exception:
                logger.exception("TON background flow failed")
            
            return stel_ton_token, updated_state

        # Run the async work in a fresh event loop for this thread
        loop = asyncio.new_event_loop()
        try:
            final_token, final_state = loop.run_until_complete(_run())
        except Exception:
            logger.exception("TON background loop execution failed")
            return
        finally:
            loop.close()

        # ── Persist results to DB (SAFE here, outside async loop) ───────────
        try:
            from ..models import FragmentAccount
            
            def _persist():
                try:
                    acct = FragmentAccount.objects.get(pk=fragment_account_id)
                    if final_token:
                        acct.stel_ton_token = final_token
                        logger.info("TON token saved")
                    else:
                        logger.warning("TON token was not acquired before timeout")
                    
                    # Always refresh browser_state and clear temporary QR fields
                    acct.browser_state = final_state
                    acct.connect_link = ''
                    acct.qr_code = ''
                    acct.save()
                except Exception:
                    logger.exception("Failed to persist TON background results")

            _persist()
        except Exception:
            logger.exception("Failed to finalize TON background persistence")



    async def check_ton_token(self, browser_state: dict) -> Optional[str]:
        """
        Check if TON token is available in browser cookies.
        Returns: stel_ton_token or None
        """
        if async_playwright is None or not browser_state:
            return None

        from django.conf import settings
        proxy = getattr(settings, "FRAGMENT_PROXY", None)

        try:
            async with get_browser_context(browser_state, proxy) as context:
                if context is None:
                    return None
                page = await context.new_page()
                await page.goto(FRAGMENT_STARS_BUY_URL, wait_until="load", timeout=30000)
                
                await page.screenshot(type="png")

                # Extract ton_token from cookies
                cookies = await context.cookies()
                for c in cookies:
                    if c.get('domain') == 'fragment.com' and c['name'] == 'stel_ton_token':
                        logger.info("TON token found")
                        return c['value']

                logger.info("TON token not found")
                return None

        except Exception:
            logger.exception("Check TON token failed")
            return None

    async def refresh_hash(self, browser_state: dict) -> Tuple[Optional[str], Optional[str], Optional[str], Optional[str], Optional[str], Optional[dict]]:
        """
        Lightweight refresh: load saved browser state, re-extract cookies and hash.
        Returns: (stel_ssid, stel_token, stel_dt, stel_ton_token, frag_hash, browser_state)
        """
        if async_playwright is None or not browser_state:
            return None, None, None, None, None, None

        from django.conf import settings
        proxy = getattr(settings, "FRAGMENT_PROXY", None)

        try:
            async with get_browser_context(browser_state, proxy) as context:
                if context is None:
                    return None, None, None, None, None, None
                page = await context.new_page()
                await page.goto(FRAGMENT_STARS_BUY_URL, wait_until="load", timeout=30000)
                
                await page.screenshot(type="png")

                # Extract cookies
                stel_ssid = None
                stel_token = None
                stel_dt = None
                stel_ton_token = None
                
                cookies = await context.cookies()
                for c in cookies:
                    if 'fragment.com' in c.get('domain', ''):
                        if c['name'] == 'stel_ssid':
                            stel_ssid = c['value']
                        elif c['name'] == 'stel_token':
                            stel_token = c['value']
                        elif c['name'] == 'stel_dt':
                            stel_dt = c['value']
                        elif c['name'] == 'stel_ton_token':
                            stel_ton_token = c['value']

                # Extract hash
                frag_hash = await self._extract_hash_from_page(page)
                
                # Get updated browser state
                try:
                    updated_browser_state = await context.storage_state()
                except:
                    updated_browser_state = browser_state


                return stel_ssid, stel_token, stel_dt, stel_ton_token, frag_hash, updated_browser_state

        except Exception:
            logger.exception("Fragment refresh failed")
            return None, None, None, None, None, None

    async def _extract_hash_from_page(self, page) -> Optional[str]:
        """Extract API hash from page JavaScript"""
        try:
            hash_value = await page.evaluate("""() => {
                if (window.Aj && window.Aj.hash) return window.Aj.hash;
                if (window.Config && window.Config.hash) return window.Config.hash;
                let match = document.body.innerHTML.match(/hash=([a-f0-9]{16,})/);
                return match ? match[1] : null;
            }""")
            return hash_value
        except Exception:
            logger.warning("Hash extraction failed")
            return None


class FragmentAutoAuth:
    """Orchestrator for Fragment authentication"""
    
    def __init__(self):
        pass

    async def run_auth_flow(self, fragment_account_id: int, force_full: bool = False) -> bool:
        """
        Main entry point: run full or refresh auth flow.
        First checks if TelegramAccount is authenticated.
        Saves credentials to FragmentAccount model.

        Args:
            force_full: When True, skip the lightweight refresh_hash attempt and
                        go straight to get_fresh_keys (full Telethon re-auth).
                        Use this from automated retry paths where refresh_hash
                        would just re-save the same stale cookies.
        """
        from ..models import FragmentAccount
        try:
            # Fetch both related objects in one sync context
            fragment_account = await sync_to_async(
                lambda: FragmentAccount.objects.select_related('telegram_account').get(id=fragment_account_id),
                thread_sensitive=False
            )()
        except FragmentAccount.DoesNotExist:
            logger.error("Fragment account not found")
            return False

        # Use Telegram account's PK for lock ID to ensure consistency with other operations
        telegram_account = fragment_account.telegram_account
        from apps.automation.telegram.singleton import get_account_locks
        _, lock = get_account_locks(telegram_account.pk)
        
        if lock.locked():
            logger.warning(f"Authentication flow already in progress for Telegram account {telegram_account.pk}. Not starting another.")
            return False
        
        async with lock:
            
            # Check if Telegram account is authenticated
            if not telegram_account.is_authorized:
                logger.error("Telegram account is not authorized")
                return False

            browser_auth = FragmentBrowserAuth()

            # Try lightweight refresh only when not forced to full auth.
            if fragment_account.browser_state and not force_full:
                logger.info("Attempting refresh with saved browser state...")
                stel_ssid, stel_token, stel_dt, stel_ton_token, frag_hash, new_browser_state = await browser_auth.refresh_hash(
                    fragment_account.browser_state
                )
                
                if stel_ssid and stel_token:
                    logger.info("Fragment refresh successful")
                    await sync_to_async(self._save_credentials, thread_sensitive=False)(
                        fragment_account, stel_ssid, stel_token, stel_dt, stel_ton_token, frag_hash, new_browser_state
                    )
                    return True
                logger.warning("Refresh failed or partial; falling back to full authentication")

            # Full authentication
            logger.info("Starting full Fragment authentication flow...")
            stel_ssid, stel_token, stel_dt, stel_ton_token, frag_hash, new_browser_state = await browser_auth.get_fresh_keys(
                telegram_account,
                auth_state=fragment_account.browser_state
            )

            if stel_ssid and stel_token:
                logger.info("Full Fragment authentication successful")
                await sync_to_async(self._save_credentials, thread_sensitive=False)(
                    fragment_account, stel_ssid, stel_token, stel_dt, stel_ton_token, frag_hash, new_browser_state
                )
                return True
            
            logger.error("Full Fragment authentication failed")
            return False
        
    



    def _save_credentials(self, fragment_account, stel_ssid, stel_token, stel_dt, stel_ton_token, frag_hash, browser_state):
        """
        Save credentials to model.
        Only overwrite a field when the new value is non-empty so that a partial
        re-auth (e.g. Playwright login that doesn't capture stel_ton_token) never
        blanks out an existing valid credential and inadvertently deactivates the
        account via has_all_credentials() → is_active = False.
        """
        if stel_ssid:
            fragment_account.stel_ssid = stel_ssid
        if stel_token:
            fragment_account.stel_token = stel_token
        if stel_dt:
            fragment_account.stel_dt = stel_dt
        if stel_ton_token:
            fragment_account.stel_ton_token = stel_ton_token
        if frag_hash:
            fragment_account.hash = frag_hash
        if browser_state:
            fragment_account.browser_state = browser_state
        fragment_account.is_authorized = True
        fragment_account.last_auth_at = timezone.now()
        fragment_account.expires_at = timezone.now() + timedelta(days=30)
        fragment_account.save()

# Global instance
fragment_auto_auth = FragmentAutoAuth()

def get_fragment_api(sync=True):
    from apps.automation.models import FragmentAccount
    from FragmentAPI import AsyncFragmentAPI, SyncFragmentAPI
    import os

    account = FragmentAccount.objects.filter(is_active=True).first()
    if not account:
        raise ValueError("No active FragmentAccount found in DB")
    
    # Build cookie string, only including fields that have actual values
    cookie_parts = []
    if account.stel_ssid:
        cookie_parts.append(f"stel_ssid={account.stel_ssid}")
    if account.stel_token:
        cookie_parts.append(f"stel_token={account.stel_token}")
    if account.stel_dt:
        cookie_parts.append(f"stel_dt={account.stel_dt}")
    if account.stel_ton_token:
        cookie_parts.append(f"stel_ton_token={account.stel_ton_token}")
    cookies = "; ".join(cookie_parts)
    hash_value = account.hash
    wallet_api_key = getattr(settings, 'WALLET_API_KEY', '')
    
    from apps.wallet.models import Wallet
    wallet = Wallet.objects.filter(is_active=True).first()
    
    if wallet:
        wallet_mnemonic = wallet.mnemonic
    
    if sync:
        api = SyncFragmentAPI(
            cookies=cookies, 
            hash_value=hash_value, 
            wallet_mnemonic=wallet_mnemonic, 
            wallet_api_key=wallet_api_key,
        )
        
        # --- MONKEY PATCH FIX FOR FRAGMENT API ---
        # Fragment API returns "Unknown error" when the wallet needs to be permanently linked.
        # This intercepts the response and provides a descriptive, actionable error to the admin.
        original_make_request = getattr(api, '_make_request', None)
        if original_make_request:
            def _patched_make_request(data, retry_count=0):
                response = original_make_request(data, retry_count)
                if isinstance(response, dict) and response.get('error') == 'Unknown error':
                    if response.get('need_verify') and 'Link Wallet' in str(response.get('popup', '')):
                        response['error'] = 'Fragment requires you to permanently link your wallet to the account. Log in to Fragment.com, try to buy stars manually for any user, and accept the "Link Wallet" prompt in the popup.'
                return response
            api._make_request = _patched_make_request
        
        return api
    else:
        api = AsyncFragmentAPI(
            cookies=cookies, 
            hash_value=hash_value, 
            wallet_mnemonic=wallet_mnemonic, 
            wallet_api_key=wallet_api_key,
        )
        
        original_make_request = getattr(api, '_make_request', None)
        if original_make_request:
            async def _patched_make_request_async(data, retry_count=0):
                response = await original_make_request(data, retry_count)
                if isinstance(response, dict) and response.get('error') == 'Unknown error':
                    if response.get('need_verify') and 'Link Wallet' in str(response.get('popup', '')):
                        response['error'] = 'Fragment requires you to permanently link your wallet to the account. Log in to Fragment.com, try to buy stars manually for any user, and accept the "Link Wallet" prompt in the popup.'
                return response
            api._make_request = _patched_make_request_async
            
        return api


class FragmentService:
    """Service for Fragment wallet operations and health checks"""
    
    async def health_check(self) -> dict:
        """
        Check Fragment wallet health - balance, address, and any warnings.
        Returns dict with balance_ton, address_full, and optional warning message.
        
        This method is async and calls the sync health check task via sync_to_async.
        """
        from .tasks import health_check_task
        
        try:
            # Call sync task asynchronously
            result = await sync_to_async(health_check_task, thread_sensitive=False)()
            return result
        except Exception as e:
            logger.error(f"Fragment health check failed: {str(e)[:200]}")
            return {
                "balance_ton": None,
                "address_full": None,
                "warning": f"Health check error: {str(e)}"
            }


# Global instance for Fragment service
fragment_service = FragmentService()

