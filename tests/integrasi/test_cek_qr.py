"""`POST /cek-qr` dengan PostgreSQL sungguhan (rancangan §6, §8; DoD Fase 5).

Gambar QR dibuat saat test berjalan (`tests/keamanan/gambar_uji.py`). Analisis tautan
dipalsukan seperti di `test_halaman`, jadi tidak ada jaringan sungguhan.
"""

from __future__ import annotations

import re

import pytest
from PIL import Image
from sqlalchemy import select, text

from app.keamanan_http import PembatasLaju
from app.models import HasilQr, HasilUrl, Pemeriksaan
from app.services import pemeriksaan_qr as modul_pemeriksaan_qr
from app.services.gambar_qr import PemeriksaanGambarPenuh
from tests.integrasi.test_halaman import (
    RAHASIA,
    URL_BERBAHAYA,
    _id_pemeriksaan,
    _semua_pemeriksaan,
    _tautan_bersama,
)
from tests.keamanan.gambar_uji import buat_qr, ke_bytes
from tests.unit.test_pemeriksaan import hasil_url
from tests.unit.test_qris import bangun_qris, dasar

HTMX = {"HX-Request": "true"}
PESAN_TIDAK_TERBACA = "QR tidak terbaca. Coba foto lebih dekat dan terang."
PESAN_QRIS_RUSAK = "Kode pembayaran ini tidak bisa dibaca dengan benar."
PESAN_PASTIKAN = "Pastikan nama ini sama dengan toko tempat kamu membayar."


def png_qr(isi: str) -> bytes:
    return ke_bytes(buat_qr(isi), "PNG")


def unggah(png: bytes, nama: str = "qr.png", tipe: str = "image/png") -> dict:
    return {"files": {"gambar": (nama, png, tipe)}}


async def _baris_qr(fabrik) -> list[HasilQr]:
    async with fabrik() as s:
        return list((await s.scalars(select(HasilQr))).all())


async def _kirim(klien, isi: str, **kw):
    return await klien.post("/cek-qr", **unggah(png_qr(isi)), **kw)


# ------------------------------------------------------------------ isi URL, DoD Fase 5


async def test_qr_berisi_url_apk_menghasilkan_bahaya(klien, fabrik, hasil_analisis):
    hasil_analisis.append(hasil_url(URL_BERBAHAYA, apk=True))
    r = await _kirim(klien, URL_BERBAHAYA, headers=HTMX)
    assert r.status_code == 200
    assert "<html" not in r.text
    assert "Bahaya: kemungkinan besar penipuan" in r.text
    assert "putusan-bahaya" in r.text
    assert "Tautan ini mengunduh aplikasi Android" in r.text
    assert f'Isi QR: <span class="isi-qr-teks">{URL_BERBAHAYA}</span>' in r.text
    # Isi dari orang asing ditampilkan sebagai teks, tidak pernah sebagai tautan yang bisa diklik.
    assert 'href="https://hadiah-bri.xyz' not in r.text
    assert "Bagikan ke keluarga" in r.text
    # Isi hanya tautan: model teks tidak dipakai, putusan dari analisis tautan.
    assert "Model menilai" not in r.text and "Kata yang memicu" not in r.text
    assert "Isinya hanya tautan, jadi dinilai dari pemeriksaan tautan." in r.text

    (baris,) = await _semua_pemeriksaan(fabrik)
    assert baris.label is None
    assert baris.jenis == "gambar_qr" and baris.ada_apk is True and baris.jumlah_url == 1
    assert baris.ringkasan["tingkat"] == "bahaya"
    (qr,) = await _baris_qr(fabrik)
    assert qr.pemeriksaan_id == baris.id and qr.jenis_isi == "url"
    assert (qr.qris_merchant, qr.qris_kota, qr.qris_crc_valid) == (None, None, None)
    async with fabrik() as s:
        assert await s.scalar(select(HasilUrl.unduhan_apk)) is True


