"""Laporan pengguna (W4) dengan PostgreSQL sungguhan: penyamaran, duplikat, constraint, log."""

from __future__ import annotations

import asyncio
import logging

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from app.models import DataLatihTambahan, Laporan
from app.services import laporan as layanan
from app.services.pemeriksaan import PANJANG_TEKS_MAKS
from tests.integrasi.conftest import klien_baru

HP = "0812-3456-7890"
REKENING = "1234567890123"
EMAIL = "budi.santoso@contoh.co.id"
URL = "https://hadiah-bri.xyz/klaim?token=rahasia"
ASLI = f"Selamat! Hubungi {HP}, transfer ke rekening {REKENING}, email {EMAIL} atau buka {URL}"
FORM = {"persetujuan": "ya", "label_usulan": "penipuan"}
HTMX = {"HX-Request": "true"}


@pytest.fixture(autouse=True)
async def _bersihkan(fabrik):
    yield
    async with fabrik() as s:
        await s.execute(delete(DataLatihTambahan))
        await s.execute(delete(Laporan))
        await s.commit()


async def _semua(fabrik) -> list[Laporan]:
    async with fabrik() as s:
        return list((await s.scalars(select(Laporan).order_by(Laporan.id))).all())


def _semua_kolom_teks(baris: list[Laporan]) -> str:
    return " ".join(f"{b.teks_tersamarkan} {b.label_usulan} {b.status}" for b in baris)


# ------------------------------------------------------------------ penyamaran dan penyimpanan


async def test_laporan_tersimpan_tersamarkan_dan_teks_asli_tidak_ada_di_db(klien, fabrik):
    r = await klien.post("/laporan", data={**FORM, "teks": ASLI})
    assert r.status_code == 200
    (lap,) = await _semua(fabrik)
    for rahasia in (HP, "3456-7890", REKENING, EMAIL, "budi.santoso", "hadiah-bri", "rahasia"):
        assert rahasia not in lap.teks_tersamarkan
    assert "[angka]" in lap.teks_tersamarkan and "[email]" in lap.teks_tersamarkan
    assert "[tautan]" in lap.teks_tersamarkan
    assert (lap.status, lap.label_usulan, lap.persetujuan) == ("menunggu", "penipuan", True)
    assert lap.dimoderasi_oleh is None


async def test_balasan_menampilkan_teks_yang_benar_benar_tersimpan(klien, fabrik):
    r = await klien.post("/laporan", data={**FORM, "teks": ASLI})
    (lap,) = await _semua(fabrik)
    assert "Terima kasih sudah melapor" in r.text
    from html import escape

    assert escape(lap.teks_tersamarkan) in r.text
    for rahasia in (HP, REKENING, EMAIL, "hadiah-bri"):
        assert rahasia not in r.text
    assert r.headers["Cache-Control"] == "no-store"


async def test_htmx_balasan_berupa_potongan_untuk_wadah(klien):
    r = await klien.post("/laporan", data={**FORM, "teks": "pesan penipuan"}, headers=HTMX)
    assert r.status_code == 200 and "<html" not in r.text
    assert 'id="judul-laporan"' in r.text and "masuk antrean" in r.text


@pytest.mark.parametrize("label", ["penipuan", "promo", "normal"])
async def test_semua_label_usulan_tersimpan(klien, fabrik, label):
    r = await klien.post("/laporan", data={"persetujuan": "ya", "label_usulan": label, "teks": "p"})
    assert r.status_code == 200
    (lap,) = await _semua(fabrik)
    assert lap.label_usulan == label


async def test_teks_tepat_5000_karakter_diterima(klien, fabrik):
    r = await klien.post("/laporan", data={**FORM, "teks": "a" * PANJANG_TEKS_MAKS})
    assert r.status_code == 200
    assert len((await _semua(fabrik))[0].teks_tersamarkan) == PANJANG_TEKS_MAKS


async def test_penolakan_tidak_meninggalkan_baris(klien, fabrik):
    await klien.post("/laporan", data={"teks": ASLI, "label_usulan": "penipuan"})  # tanpa setuju
    await klien.post("/laporan", data={**FORM, "teks": "a" * (PANJANG_TEKS_MAKS + 1)})
    await klien.post("/laporan", data={**FORM, "teks": "  "})
    await klien.post("/laporan", data={"persetujuan": "ya", "label_usulan": "x", "teks": "p"})
    await klien.post(
        "/laporan", data={**FORM, "teks": "p"}, headers={"Origin": "http://jahat.example"}
    )
    assert await _semua(fabrik) == []


# ------------------------------------------------------------------ constraint DB (jaring kedua)


async def test_constraint_db_persetujuan_wajib_true(fabrik):
    async with fabrik() as s:
        s.add(Laporan(teks_tersamarkan="x", label_usulan="penipuan", persetujuan=False))
        with pytest.raises(IntegrityError):
            await s.commit()


async def test_constraint_db_label_dan_status(fabrik):
    for isian in ({"label_usulan": "spam"}, {"status": "selesai"}):
        async with fabrik() as s:
            dasar = {"teks_tersamarkan": "x", "label_usulan": "penipuan", "persetujuan": True}
            s.add(Laporan(**{**dasar, **isian}))
            with pytest.raises(IntegrityError):
                await s.commit()


