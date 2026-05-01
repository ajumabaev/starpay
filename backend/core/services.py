import logging
import requests
from django.core.cache import cache
from constance import config
from apps.automation.fragment.tasks import update_star_cost_usd_from_fragment

# Get an instance of a logger
logger = logging.getLogger(__name__)

def sync_finance_data():
    """
    Synchronizes USD exchange rate from CBU and updates Constance config.
    """
    if cache.get('last_finance_sync'):
        return

    try:
        response = requests.get("https://cbu.uz/ru/arkhiv-kursov-valyut/json/", timeout=5)
        response.raise_for_status()
        data = response.json()

        usd_rate_data = next((item for item in data if item.get("Ccy") == "USD"), None)

        if usd_rate_data:
            new_rate = usd_rate_data.get("Rate")
            config.USD_TO_UZS = float(new_rate)
            # Call task directly - no Celery
            update_star_cost_usd_from_fragment()
            # Try to get the latest commission value from cache (may be from previous run)
            star_cost_usd_commission = cache.get('STAR_COST_USD_COMMISSION')
            if star_cost_usd_commission:
                config.STAR_COST_USD = star_cost_usd_commission
                logger.info("Finances synced successfully")
            else:
                logger.info("Finance sync completed; star cost commission not available yet")
            cache.set('last_finance_sync', True, 3600)
        else:
            logger.warning("USD entry (Ccy: USD) not found in CBU response.")

    except requests.exceptions.RequestException:
        logger.exception("Network error during CBU sync")
    except Exception:
        logger.exception("Unexpected error during finance sync")