async def test_bagikan_dari_hasil_qr_url(klien, hasil_analisis):
    hasil_analisis.append(hasil_url(URL_BERBAHAYA, apk=True))
    r = await _kirim(klien, URL_BERBAHAYA, headers=HTMX)
    r = await klien.post("/bagikan", data={"pemeriksaan_id": _id_pemeriksaan(r.text)}, headers=HTMX)
    assert r.status_code == 200
    token = _tautan_bersama(r.text).rsplit("/", 1)[1]
    assert "Kirim lewat WA" in r.text
    r = await klien.get(f"/h/{token}")
    assert r.status_code == 200 and "Bahaya: kemungkinan besar penipuan" in r.text
    assert URL_BERBAHAYA not in r.text


# ------------------------------------------------------------------ isi teks


async def test_qr_berisi_teks_biasa_dinilai_model_dan_tidak_disimpan(klien, fabrik, hasil_analisis):
    isi = f"Selamat anda menang hadiah, hubungi {RAHASIA}"
    r = await _kirim(klien, isi, headers=HTMX)
    assert r.status_code == 200
    assert "mirip penipuan" in r.text and "90%" in r.text
    assert "Isi QR:" in r.text and RAHASIA in r.text  # hanya di tampilan, bukan di DB

    (baris,) = await _semua_pemeriksaan(fabrik)
    assert baris.jenis == "gambar_qr" and baris.label == "penipuan"
    (qr,) = await _baris_qr(fabrik)
    assert qr.jenis_isi == "teks"
    async with fabrik() as s:
        for tabel in ("pemeriksaan", "hasil_url", "hasil_qr", "hasil_bersama"):
            isi_tabel = (await s.execute(text(f"select row_to_json(t)::text from {tabel} t"))).all()  # noqa: S608
            assert all(RAHASIA not in b[0] for b in isi_tabel), tabel


async def test_isi_qr_panjang_dipotong_dan_di_escape(klien):
    isi = "<b>halo</b> " + "a" * 400
    r = await _kirim(klien, isi, headers=HTMX)
    assert "&lt;b&gt;halo&lt;/b&gt;" in r.text and "<b>halo</b>" not in r.text
    baris = re.search(r'<span class="isi-qr-teks">(.*?)</span>', r.text, re.S)
    assert baris and baris.group(1).endswith("…") and len(baris.group(1)) < 200


async def test_lebih_dari_satu_qr_memeriksa_yang_pertama_dengan_catatan(klien, fabrik):
    a, b = buat_qr("Besok rapat jam 9"), buat_qr("Makan siang di kantin")
    kanvas = Image.new("L", (a.width + b.width + 80, max(a.height, b.height)), 255)
    kanvas.paste(a, (0, 0))
    kanvas.paste(b, (a.width + 80, 0))
    r = await klien.post("/cek-qr", **unggah(ke_bytes(kanvas, "PNG")), headers=HTMX)
    assert r.status_code == 200
    assert "Ada 2 kode QR; yang diperiksa yang pertama." in r.text
    assert len(await _semua_pemeriksaan(fabrik)) == 1


async def test_satu_qr_tanpa_catatan_jumlah(klien):
    r = await _kirim(klien, "Besok rapat jam 9", headers=HTMX)
    assert "kode QR; yang diperiksa" not in r.text


# ------------------------------------------------------------------ QRIS


def qris_dummy(**kw) -> str:
    return bangun_qris(dasar(**kw))


