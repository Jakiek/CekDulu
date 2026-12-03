"""Model aktif lewat lifespan ASLI aplikasi (`app.main.lifespan`), bukan penyedia buatan test.

Bug yang dijaga: `main.py` mengoper `app.db.pabrik_sesi` (fungsi yang mengembalikan sessionmaker)
sebagai pabrik sesi, sehingga di produksi `PenyediaModel` selalu gagal membaca versi aktif
(`TypeError`) dan diam-diam memakai model cadangan. Test lain menyuntikkan sessionmaker langsung
sehingga tidak melihatnya. Di sini sambungan DB-nya memakai `app.db` sungguhan, diarahkan ke DB
test lewat `DATABASE_URL`.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import delete

import app.main as modul_main
from app.db import ambil_engine, pabrik_sesi
from app.main import app, lifespan
from app.models import DataLatihTambahan, Pemeriksaan, VersiModel
from ml.dataset import DIR_VERSI_MODEL
from tests.integrasi.conftest import _url_sync
from tests.integrasi.test_versi_model import KEDUA, PERTAMA, Jam, _aktifkan, _daftar_bawaan

PESAN_GAGAL_BACA = "tidak terbaca dari DB"


async def _bersihkan(fabrik) -> None:
    async with fabrik() as s:
        await s.execute(delete(DataLatihTambahan))
        await s.execute(delete(Pemeriksaan))
        await s.execute(delete(VersiModel))
        await s.commit()


@asynccontextmanager
async def _jalankan_lifespan(fabrik, monkeypatch) -> AsyncIterator[dict]:
    """Jalankan `lifespan` asli dengan `app.db` menunjuk DB test dan jam palsu untuk TTL."""
    await _bersihkan(fabrik)
    id_ = await _daftar_bawaan(fabrik)  # KEDUA aktif (keputusan pemilik)

    monkeypatch.setenv("DATABASE_URL", _url_sync())
    monkeypatch.setenv("DIR_VERSI_MODEL", str(DIR_VERSI_MODEL))
    monkeypatch.delenv("METRICS_PATH", raising=False)
    monkeypatch.delenv("MODEL_PATH", raising=False)
    ambil_engine.cache_clear()  # engine dan sessionmaker dibuat ulang dari DATABASE_URL di atas
    pabrik_sesi.cache_clear()

    jam = Jam()
    asli = modul_main.buat_penyedia

    def buat_dengan_jam_palsu(app_state, pabrik, dasar=None, **kw):
        return asli(app_state, pabrik, dasar, ttl=15, jam=jam, **kw)  # sambungan `main` tetap asli

    monkeypatch.setattr(modul_main, "buat_penyedia", buat_dengan_jam_palsu)
    model_lama = app.state.model
    try:
        async with lifespan(app):
            yield {"id": id_, "jam": jam, "penyedia": app.state.penyedia_model}
    finally:
        app.state.model = model_lama
        await ambil_engine().dispose()
        ambil_engine.cache_clear()
        pabrik_sesi.cache_clear()
        await _bersihkan(fabrik)


async def test_lifespan_membaca_versi_aktif_dari_db_bukan_cadangan(fabrik, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    async with _jalankan_lifespan(fabrik, monkeypatch) as ctx:
        penyedia = ctx["penyedia"]
        assert penyedia is not None
        assert penyedia.nama_aktif == KEDUA  # None = jatuh ke cadangan karena DB tidak terbaca
        assert app.state.model is not None
        assert app.state.model.versi == KEDUA
        assert app.state.model.versi_model_id == ctx["id"][KEDUA]  # terhubung ke baris DB
    assert PESAN_GAGAL_BACA not in caplog.text
    assert "cadangan" not in caplog.text


async def test_lifespan_mengikuti_pergantian_versi_setelah_ttl(fabrik, monkeypatch):
    async with _jalankan_lifespan(fabrik, monkeypatch) as ctx:
        penyedia, jam, id_ = ctx["penyedia"], ctx["jam"], ctx["id"]
        awal = await penyedia.ambil()
        assert awal is not None and awal.versi == KEDUA

        await _aktifkan(fabrik, PERTAMA, DIR_VERSI_MODEL, konfirmasi=True)
        jam.t += 14.9
        assert await penyedia.ambil() is awal  # dalam TTL: belum berganti
        assert app.state.model is awal

        jam.t += 0.2  # lewat TTL
        baru = await penyedia.ambil()
        assert baru is not None and baru is not awal
        assert baru.versi == PERTAMA and baru.versi_model_id == id_[PERTAMA]
        assert penyedia.nama_aktif == PERTAMA
        assert app.state.model is baru  # `app.state.model` ikut berganti lewat kait `setelah_ganti`
