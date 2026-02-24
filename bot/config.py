from pydantic_settings import BaseSettings
from pydantic import SecretStr, RedisDsn, PostgresDsn, field_validator
from typing import List, Union
from urllib.parse import quote


class Settings(BaseSettings):
    BOT_TOKEN: SecretStr
    ADMIN_IDS: Union[List[int], str]
    
    POSTGRES_USER: str
    POSTGRES_PASSWORD: str
    POSTGRES_DB: str
    POSTGRES_HOST: str
    POSTGRES_PORT: int = 5432

    REDIS_HOST: str
    REDIS_PORT: int = 6379
    REDIS_PASSWORD: SecretStr | None = None
    
    ENABLE_CLEARING: bool = True
    REQUIRED_CHANNELS: Union[List[str | int], str] = []
    
    FRAGMENT_COOKIES: SecretStr | None = None
    FRAGMENT_HASH: str | None = None
    WALLET_MNEMONIC: SecretStr | None = None
    WALLET_API_KEY: SecretStr | None = None
    
    TON_MIN_BALANCE: float = 2.0
    MAX_FULFILL_RETRIES: int = 3
    RETRY_BACKOFF_SECONDS: int = 5

    STAR_MIN: int = 50
    STAR_MAX: int = 3000
    PRICE_PER_STAR_UZS: int = 250

    ORDER_TTL_SECONDS: int = 60 * 60

    # HUMO/P2P listener
    HUMO_API_ID: int | None = None
    HUMO_API_HASH: str | None = None
    HUMO_SESSION_STRING: str | None = None
    HUMO_CARD_LAST_DIGITS: str | None = None
    HUMO_CARD_NUMBER: str | None = None
    P2P_TTL_SECONDS: int = 20 * 60
    MAX_DAILY_TRANSACTIONS: int = 15
    P2P_NIGHT_SILENCE_ENABLED: bool = True
    P2P_NIGHT_SILENCE_FROM: str = "01:00"
    P2P_NIGHT_SILENCE_TO: str = "06:00"
    
    ENVIRONMENT: str = "Production"
    SECRET_KEY: str
    SENTRY_DSN: str | None = None

    THROTTLE_DELAY: float = 0.5  # Seconds between messages from the same user
    MAX_CONCURRENT_ORDERS: int = 3  # Max parallel orders on Fragment

    @field_validator("ADMIN_IDS", "REQUIRED_CHANNELS", mode="before")
    @classmethod
    def parse_list_fields(cls, v):
        if isinstance(v, str) and v:
            result = []
            for x in v.split(","):
                x = x.strip()
                if not x: continue
                # Handle negative numbers for channel IDs
                if x.lstrip("-").isdigit():
                    result.append(int(x))
                else:
                    result.append(x)
            return result
        if isinstance(v, (int, str)):
            return [v]
        return v or []

    @property
    def database_url(self) -> str:
        encoded_pwd = quote(self.POSTGRES_PASSWORD, safe="")
        return f"postgresql+asyncpg://{self.POSTGRES_USER}:{encoded_pwd}@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"

    @property
    def maintenance_database_url(self) -> str:
        encoded_pwd = quote(self.POSTGRES_PASSWORD, safe="")
        return f"postgresql+asyncpg://{self.POSTGRES_USER}:{encoded_pwd}@{self.POSTGRES_HOST}:{self.POSTGRES_PORT}/postgres"

    @property
    def redis_url(self) -> str:
        if self.REDIS_PASSWORD:
            pwd = self.REDIS_PASSWORD.get_secret_value()
            encoded_pwd = quote(pwd, safe="")
            return f"redis://:{encoded_pwd}@{self.REDIS_HOST}:{self.REDIS_PORT}/0"
        return f"redis://{self.REDIS_HOST}:{self.REDIS_PORT}/0"

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"

config = Settings()