async def test_qris_valid_menampilkan_merchant_tanpa_putusan(klien, fabrik):
    r = await _kirim(klien, qris_dummy(), headers=HTMX)
    assert r.status_code == 200 and "<html" not in r.text
    assert 'class="qris-nama">Warung Fiktif Sejahtera<' in r.text
    assert 'class="qris-kota">Kota Fiktif<' in r.text
    assert PESAN_PASTIKAN in r.text
    assert "Statis (kode dipakai berulang)" in r.text and "QRIS nasional" in r.text
    assert "CekDulu tidak punya daftar toko resmi" in r.text
    # Tidak dinilai: tidak ada warna/lencana putusan dan tidak ada Bagikan.
    # Payload mentah tidak jadi baris utama; hanya ada di bagian lipat "Isi kode mentah".
    assert "Isi QR:" not in r.text and "Isi kode mentah" in r.text
    assert r.text.index("Isi kode mentah") > r.text.index("Cek gambar lain")
    for kata in ("putusan-", "BAHAYA", "WASPADA", "Aman sementara", "Bagikan", "pemeriksaan_id"):
        assert kata not in r.text, kata
    assert "Kode ini rusak" not in r.text and "karakter tersembunyi" not in r.text

    (baris,) = await _semua_pemeriksaan(fabrik)
    assert baris.jenis == "gambar_qr" and baris.label is None and baris.skor is None
    assert baris.jumlah_url == 0 and baris.ada_apk is False and baris.ringkasan is None
    assert baris.sesi_hash is not None
    (qr,) = await _baris_qr(fabrik)
    assert qr.jenis_isi == "qris" and qr.qris_crc_valid is True
    assert (qr.qris_merchant, qr.qris_kota) == ("Warung Fiktif Sejahtera", "Kota Fiktif")


async def test_qris_dinamis_dengan_nominal(klien):
    isi = qris_dummy(inisiasi="12", extra=[("54", "25000")])
    r = await _kirim(klien, isi, headers=HTMX)
    assert "Dinamis (kode baru tiap transaksi)" in r.text and "Rp25.000" in r.text


async def test_qris_crc_salah_menampilkan_peringatan(klien, fabrik):
    r = await _kirim(klien, bangun_qris(dasar(), crc="0000"), headers=HTMX)
    assert r.status_code == 200
    assert 'class="kotak waspada"' in r.text
    assert "Kode ini rusak atau isinya sudah diubah." in r.text
    assert "Jangan bayar lewat kode ini; minta kode QR langsung dari kasir." in r.text
    assert "Warung Fiktif Sejahtera" in r.text  # tetap ditunjukkan, tetapi dengan peringatan
    assert "putusan-" not in r.text and "Bagikan" not in r.text
    (qr,) = await _baris_qr(fabrik)
    assert qr.jenis_isi == "qris" and qr.qris_crc_valid is False


async def test_qris_nama_tersembunyi_diperingatkan(klien, monkeypatch):
    # Pembaca OpenCV tidak membaca QR yang memuat karakter bidi/zero-width pada payload sepanjang
    # QRIS (dicatat di laporan), jadi isi QR diberikan langsung ke alur ini.
    from app.services import pemeriksaan_qr

    isi = qris_dummy(merchant="Toko\u202e Uji\u200b")

    async def baca(data: bytes) -> list[str]:
        return [isi]

    monkeypatch.setattr(pemeriksaan_qr, "periksa_gambar", baca)
    r = await _kirim(klien, "isi tidak dipakai", headers=HTMX)
    assert r.status_code == 200
    assert "Nama pada kode ini memuat karakter tersembunyi." in r.text
    assert "\u202e" not in r.text and "\u200b" not in r.text and "Toko Uji" in r.text


async def test_qris_rusak_menampilkan_peringatan_dan_tetap_tercatat(klien, fabrik):
    r = await _kirim(klien, "000201010211" + "x" * 30, headers=HTMX)
    assert r.status_code == 200
    assert PESAN_QRIS_RUSAK in r.text and 'class="kotak waspada"' in r.text
    assert "Pastikan nama ini" not in r.text and "putusan-" not in r.text
    (qr,) = await _baris_qr(fabrik)
    assert (qr.jenis_isi, qr.qris_merchant, qr.qris_kota, qr.qris_crc_valid) == (
        "qris",
        None,
        None,
        None,
    )


