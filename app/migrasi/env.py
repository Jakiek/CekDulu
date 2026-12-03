"""Lingkungan Alembic: migrasi dijalankan dengan engine async.

Migrasi online di PostgreSQL memegang kunci advisory tingkat sesi selama berjalan. Dua proses
`alembic upgrade head` yang mulai bersamaan pada database kosong (mis. dua VM yang menyala
bersama dan sama-sama menjalankan `docker/entrypoint.sh`) tidak lagi berebut membuat tabel:
yang kedua menunggu, lalu melihat skema sudah di `head` dan tidak melakukan apa-apa.
"""

import asyncio
import contextlib

from alembic import context
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

import app.models  # noqa: F401  (mendaftarkan semua tabel ke metadata)
from app.config import database_url
from app.db import Basis

target_metadata = Basis.metadata

# Kunci advisory untuk migrasi skema. Nilai sembarang yang konstan; berbeda dari
# `KUNCI_ADVISORY_REGISTRI` di `app.services.versi_model` (kunci tingkat transaksi untuk registri
# versi model) supaya keduanya tidak saling menunggu.
KUNCI_ADVISORY_MIGRASI = 7_203_062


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
    postgres = connection.dialect.name == "postgresql"
    if postgres:
        # Kunci tingkat sesi (bukan transaksi): bertahan melewati commit migrasi dan dilepas di
        # `finally` atau otomatis saat koneksi putus. `commit()` menutup transaksi otomatis yang
        # dibuka pernyataan ini; tanpanya Alembic menganggap transaksi itu milik pihak luar dan
        # tidak meng-commit migrasi.
        connection.execute(text("SELECT pg_advisory_lock(:k)"), {"k": KUNCI_ADVISORY_MIGRASI})
        connection.commit()
    try:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()
    finally:
        if postgres:
            # Gagal melepas (mis. koneksi sudah putus) tidak menutupi galat migrasi: kunci sesi
            # hilang bersama koneksinya.
            with contextlib.suppress(Exception):
                connection.rollback()
                connection.execute(
                    text("SELECT pg_advisory_unlock(:k)"), {"k": KUNCI_ADVISORY_MIGRASI}
                )
                connection.commit()


async def jalankan_async() -> None:
    engine = create_async_engine(database_url())
    async with engine.connect() as connection:
        await connection.run_sync(lakukan_migrasi)
    await engine.dispose()


if context.is_offline_mode():
    jalankan_offline()
else:
    asyncio.run(jalankan_async())
