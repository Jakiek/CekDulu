"""Dua `alembic upgrade head` bersamaan pada database kosong harus sama-sama berhasil.

Terjadi nyata saat dua VM menyala bersama dan keduanya menjalankan `docker/entrypoint.sh`
(`set -e`): tanpa kunci, salah satunya gagal membuat tabel yang baru dibuat yang lain, keluar
dengan kode 1, dan entrypoint-nya mati. Database dibuat khusus untuk test ini di server yang
sama dengan `DATABASE_URL_TEST` (butuh hak CREATE DATABASE; jika tidak ada, test di-skip).
"""

import io
import os
import subprocess
import sys
import time
import uuid
from collections.abc import Iterator

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import DBAPIError

import app.models  # noqa: F401  (mendaftarkan semua tabel ke metadata)
from app.db import Basis
from tests.integrasi.conftest import ROOT, URL_UJI, _url_sync

# Proses anak: impor semuanya lebih dulu, tunggu hingga detik yang sama, lalu migrasi. Tanpa
# penantian, selisih waktu impor antarproses sudah cukup membuat balapan jarang terjadi.
KODE_ANAK = """
import sys, time
import app.models, app.config, app.db
from alembic.config import main
selisih = float(sys.argv[1]) - time.time()
if selisih > 0:
    time.sleep(selisih)
main(argv=["upgrade", "head"])
"""
JEDA_MULAI_DETIK = 3.0  # cukup untuk mengimpor aplikasi di kedua proses
BATAS_WAKTU_DETIK = 120
PUTARAN = 3  # database baru tiap putaran; balapan tidak selalu terjadi di satu putaran


@pytest.fixture
def url_kosong() -> Iterator[URL]:
    """URL database kosong baru di server `DATABASE_URL_TEST`; dihapus sesudahnya."""
    nama = f"cekdulu_balapan_{uuid.uuid4().hex[:10]}"
    admin = create_engine(_url_sync(), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as sambungan:
            sambungan.execute(text(f'CREATE DATABASE "{nama}"'))
    except DBAPIError as galat:
        admin.dispose()
        pytest.skip(f"tidak bisa membuat database uji: {type(galat.orig).__name__}")
    try:
        yield make_url(URL_UJI or "").set(database=nama, drivername="postgresql+psycopg")
    finally:
        with admin.connect() as sambungan:
            sambungan.execute(text(f'DROP DATABASE IF EXISTS "{nama}" WITH (FORCE)'))
        admin.dispose()


def _jalankan_bersamaan(url: URL, jumlah: int = 2) -> list[tuple[int, str]]:
    env = {**os.environ, "DATABASE_URL": url.render_as_string(hide_password=False)}
    mulai = time.time() + JEDA_MULAI_DETIK
    proses = [
        subprocess.Popen(  # noqa: S603  (argumen tetap: interpreter ini dan kode di atas)
            [sys.executable, "-c", KODE_ANAK, str(mulai)],
            cwd=ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        for _ in range(jumlah)
    ]
    hasil = []
    for p in proses:
        keluaran, _ = p.communicate(timeout=BATAS_WAKTU_DETIK)
        hasil.append((p.returncode, keluaran))
    return hasil


def _head() -> str:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "app" / "migrasi"))
    head = ScriptDirectory.from_config(cfg).get_current_head()
    assert head is not None
    return head


@pytest.mark.parametrize("putaran", range(PUTARAN))
def test_dua_alembic_upgrade_bersamaan_pada_db_kosong_keduanya_berhasil(url_kosong, putaran):
    hasil = _jalankan_bersamaan(url_kosong)
    assert [kode for kode, _ in hasil] == [0, 0], "\n---\n".join(k for _, k in hasil)

    mesin = create_engine(url_kosong.render_as_string(hide_password=False))
    try:
        with mesin.connect() as sambungan:
            tabel = set(inspect(sambungan).get_table_names())
            versi = sambungan.scalar(text("SELECT version_num FROM alembic_version"))
            kunci_tersisa = sambungan.scalar(
                text("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND granted")
            )
    finally:
        mesin.dispose()
    assert set(Basis.metadata.tables) <= tabel  # skema lengkap
    assert versi == _head()
    assert kunci_tersisa == 0  # kunci advisory dilepas bersama selesainya proses


def test_upgrade_ulang_pada_db_yang_sudah_di_head_tidak_menunggu_atau_gagal(url_kosong):
    assert [k for k, _ in _jalankan_bersamaan(url_kosong, 1)] == [0]
    assert [k for k, _ in _jalankan_bersamaan(url_kosong, 2)] == [0, 0]


def test_mode_offline_tidak_memakai_kunci_advisory(monkeypatch):
    """`--sql` tidak membuka koneksi; kunci hanya untuk migrasi online di PostgreSQL."""
    monkeypatch.setenv("DATABASE_URL", _url_sync())
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "app" / "migrasi"))
    cfg.output_buffer = io.StringIO()
    command.upgrade(cfg, "head", sql=True)
    sql = cfg.output_buffer.getvalue()
    assert "CREATE TABLE" in sql and "advisory" not in sql.lower()