async def test_qris_nama_di_escape(klien):
    r = await _kirim(klien, qris_dummy(merchant="<script>alert(1)</script>"), headers=HTMX)
    assert "<script>alert" not in r.text and "&lt;script&gt;" in r.text


async def test_qris_tidak_dikirim_ke_analisis_tautan_atau_model(aplikasi, klien, monkeypatch):
    from app.services import pemeriksaan as modul

    async def terlarang(*a, **k):
        raise AssertionError("QRIS tidak boleh masuk analisis tautan")

    monkeypatch.setattr(modul, "analisis_pesan_tautan", terlarang)
    aplikasi.state.model = None
    r = await _kirim(klien, qris_dummy(), headers=HTMX)
    assert r.status_code == 200 and "Warung Fiktif Sejahtera" in r.text


# ------------------------------------------------------------------ galat unggahan


async def test_gambar_tanpa_qr(klien, fabrik):
    putih = ke_bytes(Image.new("L", (300, 300), 255), "PNG")
    r = await klien.post("/cek-qr", **unggah(putih), headers=HTMX)
    assert r.status_code == 422 and "<html" not in r.text
    assert PESAN_TIDAK_TERBACA in r.text and "tangkapan layar" in r.text
    assert await _semua_pemeriksaan(fabrik) == []


async def test_bukan_gambar_ditolak_dengan_pesan_awam(klien, fabrik):
    r = await klien.post(
        "/cek-qr", **unggah(b"%PDF-1.4 bukan gambar", "x.png", "image/png"), headers=HTMX
    )
    assert r.status_code == 400
    assert "Berkas ini bukan gambar" in r.text and "Traceback" not in r.text
    assert await _semua_pemeriksaan(fabrik) == []


async def test_bukan_gambar_tanpa_htmx_halaman_penuh_dengan_tab_qr(klien):
    r = await klien.post("/cek-qr", **unggah(b"teks biasa saja", "x.png", "image/png"))
    assert r.status_code == 400 and "<html" in r.text
    assert "Berkas ini bukan gambar" in r.text
    assert re.search(r'id="tab-qr"[^>]*aria-selected="true"', r.text)
    assert "data-tidak-aktif" not in re.search(r'<section id="panel-qr"[^>]*>', r.text).group(0)


async def test_gambar_lebih_dari_2mb_413(klien, fabrik):
    besar = b"\x89PNG\r\n\x1a\n" + b"\x00" * (2 * 1024 * 1024 + 64 * 1024)
    r = await klien.post("/cek-qr", **unggah(besar), headers=HTMX)
    assert r.status_code == 413
    assert "Gambar terlalu besar, maksimal 2 MB" in r.text and "<html" not in r.text
    assert await _semua_pemeriksaan(fabrik) == []


async def test_tanpa_berkas_dan_bukan_multipart_400(klien):
    r = await klien.post("/cek-qr", data={"gambar": "bukan berkas"}, headers=HTMX)
    assert r.status_code == 400 and "Pilih foto atau tangkapan layar QR dulu." in r.text
    r = await klien.post("/cek-qr", **unggah(b"", "kosong.png"), headers=HTMX)
    assert r.status_code == 400 and "Pilih foto" in r.text
    r = await klien.post(
        "/cek-qr",
        content=b"bukan multipart",
        headers={**HTMX, "Content-Type": "multipart/form-data; boundary=xyz"},
    )
    assert r.status_code == 400 and "<html" not in r.text


async def test_galat_htmx_ditukar_ke_hasil_untuk_semua_status(klien):
    """HTMX 2 tidak menukar 4xx secara bawaan; `responseHandling` di base.html mengubahnya."""
    beranda = (await klien.get("/")).text
    assert '"responseHandling": [{"code": ".*", "swap": true}]' in beranda
    assert 'hx-target="#hasil"' in beranda


