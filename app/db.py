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
    # `hide_parameters`: pesan galat dan log tidak memuat nilai parameter SQL, yang bisa berisi
    # teks laporan pengguna.
    return create_async_engine(database_url(), pool_pre_ping=True, hide_parameters=True)


@lru_cache
def pabrik_sesi() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(ambil_engine(), expire_on_commit=False)


def buka_sesi() -> AsyncSession:
    """Satu sesi baru, dipakai sebagai `async with buka_sesi() as sesi`.

    Beda dengan `pabrik_sesi` (fungsi yang MENGEMBALIKAN sessionmaker): ini sudah menghasilkan
    sesinya, jadi cocok dioper ke kode yang meminta "pabrik sesi" (`PabrikSesi`). Pembuatan
    engine tetap malas, baru terjadi saat dipanggil.
    """
    return pabrik_sesi()()


async def ambil_sesi() -> AsyncIterator[AsyncSession]:
    """Dependency FastAPI: satu sesi per request."""
    async with buka_sesi() as sesi:
        yield sesi
