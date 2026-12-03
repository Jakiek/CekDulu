"""Fixture DB: butuh Postgres sungguhan lewat DATABASE_URL_TEST, jika tidak ada modul di-skip."""

import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.db import ambil_sesi
from app.main import app
from app.models import Pemeriksaan
from app.services import pemeriksaan as modul_pemeriksaan
from tests.unit.test_pemeriksaan import ModelPalsu

ROOT = Path(__file__).resolve().parents[2]
URL_UJI = os.environ.get("DATABASE_URL_TEST")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if URL_UJI:
        return
    skip = pytest.mark.skip(reason="DATABASE_URL_TEST tidak diatur; test DB dilewati")
    for item in items:
        if Path(str(item.fspath)).parent == Path(__file__).parent:
            item.add_marker(skip)


def _url_sync() -> str:
    url = URL_UJI or ""
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url.removeprefix("postgresql://")
    return url


@pytest.fixture(scope="session")
def konfig_alembic(monkeypatch_session) -> Config:
    monkeypatch_session.setenv("DATABASE_URL", _url_sync())
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "app" / "migrasi"))
    return cfg


@pytest.fixture(scope="session")
def monkeypatch_session() -> Iterator[pytest.MonkeyPatch]:
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()


@pytest.fixture(scope="session")
def engine(konfig_alembic: Config):
    command.downgrade(konfig_alembic, "base")
    command.upgrade(konfig_alembic, "head")
    eng = create_engine(_url_sync())
    yield eng
    eng.dispose()
    command.downgrade(konfig_alembic, "base")


@pytest.fixture
def sesi(engine) -> Iterator[Session]:
    """Sesi di dalam transaksi luar yang selalu di-rollback."""
    with engine.connect() as conn:
        trx = conn.begin()
        s = Session(bind=conn, join_transaction_mode="create_savepoint")
        try:
            yield s
        finally:
            s.close()
            trx.rollback()


def _url_async(url_sync: str) -> str:
    if url_sync.startswith("postgresql://"):
        return "postgresql+psycopg://" + url_sync.removeprefix("postgresql://")
    return url_sync


@pytest.fixture
async def fabrik(engine) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    url = _url_async(str(engine.url.render_as_string(hide_password=False)))
    eng = create_async_engine(url, poolclass=NullPool)
    pabrik = async_sessionmaker(eng, expire_on_commit=False)
    try:
        yield pabrik
    finally:
        async with pabrik() as s:
            await s.execute(delete(Pemeriksaan))
            await s.commit()
        await eng.dispose()


@pytest.fixture
def hasil_analisis(monkeypatch) -> list:
    """Daftar hasil analisis tautan yang akan dikembalikan (tanpa jaringan)."""
    daftar: list = []

    async def palsu(teks: str, *a, **k):
        return list(daftar)

    monkeypatch.setattr(modul_pemeriksaan, "analisis_pesan_tautan", palsu)
    return daftar


@pytest.fixture
async def aplikasi(fabrik, hasil_analisis):
    async def sesi_uji():
        async with fabrik() as s:
            yield s

    lama = (getattr(app.state, "model", None), getattr(app.state, "pembatas", None))
    app.dependency_overrides[ambil_sesi] = sesi_uji
    app.state.model = ModelPalsu()
    app.state.pembatas = None
    yield app
    app.dependency_overrides.clear()
    app.state.model, app.state.pembatas = lama


def klien_baru(aplikasi_) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=aplikasi_), base_url="http://uji", follow_redirects=False
    )


@pytest.fixture
async def klien(aplikasi) -> AsyncIterator[httpx.AsyncClient]:
    async with klien_baru(aplikasi) as c:
        yield c
