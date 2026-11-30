"""Hasil bersama dengan PostgreSQL sungguhan (rancangan §7-§8).

Berbeda dari test skema, data di sini di-commit (service melakukan commit sendiri dan test
konkurensi butuh sesi terpisah), lalu dibersihkan lewat fixture `fabrik`.
"""

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.db import ambil_engine, pabrik_sesi
from app.models import HasilBersama, Pemeriksaan
from app.services import bersama
from app.services.bersama import (
    MASA_BERLAKU,
    bersihkan_kedaluwarsa,
    buat_hasil_bersama,
    buat_token,
    buka_hasil_bersama,
    hash_token,
    susun_ringkasan,
)
from app.services.putusan import DISCLAIMER, JUDUL, SARAN, Putusan
from app.tugas import bersihkan as tugas_bersihkan

T0 = datetime(2026, 3, 1, 8, 0, tzinfo=UTC)
RINGKASAN = susun_ringkasan(
    Putusan(
        tingkat="bahaya",
        judul=JUDUL["bahaya"],
        skor=1.0,
        label_teks="penipuan",
        keyakinan_teks=0.9,
        alasan=["Tautan ini mengunduh aplikasi Android."],
        alasan_utama="Tautan ini mengunduh aplikasi Android.",
        saran=SARAN["bahaya"],
        ada_apk=True,
        domain=["hadiah-bri.xyz"],
        disclaimer=DISCLAIMER,
        catatan=[],
    )
)


def _url_async(url_sync: str) -> str:
    if url_sync.startswith("postgresql://"):
        return "postgresql+psycopg://" + url_sync.removeprefix("postgresql://")
    return url_sync


