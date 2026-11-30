"""Lingkungan Alembic: migrasi dijalankan dengan engine async."""

import asyncio

from alembic import context
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

import app.models  # noqa: F401  (mendaftarkan semua tabel ke metadata)
from app.config import database_url
from app.db import Basis

target_metadata = Basis.metadata


def jalankan_offline() -> None:
    context.configure(
        url=database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def lakukan_migrasi(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def jalankan_async() -> None:
    engine = create_async_engine(database_url())
    async with engine.connect() as connection:
        await connection.run_sync(lakukan_migrasi)
    await engine.dispose()


if context.is_offline_mode():
    jalankan_offline()
else:
    asyncio.run(jalankan_async())