async def test_gambar_tipis_ditolak_400_bukan_500(klien, fabrik):
    tipis = ke_bytes(Image.new("L", (25, 400_000), 255), "PNG")
    r = await klien.post("/cek-qr", **unggah(tipis), headers=HTMX)
    assert r.status_code == 400 and "<html" not in r.text
    assert "terlalu panjang atau terlalu lebar" in r.text
    assert await _semua_pemeriksaan(fabrik) == []


async def test_antrean_pembaca_penuh_503_dengan_pesan_ramah(klien, fabrik, monkeypatch):
    async def penuh(data):
        raise PemeriksaanGambarPenuh

    monkeypatch.setattr(modul_pemeriksaan_qr, "periksa_gambar", penuh)
    r = await klien.post("/cek-qr", **unggah(png_qr("halo")), headers=HTMX)
    assert r.status_code == 503 and "<html" not in r.text
    assert "Sedang banyak pemeriksaan gambar, coba lagi sebentar." in r.text
    assert r.headers["Retry-After"] == "3"
    assert "Traceback" not in r.text
    assert await _semua_pemeriksaan(fabrik) == []
    # Tanpa HTMX: halaman penuh dengan tab QR aktif.
    r = await klien.post("/cek-qr", **unggah(png_qr("halo")))
    assert r.status_code == 503 and "<html" in r.text
    assert "Sedang banyak pemeriksaan gambar" in r.text
    assert re.search(r'id="tab-qr"[^>]*aria-selected="true"', r.text)


# ------------------------------------------------------------------ rate limit


async def test_rate_limit_cek_qr_kuota_terpisah_dari_cek(aplikasi, klien):
    aplikasi.state.pembatas = PembatasLaju()
    putih = ke_bytes(Image.new("L", (100, 100), 255), "PNG")
    for _ in range(10):
        r = await klien.post("/cek-qr", **unggah(putih), headers=HTMX)
        assert r.status_code == 422
    r = await klien.post("/cek-qr", **unggah(putih), headers=HTMX)
    assert r.status_code == 429 and "Terlalu banyak permintaan" in r.text
    assert "Retry-After" in r.headers and "<html" not in r.text
    # Kuota /cek tidak ikut habis.
    assert (await klien.post("/cek", data={"teks": "halo"}, headers=HTMX)).status_code == 200


async def test_rate_limit_cek_tidak_menghabiskan_kuota_cek_qr(aplikasi, klien):
    aplikasi.state.pembatas = PembatasLaju()
    for _ in range(10):
        assert (await klien.post("/cek", data={"teks": "halo"})).status_code == 200
    assert (await klien.post("/cek", data={"teks": "halo"})).status_code == 429
    r = await _kirim(klien, "Besok rapat jam 9", headers=HTMX)
    assert r.status_code == 200


# ------------------------------------------------------------------ sesi dan DB


async def test_cookie_sesi_dipasang_dan_dipakai_ulang(klien, fabrik):
    r = await _kirim(klien, "Besok rapat jam 9", headers=HTMX)
    assert "cekdulu_sesi=" in r.headers["set-cookie"] and "HttpOnly" in r.headers["set-cookie"]
    r = await _kirim(klien, "Besok rapat jam 10", headers=HTMX)
    assert "set-cookie" not in r.headers
    assert len({p.sesi_hash for p in await _semua_pemeriksaan(fabrik)}) == 1


async def test_hapus_pemeriksaan_menghapus_hasil_qr_lewat_cascade(klien, fabrik):
    await _kirim(klien, qris_dummy(), headers=HTMX)
    assert len(await _baris_qr(fabrik)) == 1
    async with fabrik() as s:
        await s.execute(text("delete from pemeriksaan"))
        await s.commit()
    assert await _baris_qr(fabrik) == []


async def test_model_tidak_ada_isi_teks_tetap_diperiksa(aplikasi, klien, fabrik):
    aplikasi.state.model = None
    r = await _kirim(klien, "Besok rapat jam 9", headers=HTMX)
    assert r.status_code == 200 and "Model teks belum aktif" in r.text
    (p,) = await _semua_pemeriksaan(fabrik)
    assert isinstance(p, Pemeriksaan) and p.label is None