@pytest.fixture
async def fabrik(engine) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Pabrik sesi async ke DB uji. Semua pemeriksaan (dan hasil bersamanya) dihapus di akhir."""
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


async def _pemeriksaan(pabrik: async_sessionmaker[AsyncSession]):
    async with pabrik() as s:
        p = Pemeriksaan(jenis="pesan", label="penipuan")
        s.add(p)
        await s.commit()
        return p.id


async def _baris(pabrik, token: str) -> HasilBersama | None:
    async with pabrik() as s:
        return await s.scalar(
            select(HasilBersama).where(HasilBersama.token_hash == hash_token(token))
        )


async def test_buat_lalu_buka_menaikkan_penghitung(fabrik):
    pid = await _pemeriksaan(fabrik)
    async with fabrik() as s:
        token = await buat_hasil_bersama(s, pid, RINGKASAN, sekarang=T0)
    assert (await _baris(fabrik, token)).jumlah_dibuka == 0

    for ke in (1, 2):
        async with fabrik() as s:
            hasil = await buka_hasil_bersama(s, token, sekarang=T0 + timedelta(hours=1))
        assert hasil.status == "ok"
        assert hasil.ringkasan == RINGKASAN
        assert (await _baris(fabrik, token)).jumlah_dibuka == ke


async def test_db_hanya_berisi_hash_bukan_token_mentah(fabrik):
    pid = await _pemeriksaan(fabrik)
    async with fabrik() as s:
        token = await buat_hasil_bersama(s, pid, RINGKASAN, sekarang=T0)
        baris = (await s.execute(text("select row_to_json(h)::text from hasil_bersama h"))).all()
    assert len(baris) == 1
    isi = json.loads(baris[0][0])
    assert isi["token_hash"] == hash_token(token)
    assert len(isi["token_hash"]) == 64
    for nilai in isi.values():
        assert token not in json.dumps(nilai)
    assert token not in baris[0][0]
    # Token juga tidak boleh ada di tabel lain (mis. pemeriksaan) lewat dump baris.
    async with fabrik() as s:
        semua = (await s.execute(text("select row_to_json(p)::text from pemeriksaan p"))).all()
    assert all(token not in b[0] for b in semua)


async def test_masa_berlaku_tujuh_hari(fabrik):
    pid = await _pemeriksaan(fabrik)
    async with fabrik() as s:
        token = await buat_hasil_bersama(s, pid, RINGKASAN, sekarang=T0)
    baris = await _baris(fabrik, token)
    assert MASA_BERLAKU == timedelta(days=7)
    assert baris.kedaluwarsa_pada == T0 + timedelta(days=7)
    assert baris.dibuat_pada == T0


async def test_lewat_tujuh_hari_kedaluwarsa_dan_tidak_menaikkan_penghitung(fabrik):
    pid = await _pemeriksaan(fabrik)
    async with fabrik() as s:
        token = await buat_hasil_bersama(s, pid, RINGKASAN, sekarang=T0)

    batas = T0 + timedelta(days=7)
    async with fabrik() as s:
        assert (await buka_hasil_bersama(s, token, sekarang=batas)).status == "ok"
    for sekarang in (batas + timedelta(seconds=1), T0 + timedelta(days=30)):
        async with fabrik() as s:
            hasil = await buka_hasil_bersama(s, token, sekarang=sekarang)
        assert hasil.status == "kedaluwarsa"
        assert hasil.ringkasan is None
    assert (await _baris(fabrik, token)).jumlah_dibuka == 1


async def test_token_acak_lain_tidak_ada(fabrik):
    pid = await _pemeriksaan(fabrik)
    async with fabrik() as s:
        await buat_hasil_bersama(s, pid, RINGKASAN, sekarang=T0)
    for _ in range(5):
        async with fabrik() as s:
            assert (await buka_hasil_bersama(s, buat_token(), sekarang=T0)).status == "tidak_ada"


@pytest.mark.parametrize(
    "token",
    [
        "",
        "../",
        "../../etc/passwd",
        "a" * 500,
        "a" * 15,
        "x'; DROP TABLE hasil_bersama;--",
        "é" * 22,
    ],
)
async def test_token_berformat_aneh_tidak_ada_tanpa_query(fabrik, token, monkeypatch):
    async def terlarang(self, *a, **kw):
        raise AssertionError("tidak boleh ada query untuk token berformat tidak wajar")

    monkeypatch.setattr(AsyncSession, "execute", terlarang)
    monkeypatch.setattr(AsyncSession, "scalar", terlarang)
    async with fabrik() as s:
        hasil = await buka_hasil_bersama(s, token, sekarang=T0)
    assert hasil.status == "tidak_ada"


async def test_bersihkan_hanya_menghapus_yang_lewat_dan_idempoten(fabrik):
    pid = await _pemeriksaan(fabrik)
    async with fabrik() as s:
        lama1 = await buat_hasil_bersama(s, pid, RINGKASAN, sekarang=T0 - timedelta(days=10))
        lama2 = await buat_hasil_bersama(s, pid, RINGKASAN, sekarang=T0 - timedelta(days=8))
        tepat = await buat_hasil_bersama(s, pid, RINGKASAN, sekarang=T0 - timedelta(days=7))
        baru = await buat_hasil_bersama(s, pid, RINGKASAN, sekarang=T0)

    async with fabrik() as s:
        assert await bersihkan_kedaluwarsa(s, sekarang=T0) == 2
    assert await _baris(fabrik, lama1) is None
    assert await _baris(fabrik, lama2) is None
    # kedaluwarsa_pada == sekarang belum "lewat": dipertahankan, sama dengan aturan buka.
    assert await _baris(fabrik, tepat) is not None
    assert await _baris(fabrik, baru) is not None

    async with fabrik() as s:
        assert await bersihkan_kedaluwarsa(s, sekarang=T0) == 0
    async with fabrik() as s:
        assert await bersihkan_kedaluwarsa(s, sekarang=T0 + timedelta(days=8)) == 2
    async with fabrik() as s:
        assert await s.scalar(select(func.count()).select_from(HasilBersama)) == 0


async def test_hapus_pemeriksaan_menghapus_hasil_bersama(fabrik):
    pid = await _pemeriksaan(fabrik)
    async with fabrik() as s:
        token = await buat_hasil_bersama(s, pid, RINGKASAN, sekarang=T0)
    assert await _baris(fabrik, token) is not None
    async with fabrik() as s:
        await s.execute(delete(Pemeriksaan).where(Pemeriksaan.id == pid))
        await s.commit()
    assert await _baris(fabrik, token) is None
    async with fabrik() as s:
        assert (await buka_hasil_bersama(s, token, sekarang=T0)).status == "tidak_ada"


async def test_pembukaan_bersamaan_tepat_sepuluh(fabrik):
    pid = await _pemeriksaan(fabrik)
    async with fabrik() as s:
        token = await buat_hasil_bersama(s, pid, RINGKASAN, sekarang=T0)

    async def buka():
        async with fabrik() as s:
            return await buka_hasil_bersama(s, token, sekarang=T0)

    hasil = await asyncio.gather(*(buka() for _ in range(10)))
    assert [h.status for h in hasil] == ["ok"] * 10
    assert (await _baris(fabrik, token)).jumlah_dibuka == 10


async def test_tabrakan_hash_dicoba_ulang(fabrik, monkeypatch):
    pid = await _pemeriksaan(fabrik)
    async with fabrik() as s:
        t1 = await buat_hasil_bersama(s, pid, RINGKASAN, sekarang=T0)
    segar = buat_token()
    urutan = iter([t1, t1, segar])
    monkeypatch.setattr(bersama, "buat_token", lambda: next(urutan))
    async with fabrik() as s:
        t2 = await buat_hasil_bersama(s, pid, RINGKASAN, sekarang=T0)
    assert t2 == segar
    assert await _baris(fabrik, t1) is not None
    assert await _baris(fabrik, t2) is not None


async def test_tabrakan_terus_menerus_menyerah_setelah_tiga_kali(fabrik, monkeypatch):
    pid = await _pemeriksaan(fabrik)
    async with fabrik() as s:
        t1 = await buat_hasil_bersama(s, pid, RINGKASAN, sekarang=T0)
    panggilan = []

    def tetap():
        panggilan.append(1)
        return t1

    monkeypatch.setattr(bersama, "buat_token", tetap)
    async with fabrik() as s:
        with pytest.raises(RuntimeError):
            await buat_hasil_bersama(s, pid, RINGKASAN, sekarang=T0)
        # Sesi tetap sehat setelah gagal.
        assert await s.scalar(select(func.count()).select_from(HasilBersama)) == 1
    assert len(panggilan) == bersama.PERCOBAAN_MAKS


async def test_galat_selain_tabrakan_token_tidak_dicoba_ulang(fabrik, monkeypatch):
    import uuid

    panggilan = []
    asli = bersama.buat_token

    def hitung():
        panggilan.append(1)
        return asli()

    monkeypatch.setattr(bersama, "buat_token", hitung)
    async with fabrik() as s:
        with pytest.raises(IntegrityError):
            await buat_hasil_bersama(s, uuid.uuid4(), RINGKASAN, sekarang=T0)
    assert len(panggilan) == 1


async def test_waktu_naif_ditolak_service(fabrik):
    pid = await _pemeriksaan(fabrik)
    async with fabrik() as s:
        with pytest.raises(ValueError):
            await buat_hasil_bersama(s, pid, RINGKASAN, sekarang=datetime(2026, 1, 1))


@pytest.mark.parametrize(
    "ringkasan",
    [
        {},
        {**RINGKASAN, "teks_pesan": "isi pesan asli"},
        {k: v for k, v in RINGKASAN.items() if k != "saran"},
        {"alasan": "hanya ini"},
    ],
)
async def test_ringkasan_di_luar_susun_ringkasan_ditolak(fabrik, ringkasan):
    pid = await _pemeriksaan(fabrik)
    async with fabrik() as s:
        with pytest.raises(ValueError):
            await buat_hasil_bersama(s, pid, ringkasan, sekarang=T0)
    async with fabrik() as s:
        assert await s.scalar(select(func.count()).select_from(HasilBersama)) == 0


async def test_sesi_tetap_dipakai_setelah_buka_gagal(fabrik):
    """Jalur gagal tidak me-rollback; sesi yang sama bisa dipakai lagi."""
    pid = await _pemeriksaan(fabrik)
    async with fabrik() as s:
        token = await buat_hasil_bersama(s, pid, RINGKASAN, sekarang=T0)
        assert (await buka_hasil_bersama(s, buat_token(), sekarang=T0)).status == "tidak_ada"
        assert (await buka_hasil_bersama(s, token, sekarang=T0)).status == "ok"
        kedaluwarsa = await buka_hasil_bersama(s, token, sekarang=T0 + timedelta(days=8))
        assert kedaluwarsa.status == "kedaluwarsa"
        assert (await buka_hasil_bersama(s, token, sekarang=T0)).status == "ok"
    assert (await _baris(fabrik, token)).jumlah_dibuka == 2


async def test_default_sekarang_memakai_waktu_nyata(fabrik):
    pid = await _pemeriksaan(fabrik)
    async with fabrik() as s:
        token = await buat_hasil_bersama(s, pid, RINGKASAN)
    async with fabrik() as s:
        assert (await buka_hasil_bersama(s, token)).status == "ok"
    async with fabrik() as s:
        assert await bersihkan_kedaluwarsa(s) == 0


def test_tugas_bersihkan_main_mencetak_jumlah_tanpa_token(engine, monkeypatch, capsys):
    """`python -m app.tugas.bersihkan`: jalur sinkron karena `main()` memakai asyncio.run."""
    url = str(engine.url.render_as_string(hide_password=False))
    monkeypatch.setenv("DATABASE_URL", url)
    ambil_engine.cache_clear()
    pabrik_sesi.cache_clear()
    token = buat_token()
    sekarang = datetime.now(UTC)
    try:
        with Session(engine) as s:
            p = Pemeriksaan(jenis="pesan", label="penipuan")
            s.add(p)
            s.flush()
            s.add(
                HasilBersama(
                    token_hash=hash_token(token),
                    pemeriksaan_id=p.id,
                    ringkasan=RINGKASAN,
                    kedaluwarsa_pada=sekarang - timedelta(days=1),
                )
            )
            s.commit()
        tugas_bersihkan.main()
        keluaran = capsys.readouterr().out
        assert "1" in keluaran
        assert token not in keluaran
        assert hash_token(token) not in keluaran
        with Session(engine) as s:
            assert s.scalar(select(func.count()).select_from(HasilBersama)) == 0
        tugas_bersihkan.main()
        assert "0" in capsys.readouterr().out
    finally:
        with Session(engine) as s:
            s.execute(delete(Pemeriksaan))
            s.commit()
        ambil_engine.cache_clear()
        pabrik_sesi.cache_clear()
