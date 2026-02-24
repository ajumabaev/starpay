from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy import text
from bot.config import config
import logging
import re

logger = logging.getLogger(__name__)


def is_safe_name(name: str) -> bool:
    return bool(re.match(r"^[a-zA-Z0-9_]+$", name))


engine = create_async_engine(
    config.database_url,
    echo=False,
    pool_size=20,
    max_overflow=10,
    pool_recycle=3600,
    pool_pre_ping=True,
)

async_session_factory = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    pass


async def get_session() -> AsyncSession:
    async with async_session_factory() as session:
        yield session


async def ensure_db_exists():
    target_db = config.POSTGRES_DB
    if not is_safe_name(target_db):
        logger.error("Unsafe database name configured for POSTGRES_DB")
        raise ValueError("Unsafe database name configured for POSTGRES_DB")

    maintenance_engine = create_async_engine(
        config.maintenance_database_url,
        isolation_level="AUTOCOMMIT",
        echo=False,
    )

    async with maintenance_engine.connect() as conn:
        result = await conn.execute(
            text("SELECT 1 FROM pg_database WHERE datname = :db"),
            {"db": target_db},
        )
        exists = result.scalar()

        if not exists:
            logger.info(f"Database '{target_db}' does not exist. Creating...")
            await conn.execute(text(f"CREATE DATABASE {target_db}"))
            logger.info(f"Database '{target_db}' created successfully.")
        else:
            logger.info(f"Database '{target_db}' already exists.")

    await maintenance_engine.dispose()


async def init_db():
    await ensure_db_exists()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        try:
            await conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS language_code VARCHAR"))
        except Exception as e:
            logger.warning(f"Migration warning: {e}")