@pytest.mark.parametrize("isi", [" \t\n", "​​"])
async def test_isi_qr_kosong_setelah_dirapikan_tidak_error(klien, isi):
    r = await _kirim(klien, isi, headers=HTMX)
    assert r.status_code in (200, 422) and "Traceback" not in r.text


# ------------------------------------------------------------------ isi hanya tautan: tanpa model


async def test_cek_url_telanjang_tanpa_model_dan_putusan_dari_tautan(klien, fabrik, hasil_analisis):
    hasil_analisis.append(hasil_url("https://contoh.co.id/a"))
    r = await klien.post("/cek", data={"teks": "https://contoh.co.id/a"}, headers=HTMX)
    assert r.status_code == 200
    assert "Belum terlihat tanda penipuan" in r.text
    assert "Model menilai" not in r.text and "Kata yang memicu" not in r.text
    assert "Isinya hanya tautan, jadi dinilai dari pemeriksaan tautan." in r.text
    assert "Model teks belum aktif" not in r.text
    (baris,) = await _semua_pemeriksaan(fabrik)
    assert baris.jenis == "tautan" and baris.label is None


async def test_cek_url_apk_telanjang_tetap_bahaya(klien, hasil_analisis):
    hasil_analisis.append(hasil_url(URL_BERBAHAYA, apk=True))
    r = await klien.post("/cek", data={"teks": URL_BERBAHAYA}, headers=HTMX)
    assert "Bahaya: kemungkinan besar penipuan" in r.text
    assert "Model menilai" not in r.text and "Tautan ini mengunduh aplikasi Android" in r.text


async def test_cek_url_dan_nomor_hp_saja_tidak_dinilai_model(klien, fabrik, hasil_analisis):
    hasil_analisis.append(hasil_url("https://contoh.co.id/a"))
    teks = "https://contoh.co.id/a 081234567890"
    r = await klien.post("/cek", data={"teks": teks}, headers=HTMX)
    assert "Model menilai" not in r.text
    assert "Isinya hanya tautan" in r.text
    (baris,) = await _semua_pemeriksaan(fabrik)
    assert baris.label is None


async def test_pesan_berisi_kata_dan_url_tetap_dinilai_model(klien, fabrik, hasil_analisis):
    hasil_analisis.append(hasil_url("https://contoh.co.id/a"))
    r = await klien.post(
        "/cek", data={"teks": "Selamat menang hadiah https://contoh.co.id/a"}, headers=HTMX
    )
    assert "Model menilai pesan ini: mirip penipuan (90%)" in r.text
    assert "Isinya hanya tautan" not in r.text
    (baris,) = await _semua_pemeriksaan(fabrik)
    assert baris.label == "penipuan"


async def test_pesan_teks_apk_tanpa_tautan_tetap_bahaya_dan_dinilai_model(klien, hasil_analisis):
    r = await klien.post("/cek", data={"teks": "Pasang file foto.apk sekarang"}, headers=HTMX)
    assert "Bahaya: kemungkinan besar penipuan" in r.text
    assert "Model menilai" in r.text


async def test_bagikan_dari_url_telanjang_tetap_berfungsi(klien, hasil_analisis):
    hasil_analisis.append(hasil_url(URL_BERBAHAYA, apk=True))
    r = await klien.post("/cek", data={"teks": URL_BERBAHAYA}, headers=HTMX)
    r = await klien.post("/bagikan", data={"pemeriksaan_id": _id_pemeriksaan(r.text)}, headers=HTMX)
    assert r.status_code == 200 and "Kirim lewat WA" in r.text


# ------------------------------------------------------------------ payload QRIS yang memuat tautan

CATATAN_QRIS_TAUTAN = "Kode ini berformat QRIS tetapi memuat tautan."


