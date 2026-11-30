"""Engine dan sesi SQLAlchemy async. Engine dibuat malas, bukan saat import."""

from collections.abc import AsyncIterator
from functools import lru_cache

from sqlalchemy import MetaData
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.config import database_url

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Basis(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


@lru_cache
def ambil_engine() -> AsyncEngine:
    return create_async_engine(database_url(), pool_pre_ping=True)


@lru_cache
def pabrik_sesi() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(ambil_engine(), expire_on_commit=False)


async def ambil_sesi() -> AsyncIterator[AsyncSession]:
    """Dependency FastAPI: satu sesi per request."""
    async with pabrik_sesi()() as sesi:
        yield sesi
