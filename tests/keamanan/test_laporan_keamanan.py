"""Laporan pengguna: pertahanan di tepi (tanpa DB: semua yang diuji ditolak sebelum menyentuh DB).

Yang diuji: persetujuan wajib, Origin/Referer asing, batas panjang dan ukuran body, label di luar
daftar, batas laju 5 per jam per IP, dan halaman moderasi yang tertutup tanpa sesi Admin.
Penyimpanan, penyamaran di DB, duplikat, dan log ada di tests/integrasi/test_laporan.py.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator

import httpx
import pytest

from app.db import ambil_sesi
from app.keamanan_http import PembatasLaju
from app.main import app
from app.routes import laporan as rute_laporan
from app.services import admin as layanan_admin
from app.services import laporan as layanan
from app.services.pemeriksaan import PANJANG_TEKS_MAKS

RAHASIA = "RAHASIA-0812-3456-7890-budi@contoh.co.id"
SETUJU = {"persetujuan": "ya", "label_usulan": "penipuan"}


class SesiTerlarang:
    """Sesi DB yang meledak jika disentuh: membuktikan penolakan terjadi sebelum DB."""

    def __getattr__(self, nama: str):
        raise AssertionError(f"DB tersentuh: {nama}")


@pytest.fixture
async def klien(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[httpx.AsyncClient]:
    monkeypatch.delenv("BASE_URL_PUBLIK", raising=False)
    monkeypatch.setenv(layanan_admin.NAMA_ENV_KUNCI, "k" * 40)

    async def sesi_uji():
        yield SesiTerlarang()

    app.dependency_overrides[ambil_sesi] = sesi_uji
    lama = getattr(app.state, "pembatas", None)
    app.state.pembatas = None
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://uji"
    ) as c:
        yield c
    app.dependency_overrides.pop(ambil_sesi, None)
    app.state.pembatas = lama


HTMX = {"HX-Request": "true"}


# ------------------------------------------------------------------ persetujuan dan masukan


async def test_tanpa_persetujuan_ditolak_dengan_pesan_ramah_dan_teks_tidak_disimpan(klien):
    r = await klien.post("/laporan", data={"teks": RAHASIA, "label_usulan": "penipuan"})
    assert r.status_code == 422
    assert layanan.PESAN_BELUM_SETUJU in r.text
    assert 'role="alert"' in r.text
    assert "checked" not in r.text.split('name="persetujuan"')[1].split(">")[0]


@pytest.mark.parametrize("nilai", ["", "on", "true", "1", "YA", "ya "])
async def test_hanya_nilai_ya_dianggap_persetujuan(klien, nilai):
    r = await klien.post(
        "/laporan", data={"teks": "pesan", "label_usulan": "penipuan", "persetujuan": nilai}
    )
    assert r.status_code == 422 and layanan.PESAN_BELUM_SETUJU in r.text


async def test_htmx_galat_berupa_potongan_form_untuk_wadah(klien):
    r = await klien.post("/laporan", data={"teks": "pesan"}, headers=HTMX)
    assert r.status_code == 422
    assert "<html" not in r.text and 'id="judul-laporan"' in r.text
    assert layanan.PESAN_BELUM_SETUJU in r.text


async def test_form_diisi_ulang_tanpa_mencentang_persetujuan(klien):
    r = await klien.post("/laporan", data={"teks": "pesan saya", "label_usulan": "promo"})
    assert ">pesan saya</textarea>" in r.text
    assert 'value="promo" checked' in r.text


@pytest.mark.parametrize("label", ["", "spam", "Penipuan", "penipuan;--", "x" * 500])
async def test_label_di_luar_daftar_ditolak(klien, label):
    data = {"teks": "pesan", "persetujuan": "ya", "label_usulan": label}
    r = await klien.post("/laporan", data=data)
    assert r.status_code == 422 and layanan.PESAN_LABEL in r.text
    assert 'value="penipuan" checked' in r.text  # label asing tidak dipantulkan


async def test_teks_kosong_dan_spasi_saja_ditolak(klien):
    for teks in ("", "   \n  ", "​​"):
        r = await klien.post("/laporan", data={**SETUJU, "teks": teks})
        assert r.status_code == 422 and layanan.PESAN_TEKS_KOSONG in r.text


async def test_teks_lebih_dari_5000_karakter_ditolak_tepat_di_batas(klien):
    r = await klien.post("/laporan", data={**SETUJU, "teks": "a" * (PANJANG_TEKS_MAKS + 1)})
    assert r.status_code == 422 and layanan.PESAN_TEKS_PANJANG in r.text
    # 5000 karakter lolos validasi: gagal di sini hanya karena DB sengaja diledakkan.
    with pytest.raises(AssertionError, match="DB tersentuh"):
        await klien.post("/laporan", data={**SETUJU, "teks": "a" * PANJANG_TEKS_MAKS})


async def test_body_lebih_dari_64kib_dijawab_413_tanpa_memantulkan_teks(klien):
    r = await klien.post("/laporan", data={**SETUJU, "teks": "RAHASIA" + "a" * 70_000})
    assert r.status_code == 413
    assert "RAHASIA" not in r.text


async def test_tipe_isi_bukan_form_dianggap_kosong(klien):
    r = await klien.post("/laporan", json={"teks": "pesan", "persetujuan": "ya"})
    assert r.status_code == 422 and layanan.PESAN_BELUM_SETUJU in r.text


# ------------------------------------------------------------------ Origin dan Referer


@pytest.mark.parametrize(
    "header",
    [
        {"Origin": "http://jahat.example"},
        {"Origin": "null"},
        {"Origin": "http://uji.jahat.example"},
        {"Origin": "http://uji@jahat.example"},
        {"Referer": "https://jahat.example/halaman"},
        {"Origin": "http://uji", "Referer": "https://jahat.example/x"},
    ],
)
async def test_asal_asing_ditolak_403_sebelum_menyentuh_db(klien, header):
    r = await klien.post("/laporan", data={**SETUJU, "teks": RAHASIA}, headers=header)
    assert r.status_code == 403
    assert "RAHASIA" not in r.text


@pytest.mark.parametrize("teks", ["https://hadiah-bri.xyz/klaim", "0812-3456-7890", "[angka] !!"])
@pytest.mark.parametrize("header", [{}, HTMX])
async def test_laporan_yang_hanya_penanda_ditolak_422_dengan_pesan_ramah(klien, teks, header):
    r = await klien.post("/laporan", data={**SETUJU, "teks": teks}, headers=header)
    assert r.status_code == 422
    assert layanan.PESAN_TANPA_ISI in r.text and 'role="alert"' in r.text
    assert "Traceback" not in r.text


CACAT = [
    {"Origin": "http://["},
    {"Origin": "http://[::1"},
    {"Origin": "//["},
    {"Referer": "http://["},
    {"Referer": "https://[x/halaman"},
    {"Origin": "http://uji", "Referer": "http://["},
]


@pytest.mark.parametrize("header", CACAT)
async def test_origin_atau_referer_cacat_ditolak_403_bukan_500(klien, header):
    # Sebelum perbaikan: urlsplit melempar ValueError dan hasilnya 500.
    for jalur, data in (("/laporan", {**SETUJU, "teks": RAHASIA}), ("/riwayat/hapus", {})):
        r = await klien.post(jalur, data=data, headers=header)
        assert r.status_code == 403, (jalur, header)
        assert "RAHASIA" not in r.text and "Traceback" not in r.text


async def test_base_url_publik_cacat_dianggap_tidak_ada(klien, monkeypatch):
    monkeypatch.setenv("BASE_URL_PUBLIK", "http://[")
    ok = await klien.post("/laporan", data={"teks": "pesan"}, headers={"Origin": "http://uji"})
    assert ok.status_code == 422  # lolos cek asal; ditolak karena belum setuju
    asing = await klien.post(
        "/laporan", data={"teks": "pesan"}, headers={"Origin": "https://jahat.example"}
    )
    assert asing.status_code == 403


async def test_asal_asing_ditolak_juga_untuk_htmx(klien):
    r = await klien.post(
        "/laporan",
        data={**SETUJU, "teks": "pesan"},
        headers={**HTMX, "Origin": "http://jahat.example"},
    )
    assert r.status_code == 403 and "<html" not in r.text


async def test_asal_sama_diterima(klien):
    r = await klien.post(
        "/laporan",
        data={"teks": "pesan"},
        headers={"Origin": "http://uji", "Referer": "http://uji/"},
    )
    assert r.status_code == 422  # lolos cek asal, ditolak karena belum setuju


async def test_host_publik_dari_env_diterima(klien, monkeypatch):
    monkeypatch.setenv("BASE_URL_PUBLIK", "https://cekdulu.example")
    r = await klien.post(
        "/laporan", data={"teks": "pesan"}, headers={"Origin": "https://cekdulu.example"}
    )
    assert r.status_code == 422


# ------------------------------------------------------------------ batas laju


async def test_batas_laju_5_per_jam_lalu_429_dengan_retry_after(klien):
    app.state.pembatas = PembatasLaju()
    kode = [(await klien.post("/laporan", data={"teks": "p"})).status_code for _ in range(5)]
    assert kode == [422] * 5
    r = await klien.post("/laporan", data={"teks": "p"})
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0
    # GET formulir tidak ikut dibatasi
    assert (await klien.get("/laporan/form")).status_code == 200


async def test_batas_laju_berlaku_juga_untuk_htmx_dan_asal_asing(klien):
    app.state.pembatas = PembatasLaju()
    for _ in range(5):
        await klien.post("/laporan", data={}, headers={"Origin": "http://jahat.example"})
    r = await klien.post("/laporan", data={}, headers=HTMX)
    assert r.status_code == 429 and "<html" not in r.text


# ------------------------------------------------------------------ GET formulir


async def test_get_formulir_htmx_potongan_dan_tanpa_htmx_halaman_penuh(klien):
    potongan = await klien.get("/laporan/form", headers=HTMX)
    assert potongan.status_code == 200 and "<html" not in potongan.text
    assert 'name="persetujuan"' in potongan.text
    assert potongan.headers["Cache-Control"] == "no-store"
    penuh = await klien.get("/laporan/form")
    assert penuh.status_code == 200 and "<html" in penuh.text and 'id="laporan"' in penuh.text
    assert 'name="persetujuan"' in penuh.text
    assert "script-src 'self'" in penuh.headers["Content-Security-Policy"]


async def test_get_formulir_tidak_memantulkan_query(klien):
    r = await klien.get("/laporan/form", params={"teks": "<script>alert(1)</script>XSS-QUERY"})
    assert "XSS-QUERY" not in r.text


# ------------------------------------------------------------------ log


async def test_penolakan_tidak_mencatat_teks_ke_log(klien, caplog):
    caplog.set_level(logging.DEBUG)
    await klien.post("/laporan", data={"teks": RAHASIA})  # belum setuju
    await klien.post("/laporan", data={**SETUJU, "teks": RAHASIA}, headers={"Origin": "http://x.y"})
    await klien.post("/laporan", data={**SETUJU, "teks": RAHASIA + "a" * PANJANG_TEKS_MAKS})
    assert "RAHASIA" not in caplog.text and "0812" not in caplog.text


async def test_kegagalan_db_dijawab_503_dan_log_tanpa_teks(klien, caplog, monkeypatch):
    from sqlalchemy.exc import OperationalError

    async def gagal(*a, **k):
        raise OperationalError("INSERT ... [parameters: ('RAHASIA',)]", {}, Exception("x"))

    monkeypatch.setattr(rute_laporan.layanan, "simpan_laporan", gagal)
    caplog.set_level(logging.DEBUG)
    r = await klien.post("/laporan", data={**SETUJU, "teks": RAHASIA})
    assert r.status_code == 503
    assert "RAHASIA" not in r.text and "RAHASIA" not in caplog.text
    assert "OperationalError" in caplog.text


# ------------------------------------------------------------------ halaman moderasi tertutup


@pytest.mark.parametrize(
    ("metode", "path"),
    [
        ("GET", "/admin/moderasi"),
        ("GET", "/admin/moderasi?hal=2"),
        ("POST", "/admin/moderasi/1/setujui"),
        ("POST", "/admin/moderasi/1/tolak"),
        ("POST", "/admin/moderasi/99999999999/tolak"),
        ("POST", "/admin/moderasi/abc/setujui"),
    ],
)
async def test_moderasi_tanpa_sesi_dialihkan_ke_login_dan_htmx_dapat_401(klien, metode, path):
    r = await klien.request(metode, path, data={"label": "penipuan", "teks": "x"})
    assert r.status_code == 303 and r.headers["location"] == "/admin/masuk"
    h = await klien.request(metode, path, data={"label": "penipuan", "teks": "x"}, headers=HTMX)
    assert h.status_code == 401


async def test_moderasi_dengan_cookie_palsu_tetap_ditolak(klien):
    r = await klien.get("/admin/moderasi", cookies={"cekdulu_admin": "palsu.palsu"})
    assert r.status_code == 303
    r = await klien.post(
        "/admin/moderasi/1/setujui",
        data={"label": "penipuan", "teks": "x"},
        cookies={"cekdulu_admin": "1.9999999999.abc"},
    )
    assert r.status_code == 303
