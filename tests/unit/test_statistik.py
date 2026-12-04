"""Statistik (Fase 7): event keluar, halaman /statistik, dan konfigurasi env.

Tanpa jaringan dan tanpa DB: klien HTTP diganti `httpx.MockTransport`, `periksa_teks` dan
`periksa_gambar_qr` diganti hasil buatan.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from datetime import date
from pathlib import Path

import httpx
import pytest
import yaml
from fastapi.testclient import TestClient

from app.db import ambil_sesi
from app.main import app
from app.routes import halaman
from app.services import statistik as modul
from app.services.pemeriksaan import HasilPemeriksaan
from app.services.pemeriksaan_qr import HasilGambarQr
from app.services.putusan import JUDUL, SARAN, Putusan
from app.services.statistik import (
    bangun_event,
    kirim_event,
    kirim_event_aman,
    lebar_batang,
    ringkas_statistik,
    tugas_event,
)
from tests.unit.test_pemeriksaan import hasil_url

ROOT = Path(__file__).resolve().parents[2]
URL_EVENT = "https://fn-cekdulu.azurewebsites.net/api/event"
URL_BACA = "https://fn-cekdulu.azurewebsites.net/api/statistik"
KUNCI = "kunci-fungsi-uji-123"
HARI_INI = date(2026, 12, 4)
RAHASIA_PESAN = "RAHASIA-PESAN-PENGGUNA-4471"


# ------------------------------------------------------------------ alat bantu


def putusan(tingkat: str = "bahaya", label: str | None = "penipuan", apk: bool = False) -> Putusan:
    return Putusan(
        tingkat=tingkat,  # type: ignore[arg-type]
        judul=JUDUL[tingkat],  # type: ignore[index]
        skor=0.9,
        label_teks=label,
        keyakinan_teks=0.9,
        alasan=["Alasan uji"],
        alasan_utama="Alasan uji",
        saran=SARAN[tingkat],  # type: ignore[index]
        ada_apk=apk,
        domain=["ha********.xyz"],
        disclaimer="Hasil ini bantuan.",
        catatan=[],
    )


def hasil(tingkat="bahaya", label="penipuan", apk=False, urls=None) -> HasilPemeriksaan:
    return HasilPemeriksaan(
        pemeriksaan_id=uuid.uuid4(),
        jenis="pesan",
        putusan=putusan(tingkat, label, apk),
        hasil_url=urls if urls is not None else [hasil_url("https://promo.hadiah-xyz.top/a?t=1")],
    )


class Rekam:
    """Klien httpx palsu yang mencatat request dan menjawab sesuai `handler`."""

    def __init__(self, handler=None) -> None:
        self.request: list[httpx.Request] = []
        self._handler = handler or (lambda r: httpx.Response(201, json={"status": "ok"}))
        self.klien = httpx.AsyncClient(transport=httpx.MockTransport(self._tangani))

    def _tangani(self, request: httpx.Request) -> httpx.Response:
        self.request.append(request)
        return self._handler(request)


@pytest.fixture(autouse=True)
def bersih(monkeypatch):
    for nama in (modul.ENV_URL_EVENT, modul.ENV_URL_BACA, modul.ENV_KUNCI):
        monkeypatch.delenv(nama, raising=False)
    modul.kosongkan_cache()
    app.dependency_overrides[ambil_sesi] = _sesi_kosong
    lama = getattr(app.state, "pembatas", None)
    app.state.pembatas = None
    yield
    app.state.pembatas = lama
    app.dependency_overrides.pop(ambil_sesi, None)
    modul.kosongkan_cache()


async def _sesi_kosong():
    yield None


def aktifkan(monkeypatch, event=True, baca=True) -> None:
    if event:
        monkeypatch.setenv(modul.ENV_URL_EVENT, URL_EVENT)
    if baca:
        monkeypatch.setenv(modul.ENV_URL_BACA, URL_BACA)
    monkeypatch.setenv(modul.ENV_KUNCI, KUNCI)


def pasang_klien(monkeypatch, rekam: Rekam) -> None:
    """Ganti klien aman dengan klien palsu (menguji isi event, bukan pelindung SSRF)."""
    monkeypatch.setattr(modul, "buat_klien", lambda *a, **k: rekam.klien)
    # Klien milik pemanggil tidak boleh ditutup lewat aclose di tengah test.
    monkeypatch.setattr(rekam.klien, "aclose", _tak_menutup)


async def _tak_menutup() -> None:
    return None


# ------------------------------------------------------------------ bangun_event


def test_event_bahaya_memuat_domain_label_dan_apk():
    e = bangun_event("pesan", hasil(apk=True), 842)
    assert e == {
        "jenis": "pesan",
        "tingkat": "bahaya",
        "label": "penipuan",
        "domain": "hadiah-xyz.top",
        "ada_apk": True,
        "latensi_ms": 842,
    }


def test_event_tingkat_aman_tidak_membawa_domain():
    e = bangun_event("pesan", hasil(tingkat="aman", label="normal"), 10)
    assert e["domain"] is None and e["tingkat"] == "aman"


def test_event_waspada_membawa_domain():
    assert bangun_event("qr", hasil(tingkat="waspada", label=None), 5)["domain"] == "hadiah-xyz.top"


def test_event_tanpa_tautan_atau_tanpa_label():
    e = bangun_event("pesan", hasil(label=None, urls=[]), 1)
    assert e["domain"] is None and e["label"] is None


def test_event_label_tak_dikenal_menjadi_null():
    assert bangun_event("pesan", hasil(label="aneh"), 1)["label"] is None


def test_event_memilih_domain_dari_tautan_paling_berisiko():
    rendah = hasil_url("https://sah.co.id/a")
    tinggi = hasil_url("https://x.y.z.promo-kilat.xyz/sesuatu?akun=1", apk=True)  # skor 1.0
    assert bangun_event("pesan", hasil(urls=[rendah, tinggi]), 1)["domain"] == "promo-kilat.xyz"
    assert bangun_event("pesan", hasil(urls=[tinggi, rendah]), 1)["domain"] == "promo-kilat.xyz"


def test_event_alamat_ip_mentah_tidak_dikirim_sebagai_domain():
    assert (
        bangun_event("pesan", hasil(urls=[hasil_url("http://203.0.113.9/login")]), 1)["domain"]
        is None
    )


def test_event_tidak_memuat_url_path_query_atau_teks_pesan():
    urls = [hasil_url("https://promo.hadiah-xyz.top/rahasia/path?token=RAHASIA-QUERY#frag")]
    teks = json.dumps(bangun_event("pesan", hasil(urls=urls), 5))
    for terlarang in ("rahasia", "RAHASIA", "path", "token", "frag", "http", "/", "promo."):
        assert terlarang not in teks, terlarang
    assert set(json.loads(teks)) == {"jenis", "tingkat", "label", "domain", "ada_apk", "latensi_ms"}


def test_latensi_dijepit_ke_rentang_function():
    assert bangun_event("pesan", hasil(), -5)["latensi_ms"] == 0
    assert bangun_event("pesan", hasil(), 10**9)["latensi_ms"] == modul.LATENSI_MAKS_MS


# ------------------------------------------------------------------ kirim_event


async def test_env_kosong_tidak_mengirim_apa_pun(monkeypatch):
    rekam = Rekam()
    pasang_klien(monkeypatch, rekam)
    assert modul.konfigurasi().url_event == ""
    assert tugas_event("pesan", hasil(), 5) is None
    assert await kirim_event({"jenis": "pesan"}) is False
    assert rekam.request == []


async def test_event_dikirim_ke_url_dengan_kunci_di_header(monkeypatch):
    aktifkan(monkeypatch)
    rekam = Rekam()
    event = bangun_event("pesan", hasil(), 12)
    assert await kirim_event(event, rekam.klien) is True
    (r,) = rekam.request
    assert r.method == "POST" and str(r.url) == URL_EVENT
    assert r.headers[modul.HEADER_KUNCI] == KUNCI
    assert KUNCI not in str(r.url)  # kunci tidak di query string
    assert json.loads(r.content) == event


async def test_tanpa_kunci_tidak_ada_header(monkeypatch):
    monkeypatch.setenv(modul.ENV_URL_EVENT, URL_EVENT)
    rekam = Rekam()
    await kirim_event({"jenis": "pesan"}, rekam.klien)
    assert modul.HEADER_KUNCI not in rekam.request[0].headers


@pytest.mark.parametrize("status", [400, 401, 403, 404, 500, 503])
async def test_penolakan_function_tidak_melempar(monkeypatch, status, caplog):
    aktifkan(monkeypatch)
    rekam = Rekam(lambda r: httpx.Response(status))
    with caplog.at_level(logging.WARNING, logger=modul.logger.name):
        assert await kirim_event_aman({"jenis": "pesan"}, rekam.klien) is False
    assert str(status) in caplog.text


async def test_galat_jaringan_dicatat_ringkas_tanpa_url_atau_kunci(monkeypatch, caplog):
    aktifkan(monkeypatch)

    def putus(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"gagal ke {request.url} dengan {KUNCI}")

    rekam = Rekam(putus)
    with caplog.at_level(logging.WARNING, logger=modul.logger.name):
        assert await kirim_event_aman({"jenis": "pesan"}, rekam.klien) is False
    assert "ConnectError" in caplog.text
    for rahasia in (KUNCI, "azurewebsites", "api/event"):
        assert rahasia not in caplog.text


async def test_event_lambat_dihentikan_oleh_batas_waktu_total(monkeypatch):
    aktifkan(monkeypatch)
    monkeypatch.setattr(modul, "BATAS_WAKTU_DETIK", 0.05)
    tangan = httpx.AsyncClient(transport=_TransportLambat())
    mulai = asyncio.get_running_loop().time()
    assert await kirim_event_aman({"jenis": "pesan"}, tangan) is False
    assert asyncio.get_running_loop().time() - mulai < 1.0


class _TransportLambat(httpx.AsyncBaseTransport):
    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(201)  # pragma: no cover


def test_batas_waktu_default_3_detik_dan_cache_60_detik():
    assert modul.BATAS_WAKTU_DETIK == 3.0
    assert modul.TTL_CACHE_DETIK == 60.0


# ------------------------------------------------------------------ route /cek dan /cek-qr


def _palsukan_periksa_teks(monkeypatch, hasil_: HasilPemeriksaan) -> None:
    async def palsu(sesi, teks, model, sesi_hash, **k):
        return hasil_

    monkeypatch.setattr(halaman, "periksa_teks", palsu)


def _pasang_perekam_event(monkeypatch) -> list[dict]:
    terkirim: list[dict] = []

    async def perekam(event, klien=None):
        terkirim.append(event)
        return True

    monkeypatch.setattr(modul, "kirim_event_aman", perekam)
    return terkirim


def test_cek_tanpa_env_tidak_mengirim_event(monkeypatch):
    _palsukan_periksa_teks(monkeypatch, hasil())
    terkirim = _pasang_perekam_event(monkeypatch)
    r = TestClient(app).post("/cek", data={"teks": RAHASIA_PESAN})
    assert r.status_code == 200
    assert terkirim == []


def test_cek_mengirim_event_tanpa_teks_pesan(monkeypatch):
    aktifkan(monkeypatch)
    _palsukan_periksa_teks(monkeypatch, hasil(apk=True))
    rekam = Rekam()
    pasang_klien(monkeypatch, rekam)
    r = TestClient(app).post("/cek", data={"teks": f"Klik {RAHASIA_PESAN}"})
    assert r.status_code == 200
    (req,) = rekam.request
    isi = json.loads(req.content)
    assert isi["jenis"] == "pesan" and isi["tingkat"] == "bahaya" and isi["ada_apk"] is True
    assert isi["domain"] == "hadiah-xyz.top" and isi["label"] == "penipuan"
    assert 0 <= isi["latensi_ms"] <= modul.LATENSI_MAKS_MS and isinstance(isi["latensi_ms"], int)
    mentah = req.content.decode() + str(req.url) + str(dict(req.headers))
    assert RAHASIA_PESAN not in mentah and "testclient" not in mentah.lower()


def test_cek_kegagalan_function_tidak_mengubah_respons(monkeypatch):
    _palsukan_periksa_teks(monkeypatch, hasil())
    normal = TestClient(app).post("/cek", data={"teks": "halo"})

    aktifkan(monkeypatch)

    def putus(request):
        raise httpx.ConnectError("Function mati")

    rekam = Rekam(putus)
    pasang_klien(monkeypatch, rekam)
    gagal = TestClient(app).post("/cek", data={"teks": "halo"})
    assert gagal.status_code == normal.status_code == 200
    assert len(rekam.request) == 1  # memang dicoba
    kuki = re.compile(r'name="csrf[^"]*"[^>]*>|value="[0-9a-f-]{36}"')
    assert kuki.sub("", gagal.text) == kuki.sub("", normal.text)


@pytest.mark.parametrize("status", [401, 500])
def test_cek_tetap_200_saat_function_menolak(monkeypatch, status):
    aktifkan(monkeypatch)
    _palsukan_periksa_teks(monkeypatch, hasil())
    pasang_klien(monkeypatch, Rekam(lambda r: httpx.Response(status)))
    assert TestClient(app).post("/cek", data={"teks": "halo"}).status_code == 200


def test_cek_gagal_validasi_tidak_mengirim_event(monkeypatch):
    aktifkan(monkeypatch)
    terkirim = _pasang_perekam_event(monkeypatch)
    r = TestClient(app).post("/cek", data={"teks": "   "})
    assert r.status_code == 422 and terkirim == []


def test_cek_menjadwalkan_event_sebagai_tugas_latar(monkeypatch):
    aktifkan(monkeypatch)
    tugas = tugas_event("pesan", hasil(), 3.6)
    assert tugas is not None and tugas.func is modul.kirim_event_aman
    assert tugas.args[0]["latensi_ms"] == 4


def _unggah(klien: TestClient):
    return klien.post("/cek-qr", files={"gambar": ("qr.png", b"x", "image/png")})


def test_cek_qr_mengirim_event_jenis_qr(monkeypatch):
    aktifkan(monkeypatch)

    async def palsu(sesi, data, model, sesi_hash):
        h = hasil(tingkat="waspada", label=None)
        return HasilGambarQr("isi", 1, "isi", None, h.pemeriksaan_id, h)

    monkeypatch.setattr(halaman, "periksa_gambar_qr", palsu)
    terkirim = _pasang_perekam_event(monkeypatch)
    r = _unggah(TestClient(app))
    assert r.status_code == 200
    (e,) = terkirim
    assert e["jenis"] == "qr" and e["tingkat"] == "waspada" and e["label"] is None
    assert e["domain"] == "hadiah-xyz.top"


def test_cek_qr_qris_tanpa_putusan_tidak_mengirim_event(monkeypatch):
    aktifkan(monkeypatch)

    async def palsu(sesi, data, model, sesi_hash):
        return HasilGambarQr("qris", 1, "000201", None, uuid.uuid4())

    monkeypatch.setattr(halaman, "periksa_gambar_qr", palsu)
    terkirim = _pasang_perekam_event(monkeypatch)
    assert _unggah(TestClient(app)).status_code == 200
    assert terkirim == []


def test_cek_qr_tidak_terbaca_tidak_mengirim_event(monkeypatch):
    aktifkan(monkeypatch)

    async def palsu(sesi, data, model, sesi_hash):
        return HasilGambarQr("tidak_terbaca")

    monkeypatch.setattr(halaman, "periksa_gambar_qr", palsu)
    terkirim = _pasang_perekam_event(monkeypatch)
    assert _unggah(TestClient(app)).status_code == 422 and terkirim == []


# ------------------------------------------------------------------ ringkas_statistik


def dok(tanggal: str, total=10, aman=5, waspada=3, bahaya=2, **lain) -> dict:
    return {
        "id": tanggal,
        "tanggal": tanggal,
        "total": total,
        "per_tingkat": {"aman": aman, "waspada": waspada, "bahaya": bahaya},
        "per_label": {"normal": 4, "penipuan": 3, "promo": 1},
        "per_jenis": {"pesan": 8, "qr": 2},
        "jumlah_apk": 1,
        "domain_teratas": [["a.xyz", 2], ["b.top", 1]],
        "diperbarui": "2026-12-04T09:00:00Z",
        **lain,
    }


def test_empat_minggu_berakhir_di_hari_ini():
    r = ringkas_statistik([dok("2026-12-04"), dok("2026-11-07")], HARI_INI)
    assert [m.rentang for m in r.minggu] == [
        "7 Nov – 13 Nov",
        "14 Nov – 20 Nov",
        "21 Nov – 27 Nov",
        "28 Nov – 4 Des",
    ]
    assert [m.total for m in r.minggu] == [10, 0, 0, 10]
    assert [m.terbaru for m in r.minggu] == [False, False, False, True]
    assert r.total == 20 and r.ada_data


def test_batas_minggu_tepat():
    r = ringkas_statistik([dok("2026-11-13", total=1), dok("2026-11-14", total=2)], HARI_INI)
    assert [m.total for m in r.minggu] == [1, 2, 0, 0]


def test_dokumen_di_luar_jendela_atau_rusak_diabaikan():
    r = ringkas_statistik(
        [
            dok("2026-11-06"),  # 29 hari lalu
            dok("2026-12-05"),  # besok
            dok("bukan-tanggal"),
            {"tanggal": None},
            {},
            dok("2026-12-03", total=7),
        ],
        HARI_INI,
    )
    assert r.total == 7


def test_angka_tidak_sah_dianggap_nol():
    rusak = dok(
        "2026-12-04",
        total="10",
        per_tingkat={"aman": -3, "waspada": True, "bahaya": 2.5},
        per_label="x",
        jumlah_apk=None,
        domain_teratas="bukan daftar",
    )
    r = ringkas_statistik([rusak], HARI_INI)
    assert r.total == 0 and not r.ada_data and r.jumlah_apk == 0 and r.domain == []
    assert all(b.jumlah == 0 and b.lebar == 0 for m in r.minggu for b in m.batang)
    assert all(b.jumlah == 0 for b in r.label)


def test_label_apk_dan_domain_dijumlahkan_antar_hari():
    r = ringkas_statistik(
        [
            dok("2026-12-04", domain_teratas=[["a.xyz", 2], ["c.top", 5]]),
            dok("2026-12-03", domain_teratas=[["a.xyz", 4]]),
        ],
        HARI_INI,
    )
    assert r.jumlah_apk == 2
    assert {b.nama: b.jumlah for b in r.label} == {
        "Pesan biasa": 8,
        "Mirip penipuan": 6,
        "Promosi": 2,
    }
    assert r.domain == [("a.xyz", 6), ("c.top", 5)]


def test_domain_teratas_dibatasi_sepuluh_dan_domain_berbahaya_dibuang():
    banyak = [[f"d{i:02d}.xyz", 20 - i] for i in range(15)]
    jahat = [["<script>alert(1)</script>.com", 99], ["a b.com", 99], ["contoh", 99], ["x.com", "9"]]
    r = ringkas_statistik([dok("2026-12-04", domain_teratas=banyak + jahat)], HARI_INI)
    assert len(r.domain) == 10 and r.domain[0] == ("d00.xyz", 20)
    assert all("<" not in d and " " not in d for d, _ in r.domain)


@pytest.mark.parametrize(
    ("jumlah", "maks", "harapan"),
    [(0, 10, 0), (10, 0, 0), (-1, 10, 0), (10, 10, 100), (1, 1000, 5), (5, 10, 50), (3, 10, 30)],
)
def test_lebar_batang_kelipatan_lima_minimal_lima(jumlah, maks, harapan):
    assert lebar_batang(jumlah, maks) == harapan


def test_lebar_batang_selalu_kelipatan_lima_di_antara_0_dan_100():
    for maks in (1, 7, 33, 1000):
        for n in range(maks + 1):
            w = lebar_batang(n, maks)
            assert w % 5 == 0 and 0 <= w <= 100


def test_batang_dibandingkan_dengan_nilai_terbesar_semua_minggu():
    r = ringkas_statistik([dok("2026-12-04", aman=100, waspada=50, bahaya=0)], HARI_INI)
    batang = {b.kelas: b for b in r.minggu[-1].batang}
    assert (batang["aman"].lebar, batang["waspada"].lebar, batang["bahaya"].lebar) == (100, 50, 0)


# ------------------------------------------------------------------ halaman /statistik


def _tanpa_inline(html: str) -> None:
    assert not re.search(r"\sstyle\s*=", html, re.I)
    assert not re.search(r"<style[\s>]", html, re.I)
    assert not re.search(r"\son[a-z]+\s*=", html, re.I)
    assert not re.search(r"<script\b(?![^>]*\ssrc=)[^>]*>", html, re.I)


def _tetapkan_hari(monkeypatch) -> None:
    monkeypatch.setattr(modul, "hari_ini_utc", lambda: HARI_INI)


def test_statistik_env_kosong_menampilkan_belum_aktif():
    r = TestClient(app).get("/statistik")
    assert r.status_code == 200
    assert "Statistik belum aktif" in r.text
    _tanpa_inline(r.text)


def test_statistik_env_kosong_tidak_menghubungi_siapa_pun(monkeypatch):
    rekam = Rekam()
    pasang_klien(monkeypatch, rekam)
    assert TestClient(app).get("/statistik").status_code == 200
    assert rekam.request == []


def test_statistik_dengan_data_palsu(monkeypatch):
    aktifkan(monkeypatch, event=False)
    _tetapkan_hari(monkeypatch)
    data = [dok("2026-12-04", total=12, aman=6, waspada=4, bahaya=2), dok("2026-11-10")]
    rekam = Rekam(lambda r: httpx.Response(200, json=data))
    pasang_klien(monkeypatch, rekam)
    r = TestClient(app).get("/statistik")
    assert r.status_code == 200
    html = r.text
    (req,) = rekam.request
    assert (
        req.method == "GET"
        and str(req.url) == URL_BACA
        and req.headers[modul.HEADER_KUNCI] == KUNCI
    )
    for harapan in (
        "28 Nov – 4 Des",
        "7 Nov – 13 Nov",
        "Waspada",
        "Bahaya",
        "Aman",
        "a.xyz",
        "b.top",
    ):
        assert harapan in html
    assert "Mirip penipuan" in html and "Tautan unduhan APK" in html
    assert re.search(r"class=\"batang batang-aman lebar-\d+\"", html)
    assert KUNCI not in html and "azurewebsites" not in html
    _tanpa_inline(html)


def test_statistik_tanpa_data_menampilkan_belum_ada_data(monkeypatch):
    aktifkan(monkeypatch, event=False)
    _tetapkan_hari(monkeypatch)
    pasang_klien(monkeypatch, Rekam(lambda r: httpx.Response(200, json=[])))
    r = TestClient(app).get("/statistik")
    assert r.status_code == 200 and "Belum ada data" in r.text


def test_statistik_domain_berbahaya_di_data_tidak_di_render_sebagai_html(monkeypatch):
    aktifkan(monkeypatch, event=False)
    _tetapkan_hari(monkeypatch)
    data = [dok("2026-12-04", domain_teratas=[["<script>x</script>.com", 3], ["ok.xyz", 1]])]
    pasang_klien(monkeypatch, Rekam(lambda r: httpx.Response(200, json=data)))
    html = TestClient(app).get("/statistik").text
    assert "<script>x" not in html and "ok.xyz" in html
    _tanpa_inline(html)


@pytest.mark.parametrize(
    "handler",
    [
        lambda r: httpx.Response(500),
        lambda r: httpx.Response(401),
        lambda r: httpx.Response(200, text="bukan json"),
        lambda r: httpx.Response(200, json={"galat": "x"}),
        lambda r: httpx.Response(200, json="teks"),
        lambda r: (_ for _ in ()).throw(httpx.ConnectError("mati")),
        lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("lambat")),
    ],
)
def test_function_galat_menghasilkan_pesan_ramah_bukan_500(monkeypatch, handler):
    aktifkan(monkeypatch, event=False)
    pasang_klien(monkeypatch, Rekam(handler))
    r = TestClient(app).get("/statistik")
    assert r.status_code == 200
    assert "Statistik sedang tidak tersedia" in r.text
    _tanpa_inline(r.text)


def test_balasan_function_terlalu_besar_ditolak(monkeypatch):
    aktifkan(monkeypatch, event=False)
    besar = b"[" + b" " * (modul.BATAS_RESPONS_BYTE + 10) + b"]"
    pasang_klien(monkeypatch, Rekam(lambda r: httpx.Response(200, content=besar)))
    r = TestClient(app).get("/statistik")
    assert r.status_code == 200 and "Statistik sedang tidak tersedia" in r.text


def test_function_lambat_dibatasi_waktu_total(monkeypatch):
    aktifkan(monkeypatch, event=False)
    monkeypatch.setattr(modul, "BATAS_WAKTU_DETIK", 0.05)
    monkeypatch.setattr(
        modul, "buat_klien", lambda *a, **k: httpx.AsyncClient(transport=_TransportLambat())
    )
    r = TestClient(app).get("/statistik")
    assert r.status_code == 200 and "Statistik sedang tidak tersedia" in r.text


def test_hasil_di_cache_60_detik_lalu_diambil_ulang(monkeypatch):
    aktifkan(monkeypatch, event=False)
    _tetapkan_hari(monkeypatch)
    rekam = Rekam(lambda r: httpx.Response(200, json=[dok("2026-12-04")]))
    pasang_klien(monkeypatch, rekam)
    jam = {"t": 1000.0}
    monkeypatch.setattr(modul, "_sekarang", lambda: jam["t"])
    klien = TestClient(app)
    for _ in range(3):
        assert klien.get("/statistik").status_code == 200
    assert len(rekam.request) == 1
    jam["t"] += 59
    klien.get("/statistik")
    assert len(rekam.request) == 1
    jam["t"] += 2
    klien.get("/statistik")
    assert len(rekam.request) == 2


def test_kegagalan_di_cache_singkat_lalu_dicoba_lagi(monkeypatch):
    aktifkan(monkeypatch, event=False)
    _tetapkan_hari(monkeypatch)
    keadaan = {"mati": True}

    def handler(r):
        if keadaan["mati"]:
            return httpx.Response(503)
        return httpx.Response(200, json=[dok("2026-12-04")])

    rekam = Rekam(handler)
    pasang_klien(monkeypatch, rekam)
    jam = {"t": 0.0}
    monkeypatch.setattr(modul, "_sekarang", lambda: jam["t"])
    klien = TestClient(app)
    assert "tidak tersedia" in klien.get("/statistik").text
    assert "tidak tersedia" in klien.get("/statistik").text
    assert len(rekam.request) == 1  # tidak menahan 3 detik di setiap muat
    keadaan["mati"] = False
    jam["t"] += modul.TTL_CACHE_GAGAL_DETIK + 1
    assert "Waspada" in klien.get("/statistik").text


# ------------------------------------------------------------------ nav, CSS, env


def test_nav_utama_memuat_tautan_statistik_dan_label_pendek_di_hp():
    html = TestClient(app).get("/").text
    nav = re.search(r"<nav.*?</nav>", html, re.S)
    assert nav and '<a href="/statistik">Statistik</a>' in nav.group(0)
    # "Tentang Model" tetap utuh di teks; awalannya disembunyikan visual di layar sempit.
    assert (
        '<a href="/tentang-model"><span><span class="nav-awalan">Tentang </span>Model</span></a>'
        in nav.group(0)
    )
    css = (ROOT / "app" / "static" / "css" / "app.css").read_text()
    sempit = css[css.index("@media (max-width: 30rem) {\n  .nav-awalan") :]
    assert ".nav-awalan" in sempit[: sempit.index("\n}\n") + 3]


def test_css_punya_kelas_lebar_0_sampai_100_kelipatan_5():
    css = (ROOT / "app" / "static" / "css" / "app.css").read_text()
    for n in range(0, 101, 5):
        assert re.search(rf"\.lebar-{n}\s*\{{\s*width:\s*{n}%;", css), n
    assert ".batang-aman" in css and ".batang-waspada" in css and ".batang-bahaya" in css


def _env(nama: str) -> dict[str, str]:
    return dict(
        b.split("=", 1)
        for b in (ROOT / nama).read_text().splitlines()
        if b and not b.startswith("#") and "=" in b
    )


@pytest.mark.parametrize("berkas", [".env.example", ".env.produksi.example"])
def test_contoh_env_memuat_variabel_statistik_kosong(berkas):
    nilai = _env(berkas)
    for nama in ("STATISTIK_URL_EVENT", "STATISTIK_URL_BACA", "STATISTIK_KUNCI"):
        assert nilai[nama] == "", f"{nama} di {berkas} harus kosong"


@pytest.mark.parametrize("berkas", ["deploy/compose.prod.yml", "docker-compose.yml"])
def test_compose_meneruskan_variabel_statistik_tanpa_wajib(berkas):
    env = yaml.safe_load((ROOT / berkas).read_text())["services"]["app"]["environment"]
    for nama in ("STATISTIK_URL_EVENT", "STATISTIK_URL_BACA", "STATISTIK_KUNCI"):
        assert env[nama] == "${" + nama + ":-}", "kosong berarti fitur mati; tidak boleh wajib"


# ------------------------------------------------------------------ domain dan cache serentak


def test_event_domain_hanya_bila_suffix_publik_dikenali():
    internal = hasil_url("https://id-8291.korban.lokal/x", apk=True)
    assert bangun_event("pesan", hasil(urls=[internal]), 1)["domain"] is None
    for host in ("intranet.korban", "pc-budi.internal", "printer.lan", "x.local"):
        u = hasil_url(f"http://{host}/a", apk=True)
        assert bangun_event("pesan", hasil(urls=[u]), 1)["domain"] is None, host


def test_event_domain_adalah_domain_terdaftar_bukan_host_lengkap():
    u = hasil_url("https://a.b.hadiah-shopee.xyz/x", apk=True)
    assert bangun_event("pesan", hasil(urls=[u]), 1)["domain"] == "hadiah-shopee.xyz"
    u = hasil_url("https://login.bri-promo.co.id/x", apk=True)
    assert bangun_event("pesan", hasil(urls=[u]), 1)["domain"] == "bri-promo.co.id"


class _TransportSerentak(httpx.AsyncBaseTransport):
    def __init__(self) -> None:
        self.jumlah = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.jumlah += 1
        await asyncio.sleep(0.05)  # beri waktu permintaan lain menumpuk
        return httpx.Response(200, json=[dok("2026-12-04")])


async def test_permintaan_serentak_saat_cache_kosong_memanggil_function_sekali(monkeypatch):
    monkeypatch.setenv(modul.ENV_URL_BACA, URL_BACA)
    transport = _TransportSerentak()
    monkeypatch.setattr(modul, "buat_klien", lambda *a, **k: httpx.AsyncClient(transport=transport))
    hasil_semua = await asyncio.gather(*(modul.ambil_statistik() for _ in range(10)))
    assert transport.jumlah == 1
    assert all(h == hasil_semua[0] and h is not None for h in hasil_semua)


async def test_serentak_saat_cache_kedaluwarsa_hanya_satu_panggilan_lagi(monkeypatch):
    monkeypatch.setenv(modul.ENV_URL_BACA, URL_BACA)
    transport = _TransportSerentak()
    monkeypatch.setattr(modul, "buat_klien", lambda *a, **k: httpx.AsyncClient(transport=transport))
    jam = {"t": 100.0}
    monkeypatch.setattr(modul, "_sekarang", lambda: jam["t"])
    await asyncio.gather(*(modul.ambil_statistik() for _ in range(5)))
    assert transport.jumlah == 1
    jam["t"] += modul.TTL_CACHE_DETIK + 1
    await asyncio.gather(*(modul.ambil_statistik() for _ in range(5)))
    assert transport.jumlah == 2


async def test_kegagalan_serentak_juga_hanya_satu_panggilan(monkeypatch):
    monkeypatch.setenv(modul.ENV_URL_BACA, URL_BACA)

    class Mati(_TransportSerentak):
        async def handle_async_request(self, request):
            self.jumlah += 1
            await asyncio.sleep(0.05)
            return httpx.Response(503)

    transport = Mati()
    monkeypatch.setattr(modul, "buat_klien", lambda *a, **k: httpx.AsyncClient(transport=transport))
    hasil_semua = await asyncio.gather(*(modul.ambil_statistik() for _ in range(6)))
    assert transport.jumlah == 1 and hasil_semua == [None] * 6