async def test_payload_berawalan_qris_rusak_dengan_url_apk_bahaya(klien, fabrik, hasil_analisis):
    hasil_analisis.append(hasil_url(URL_BERBAHAYA, apk=True))
    r = await _kirim(klien, "000201" + URL_BERBAHAYA, headers=HTMX)
    assert r.status_code == 200
    assert "Bahaya: kemungkinan besar penipuan" in r.text
    assert "Tautan ini mengunduh aplikasi Android" in r.text
    assert CATATAN_QRIS_TAUTAN in r.text and "Pastikan nama ini" not in r.text
    assert "Bagikan ke keluarga" in r.text
    (baris,) = await _semua_pemeriksaan(fabrik)
    assert baris.ada_apk is True and baris.jenis == "gambar_qr"
    (qr,) = await _baris_qr(fabrik)
    assert qr.jenis_isi == "url" and qr.qris_merchant is None


async def test_payload_qris_rusak_dengan_url_dianalisis_dengan_fungsi_asli(
    aplikasi, klien, monkeypatch
):
    """Tanpa palsu `hasil_analisis`: URL harus sampai ke `analisis_pesan_tautan`."""
    from app.services import pemeriksaan as modul

    diterima: list[str] = []

    async def rekam(teks: str, *a, **k):
        diterima.append(teks)
        return [hasil_url("https://evil.example/app.apk", apk=True)]

    monkeypatch.setattr(modul, "analisis_pesan_tautan", rekam)
    r = await _kirim(klien, "000201https://evil.example/app.apk", headers=HTMX)
    assert "Bahaya: kemungkinan besar penipuan" in r.text
    assert diterima and "https://evil.example/app.apk" in diterima[0].split()


async def test_qris_sah_dengan_url_apk_di_tag_62_bahaya_dan_merchant_jadi_keterangan(
    klien, fabrik, hasil_analisis
):
    from tests.unit.test_qris import tlv

    hasil_analisis.append(hasil_url("https://evil.example/app.apk", apk=True))
    isi = qris_dummy(extra=[("62", tlv("08", "https://evil.example/app.apk"))])
    r = await _kirim(klien, isi, headers=HTMX)
    assert "Bahaya: kemungkinan besar penipuan" in r.text
    assert CATATAN_QRIS_TAUTAN in r.text
    assert "<strong>Warung Fiktif Sejahtera</strong>" in r.text
    assert "Pastikan nama ini" not in r.text
    (qr,) = await _baris_qr(fabrik)
    assert qr.jenis_isi == "url" and qr.qris_merchant is None


async def test_qris_sah_dengan_url_apk_di_nama_bahaya(klien, hasil_analisis, monkeypatch):
    from app.services import pemeriksaan as modul

    async def asli_dengan_apk(teks: str, *a, **k):
        from app.services.fitur_url import ekstrak_url

        assert ekstrak_url(teks)  # URL terlihat oleh alur pesan
        return [hasil_url("http://toko-hadiah.xyz/app.apk", apk=True)]

    monkeypatch.setattr(modul, "analisis_pesan_tautan", asli_dengan_apk)
    r = await _kirim(klien, qris_dummy(merchant="toko-hadiah.xyz/app.apk"), headers=HTMX)
    assert "Bahaya: kemungkinan besar penipuan" in r.text and CATATAN_QRIS_TAUTAN in r.text


async def test_qris_sah_tanpa_url_tetap_kartu_qris(klien):
    r = await _kirim(klien, qris_dummy(), headers=HTMX)
    assert 'class="qris-nama"' in r.text and CATATAN_QRIS_TAUTAN not in r.text


async def test_url_lebar_penuh_tidak_melewati_model(klien, fabrik):
    r = await klien.post(
        "/cek", data={"teks": "\uff48\uff54\uff54\uff50://evil.example/login"}, headers=HTMX
    )
    assert "Model menilai pesan ini" in r.text
    assert "Isinya hanya tautan" not in r.text
    (baris,) = await _semua_pemeriksaan(fabrik)
    assert baris.label == "penipuan"
