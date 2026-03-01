import datetime
from typing import Optional
import pytz

# Default timezone - adjust this to your local timezone
LOCAL_TIMEZONE = pytz.timezone('Asia/Tashkent')  # Change to your local timezone

def get_local_time() -> datetime.datetime:
    """Get current datetime in local timezone (naive datetime, no timezone info)."""
    utc_now = datetime.datetime.utcnow()
    local_time = utc_now.replace(tzinfo=pytz.utc).astimezone(LOCAL_TIMEZONE)
    return local_time.replace(tzinfo=None)  # Return naive datetime

def get_local_now() -> datetime.datetime:
    """Alias for get_local_time()."""
    return get_local_time()

def utc_to_local(utc_dt: datetime.datetime) -> datetime.datetime:
    """Convert UTC datetime to local timezone."""
    if utc_dt.tzinfo is None:
        utc_dt = utc_dt.replace(tzinfo=pytz.utc)
    return utc_dt.astimezone(LOCAL_TIMEZONE)

def local_to_utc(local_dt: datetime.datetime) -> datetime.datetime:
    """Convert local datetime to UTC."""
    if local_dt.tzinfo is None:
        local_dt = LOCAL_TIMEZONE.localize(local_dt)
    return local_dt.astimezone(pytz.utc)

def format_local_time(dt: datetime.datetime, format_str: str = "%Y-%m-%d %H:%M:%S") -> str:
    """Format datetime in local timezone."""
    if dt.tzinfo is None:
        # Assume it's UTC if no timezone info
        dt = utc_to_local(dt)
    else:
        # Convert to local timezone if it has timezone info
        dt = dt.astimezone(LOCAL_TIMEZONE)
    return dt.strftime(format_str)

def get_local_date() -> datetime.date:
    """Get current date in local timezone."""
    return get_local_time().date()

def get_local_today() -> datetime.date:
    """Alias for get_local_date()."""
    return get_local_date()

def get_local_time_from_utc_str(utc_str: str) -> datetime.datetime:
    """Convert UTC datetime string to local timezone."""
    utc_dt = datetime.datetime.fromisoformat(utc_str.replace('Z', '+00:00'))
    return utc_to_local(utc_dt)

def is_night_time() -> bool:
    """Check if it's currently night time in local timezone."""
    local_time = get_local_time()
    return local_time.hour >= 22 or local_time.hour < 6