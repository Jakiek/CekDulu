"""Riwayat saya (P8) dan Edukasi (P4) dengan PostgreSQL sungguhan."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, func, select

from app.models import ArtikelEdukasi, HasilQr, Pemeriksaan
from app.services.bersama import susun_ringkasan
from app.services.pemeriksaan import hash_sesi
from app.services.putusan import DISCLAIMER, JUDUL, SARAN, Putusan
from app.tugas.isi_edukasi import isi_artikel, muat_artikel
from tests.integrasi.conftest import klien_baru

TOKEN_A = "A" * 22
TOKEN_B = "B" * 22
SEKARANG = datetime.now(UTC)


def _ringkasan(tingkat: str = "waspada", judul: str | None = None, domain=("hadiah-bri.xyz",)):
    return {
        **susun_ringkasan(
            Putusan(
                tingkat=tingkat,  # type: ignore[arg-type]
                judul=JUDUL[tingkat],  # type: ignore[index]
                skor=0.5,
                label_teks="penipuan",
                keyakinan_teks=0.9,
                alasan=["alasan"],
                alasan_utama="alasan",
                saran=SARAN[tingkat],  # type: ignore[index]
                ada_apk=False,
                domain=list(domain),
                disclaimer=DISCLAIMER,
                catatan=[],
            )
        ),
        **({"judul": judul} if judul else {}),
    }


async def _tambah(
    fabrik, token: str | None, *, hari: float = 0, jenis="pesan", ringkasan=None, qr=None
):
    async with fabrik() as s:
        p = Pemeriksaan(
            jenis=jenis,
            label="penipuan",
            sesi_hash=hash_sesi(token) if token else None,
            waktu=SEKARANG - timedelta(days=hari),
            ringkasan=ringkasan,
        )
        if qr:
            p.hasil_qr = [qr]
        s.add(p)
        await s.commit()
        return p.id


async def _sesi_hash_semua(fabrik) -> dict:
    async with fabrik() as s:
        baris = (await s.execute(select(Pemeriksaan.id, Pemeriksaan.sesi_hash))).all()
        return {i: h for i, h in baris}


# ------------------------------------------------------------------ Riwayat


async def test_riwayat_hanya_milik_sesi_sendiri(klien, fabrik):
    await _tambah(fabrik, TOKEN_A, ringkasan=_ringkasan(judul="Milik A"))
    await _tambah(fabrik, TOKEN_B, ringkasan=_ringkasan(judul="Milik B"))
    await _tambah(fabrik, None, ringkasan=_ringkasan(judul="Tanpa sesi"))
    klien.cookies.set("cekdulu_sesi", TOKEN_A)
    r = await klien.get("/riwayat")
    assert r.status_code == 200
    assert "Milik A" in r.text
    assert "Milik B" not in r.text and "Tanpa sesi" not in r.text
    assert r.headers["cache-control"] == "no-store"


async def test_riwayat_tanpa_cookie_atau_cookie_rusak_kosong_ramah(klien, fabrik):
    await _tambah(fabrik, TOKEN_A, ringkasan=_ringkasan(judul="Milik A"))
    r = await klien.get("/riwayat")
    assert r.status_code == 200 and "Belum ada riwayat" in r.text and "Milik A" not in r.text
    assert 'href="/"' in r.text and "set-cookie" not in r.headers
    klien.cookies.set("cekdulu_sesi", "rusak!")
    r = await klien.get("/riwayat")
    assert "Belum ada riwayat" in r.text


async def test_riwayat_batas_30_hari_50_baris_terbaru_di_atas(klien, fabrik):
    await _tambah(fabrik, TOKEN_A, hari=31, ringkasan=_ringkasan(judul="Terlalu lama"))
    await _tambah(fabrik, TOKEN_A, hari=29, ringkasan=_ringkasan(judul="Masih masuk"))
    for i in range(55):
        await _tambah(
            fabrik, TOKEN_A, hari=0.001 * (i + 1), ringkasan=_ringkasan(judul=f"Nomor {i:02d}")
        )
    klien.cookies.set("cekdulu_sesi", TOKEN_A)
    html = (await klien.get("/riwayat")).text
    assert html.count('class="baris-riwayat') == 50
    assert "Terlalu lama" not in html
    assert "Masih masuk" not in html  # baris ke-57 terlama terpotong oleh batas 50
    # Terbaru di atas: Nomor 00 paling baru.
    assert html.index("Nomor 00") < html.index("Nomor 01") < html.index("Nomor 49")
    assert "Nomor 50" not in html


async def test_riwayat_dalam_30_hari_tampil_dengan_tingkat_waktu_dan_domain(klien, fabrik):
    await _tambah(fabrik, TOKEN_A, hari=29, ringkasan=_ringkasan("bahaya", "Berbahaya sekali"))
    klien.cookies.set("cekdulu_sesi", TOKEN_A)
    html = (await klien.get("/riwayat")).text
    assert "Berbahaya sekali" in html and "kartu-bahaya" in html and "ikon.svg#perisai-x" in html
    assert ">Bahaya<" in html and "ha********.xyz" in html and "hadiah-bri.xyz" not in html
    assert "Pesan" in html


async def test_riwayat_qris_dan_ringkasan_kosong(klien, fabrik):
    await _tambah(
        fabrik,
        TOKEN_A,
        jenis="gambar_qr",
        qr=HasilQr(jenis_isi="qris", qris_merchant="Warung Fiktif <b>"),
    )
    await _tambah(fabrik, TOKEN_A, jenis="gambar_qr", qr=HasilQr(jenis_isi="qris"))
    await _tambah(fabrik, TOKEN_A, jenis="pesan", ringkasan={"tingkat": "aneh"})
    klien.cookies.set("cekdulu_sesi", TOKEN_A)
    html = (await klien.get("/riwayat")).text
    assert "Kode QRIS: Warung Fiktif &lt;b&gt;" in html and "<b>" not in html
    assert html.count("Hasil tidak tersedia") == 2
    assert "Gambar QR" in html


async def test_riwayat_escape_judul_dan_domain_dari_db(klien, fabrik):
    jahat = _ringkasan(judul="<script>alert(1)</script>")
    jahat["domain_tersamar"] = ["<img src=x onerror=1>"]
    await _tambah(fabrik, TOKEN_A, ringkasan=jahat)
    klien.cookies.set("cekdulu_sesi", TOKEN_A)
    html = (await klien.get("/riwayat")).text
    assert "<script>alert" not in html and "&lt;script&gt;" in html
    assert "<img src=x" not in html


async def test_riwayat_tidak_memuat_teks_pesan(klien, fabrik, hasil_analisis):
    rahasia = "RAHASIA-PENGGUNA-4471 transfer ke rekening 1234567890"
    r = await klien.post("/cek", data={"teks": rahasia})
    assert r.status_code == 200
    html = (await klien.get("/riwayat")).text
    assert "RAHASIA-PENGGUNA-4471" not in html and "1234567890" not in html
    assert html.count('class="baris-riwayat') == 1


async def test_hapus_mengosongkan_hanya_milik_sendiri(klien, fabrik):
    milik_a = await _tambah(fabrik, TOKEN_A, ringkasan=_ringkasan(judul="Milik A"))
    lama_a = await _tambah(fabrik, TOKEN_A, hari=40, ringkasan=_ringkasan(judul="Lama A"))
    milik_b = await _tambah(fabrik, TOKEN_B, ringkasan=_ringkasan(judul="Milik B"))
    klien.cookies.set("cekdulu_sesi", TOKEN_A)
    r = await klien.post("/riwayat/hapus")
    assert r.status_code == 303 and r.headers["location"] == "/riwayat?hapus=ok"
    assert r.headers["cache-control"] == "no-store"
    sesudah = await _sesi_hash_semua(fabrik)
    assert sesudah[milik_a] is None and sesudah[lama_a] is None
    assert sesudah[milik_b] == hash_sesi(TOKEN_B)
    async with fabrik() as s:  # data statistik tetap ada
        assert await s.scalar(select(func.count()).select_from(Pemeriksaan)) == 3
    html = (await klien.get("/riwayat?hapus=ok")).text
    assert "Belum ada riwayat" in html and "sudah dihapus" in html
    klien.cookies.set("cekdulu_sesi", TOKEN_B)
    assert "Milik B" in (await klien.get("/riwayat")).text


async def test_hapus_dengan_origin_atau_referer_asing_ditolak(klien, fabrik):
    id_ = await _tambah(fabrik, TOKEN_A, ringkasan=_ringkasan(judul="Milik A"))
    klien.cookies.set("cekdulu_sesi", TOKEN_A)
    for header in (
        {"Origin": "https://jahat.example"},
        {"Origin": "null"},
        {"Referer": "https://jahat.example/halaman"},
    ):
        r = await klien.post("/riwayat/hapus", headers=header)
        assert r.status_code == 403, header
        assert (await _sesi_hash_semua(fabrik))[id_] == hash_sesi(TOKEN_A)
    # Asal sendiri diterima.
    r = await klien.post("/riwayat/hapus", headers={"Origin": "http://uji"})
    assert r.status_code == 303
    assert (await _sesi_hash_semua(fabrik))[id_] is None


async def test_hapus_tanpa_cookie_tidak_menyentuh_siapa_pun(klien, fabrik):
    id_ = await _tambah(fabrik, None, ringkasan=_ringkasan(judul="Tanpa sesi"))
    milik_a = await _tambah(fabrik, TOKEN_A, ringkasan=_ringkasan(judul="Milik A"))
    r = await klien.post("/riwayat/hapus")
    assert r.status_code == 303
    sesudah = await _sesi_hash_semua(fabrik)
    assert sesudah[id_] is None and sesudah[milik_a] == hash_sesi(TOKEN_A)


async def test_halaman_konfirmasi_tidak_mengubah_data(klien, fabrik):
    id_ = await _tambah(fabrik, TOKEN_A, ringkasan=_ringkasan())
    klien.cookies.set("cekdulu_sesi", TOKEN_A)
    r = await klien.get("/riwayat/hapus")
    assert r.status_code == 200 and 'method="post" action="/riwayat/hapus"' in r.text
    assert "Ya, hapus riwayat saya" in r.text and 'href="/riwayat"' in r.text
    assert r.headers["cache-control"] == "no-store"
    assert (await _sesi_hash_semua(fabrik))[id_] == hash_sesi(TOKEN_A)


# ------------------------------------------------------------------ Edukasi


@pytest.fixture
async def bersih_edukasi(fabrik):
    async def kosongkan():
        async with fabrik() as s:
            await s.execute(delete(ArtikelEdukasi))
            await s.commit()

    await kosongkan()
    yield
    await kosongkan()


async def _jumlah_artikel(fabrik) -> int:
    async with fabrik() as s:
        return await s.scalar(select(func.count()).select_from(ArtikelEdukasi)) or 0


async def test_pengisi_idempoten_dan_aman_bersamaan(fabrik, bersih_edukasi):
    async with fabrik() as s:
        assert await isi_artikel(s) == 6
    assert await _jumlah_artikel(fabrik) == 6
    async with fabrik() as s:
        await isi_artikel(s)
    assert await _jumlah_artikel(fabrik) == 6

    async def satu():
        async with fabrik() as s:
            await isi_artikel(s)

    await asyncio.gather(satu(), satu(), satu())
    assert await _jumlah_artikel(fabrik) == 6
    async with fabrik() as s:
        modus = set((await s.scalars(select(ArtikelEdukasi.modus))).all())
    assert modus == {"apk", "qris", "lowongan", "investasi", "judol", "hadiah"}


async def test_pengisi_memperbarui_isi_tetapi_tidak_menerbitkan_ulang(fabrik, bersih_edukasi):
    async with fabrik() as s:
        await isi_artikel(s)
        a = await s.scalar(select(ArtikelEdukasi).where(ArtikelEdukasi.modus == "apk"))
        a.diterbitkan = False
        a.judul = "Judul lama"
        await s.commit()
    async with fabrik() as s:
        await isi_artikel(s)
        a = await s.scalar(select(ArtikelEdukasi).where(ArtikelEdukasi.modus == "apk"))
        assert a.judul == muat_artikel()[0]["judul"] and a.diterbitkan is False
        assert json.loads(a.isi)["ringkasan"]


async def test_daftar_edukasi_enam_kartu_dan_artikel_terbuka(klien, fabrik, bersih_edukasi):
    async with fabrik() as s:
        await isi_artikel(s)
    r = await klien.get("/edukasi")
    assert r.status_code == 200 and r.text.count('class="kartu-edukasi"') == 6
    assert "APK berkedok kurir, undangan, atau tagihan" in r.text and "QRIS palsu" in r.text
    for rujukan in ("apk", "qris", "lowongan", "investasi", "judol", "hadiah"):
        a = await klien.get(f"/edukasi/{rujukan}")
        assert a.status_code == 200, rujukan
        assert "Ciri-cirinya" in a.text and "Yang sebaiknya kamu lakukan" in a.text
        assert "Laporkan ke bank kamu atau ke IASC/OJK." in a.text
    apk = (await klien.get("/edukasi/apk")).text
    assert 'rel="noopener noreferrer"' in apk and "https://www.bi.go.id/" in apk
    hadiah = (await klien.get("/edukasi/hadiah")).text
    assert "<p>-</p>" in hadiah
    # Akses lewat nomor id juga bekerja.
    async with fabrik() as s:
        id_apk = await s.scalar(select(ArtikelEdukasi.id).where(ArtikelEdukasi.modus == "apk"))
    assert (await klien.get(f"/edukasi/{id_apk}")).status_code == 200
    assert f'href="/edukasi/{id_apk}"' in r.text


async def test_artikel_tidak_terbit_tidak_tampil(klien, fabrik, bersih_edukasi):
    async with fabrik() as s:
        await isi_artikel(s)
        a = await s.scalar(select(ArtikelEdukasi).where(ArtikelEdukasi.modus == "judol"))
        a.diterbitkan = False
        id_judol = a.id
        await s.commit()
    r = await klien.get("/edukasi")
    assert r.text.count('class="kartu-edukasi"') == 5 and "Judi online" not in r.text
    assert (await klien.get(f"/edukasi/{id_judol}")).status_code == 404
    assert (await klien.get("/edukasi/judol")).status_code == 404


@pytest.mark.parametrize("rujukan", ["99999", "0", "tidak-ada", "abc", "9" * 40, "%E0%A4%A"])
async def test_artikel_tidak_ada_404(klien, fabrik, bersih_edukasi, rujukan):
    async with fabrik() as s:
        await isi_artikel(s)
    r = await klien.get(f"/edukasi/{rujukan}")
    assert r.status_code == 404 and "Halaman tidak ditemukan" in r.text


async def test_isi_berbahaya_di_escape(klien, fabrik, bersih_edukasi):
    isi = {
        "ringkasan": "<script>alert('r')</script>",
        "ciri": ["<img src=x onerror=alert(1)>"],
        "yang_harus_dilakukan": ["<b>tebal</b>"],
        "sumber": [
            {"nama": "<i>nama</i>", "url": 'https://contoh.id/"><script>x()</script>'},
            {"nama": "skema jahat", "url": "javascript:alert(1)"},
        ],
    }
    async with fabrik() as s:
        s.add(
            ArtikelEdukasi(judul="<u>Judul</u>", modus="uji", isi=json.dumps(isi), diterbitkan=True)
        )
        await s.commit()
        id_ = await s.scalar(select(ArtikelEdukasi.id))
    for path in (f"/edukasi/{id_}", "/edukasi"):
        html = (await klien.get(path)).text
        assert "<script>alert" not in html and "<script>x()" not in html
        assert "<img src=x" not in html and "<b>tebal" not in html and "<u>Judul" not in html
        assert "&lt;script&gt;" in html
    html = (await klien.get(f"/edukasi/{id_}")).text
    assert "javascript:" not in html
    assert "&lt;i&gt;nama&lt;/i&gt;" in html


async def test_isi_rusak_tidak_menjatuhkan_halaman(klien, fabrik, bersih_edukasi):
    async with fabrik() as s:
        s.add(ArtikelEdukasi(judul="Rusak", modus="rusak", isi="{bukan json", diterbitkan=True))
        await s.commit()
    assert (await klien.get("/edukasi")).status_code == 200
    assert (await klien.get("/edukasi/rusak")).status_code == 200


async def test_edukasi_dan_riwayat_tanpa_cookie_baru_tidak_memasang_cookie(aplikasi, fabrik):
    async with klien_baru(aplikasi) as c:
        for path in ("/edukasi", "/riwayat"):
            r = await c.get(path)
            assert "set-cookie" not in r.headers