async def test_service_tidak_bisa_menyimpan_tanpa_label_sah(fabrik):
    async with fabrik() as s:
        with pytest.raises(layanan.LaporanTidakValid):
            await layanan.simpan_laporan(s, "pesan", "spam")
    assert await _semua(fabrik) == []


# ------------------------------------------------------------------ duplikat


async def test_laporan_identik_yang_masih_menunggu_tidak_digandakan(klien, fabrik):
    a = await klien.post("/laporan", data={**FORM, "teks": ASLI})
    b = await klien.post("/laporan", data={**FORM, "teks": ASLI})
    assert a.status_code == b.status_code == 200
    assert len(await _semua(fabrik)) == 1
    assert "masuk antrean" in a.text and "tidak kami simpan dua kali" in b.text


async def test_duplikat_diukur_dari_teks_tersamarkan_bukan_teks_asli(klien, fabrik):
    await klien.post("/laporan", data={**FORM, "teks": "Transfer ke 081234567890 sekarang"})
    b = await klien.post("/laporan", data={**FORM, "teks": "Transfer ke 089999999999   sekarang"})
    assert len(await _semua(fabrik)) == 1
    assert "Transfer ke [nomor HP] sekarang" in b.text


async def test_duplikat_hanya_terhadap_yang_menunggu(klien, fabrik):
    await klien.post("/laporan", data={**FORM, "teks": "pesan sama"})
    for status in ("disetujui", "ditolak"):
        async with fabrik() as s:
            lap = (await s.scalars(select(Laporan).where(Laporan.status == "menunggu"))).one()
            lap.status = status
            await s.commit()
        r = await klien.post("/laporan", data={**FORM, "teks": "pesan sama"})
        assert "masuk antrean" in r.text
    assert [b.status for b in await _semua(fabrik)] == ["disetujui", "ditolak", "menunggu"]


async def test_lima_laporan_identik_bersamaan_hanya_satu_baris(fabrik, aplikasi):
    async def kirim():
        async with klien_baru(aplikasi) as c:
            return await c.post("/laporan", data={**FORM, "teks": "banjir laporan sama"})

    hasil = await asyncio.gather(*(kirim() for _ in range(5)))
    assert {r.status_code for r in hasil} == {200}
    assert len(await _semua(fabrik)) == 1
    assert sum("masuk antrean" in r.text for r in hasil) == 1


async def test_dua_teks_berbeda_keduanya_tersimpan(klien, fabrik):
    await klien.post("/laporan", data={**FORM, "teks": "satu"})
    await klien.post("/laporan", data={**FORM, "teks": "dua"})
    assert len(await _semua(fabrik)) == 2


# ------------------------------------------------------------------ XSS dan log


async def test_xss_di_teks_ter_escape_di_halaman_terima_dan_tersimpan_apa_adanya(klien, fabrik):
    muatan = '<script>alert("xss")</script><img src=x onerror=alert(1)>'
    r = await klien.post("/laporan", data={**FORM, "teks": muatan})
    assert "<script>alert" not in r.text and "<img src=x" not in r.text
    assert "&lt;script&gt;alert(" in r.text
    (lap,) = await _semua(fabrik)
    assert "<script>" in lap.teks_tersamarkan  # disimpan sebagai data; dicegah saat ditampilkan


async def test_teks_asli_tidak_ada_di_log(klien, caplog):
    caplog.set_level(logging.DEBUG)
    rahasia = "Halo RAHASIA-KIRIM-0812-3456-7890-budi@contoh.co.id"
    await klien.post("/laporan", data={**FORM, "teks": rahasia})
    await klien.post("/laporan", data={**FORM, "teks": rahasia})  # duplikat
    await klien.post("/laporan", data={"teks": rahasia})  # tanpa persetujuan
    assert "RAHASIA-KIRIM" not in caplog.text
    assert "0812" not in caplog.text and "budi@contoh" not in caplog.text
    assert any("Laporan diterima" in r.getMessage() for r in caplog.records)


async def test_galat_db_tidak_memuat_teks_asli_di_log(klien, caplog, monkeypatch, fabrik):
    from sqlalchemy.ext.asyncio import AsyncSession

    async def gagal(self, *a, **k):
        raise RuntimeError("tidak boleh dicatat")

    rahasia = "RAHASIA-GAGAL-081234567890"
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(AsyncSession, "commit", gagal)
    with pytest.raises(RuntimeError):  # bukan SQLAlchemyError: dilempar ulang ke server
        await klien.post("/laporan", data={**FORM, "teks": rahasia})
    assert "RAHASIA-GAGAL" not in caplog.text
    monkeypatch.undo()
    assert await _semua(fabrik) == []


async def test_get_formulir_dari_hasil_cek_memuat_wadah_laporan(klien):
    r = await klien.get("/laporan/form", headers=HTMX)
    assert 'name="teks"' in r.text and r.text.count("<form") == 1
    assert (await klien.get("/")).status_code == 200


async def test_jumlah_baris_total_tidak_bertambah_oleh_get(klien, fabrik):
    await klien.get("/laporan/form")
    async with fabrik() as s:
        assert await s.scalar(select(func.count()).select_from(Laporan)) == 0
