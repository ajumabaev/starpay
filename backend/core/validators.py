from pydantic import Field, PostgresDsn, field_validator
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import List

BASE_DIR = Path(__file__).resolve().parent.parent

class EnvSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / '.env', 
        env_file_encoding='utf-8', 
        extra='ignore'
    )

    SECRET_KEY: str
    JWT_SECRET: str
    DEV: bool

    WEBAPP_URL: str
    ALLOWED_HOSTS: List[str]
    BOT_TOKEN: str
    ENCRYPTED_FIELD_KEY: str
    
    WALLET_API_KEY: str
    FRAGMENT_PROXY: str
    # Browserless/Chrome microservice — base WebSocket endpoint
    BROWSERLESS_URL: str
    # Shared secret that Browserless requires via ?token= query param
    BROWSERLESS_TOKEN: str

    DB_NAME: str
    DB_USER: str
    DB_PASSWORD: str
    DB_HOST: str
    DB_PORT: int

    REDIS_HOST: str
    REDIS_PORT: int
    # Password for Redis AUTH — must match --requirepass in docker-compose
    REDIS_PASSWORD: str

try:
    env = EnvSettings()
except Exception as e:
    import sys
    import logging
    logger = logging.getLogger(__name__)
    logger.critical("Failed to load environment configuration. Check your .env file. Error: %s", str(e).split('\n')[0])
    sys.exit(1)