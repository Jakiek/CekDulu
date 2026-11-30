"""Fixture DB: butuh Postgres sungguhan lewat DATABASE_URL_TEST, jika tidak ada modul di-skip."""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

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
