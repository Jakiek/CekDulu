"""Halaman Cek, Hasil, Bagikan, dan Tentang Model dengan PostgreSQL sungguhan.

Analisis tautan di-monkeypatch (tanpa jaringan); model teks diganti model palsu.
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.db import ambil_sesi
from app.keamanan_http import PembatasLaju
from app.main import app
from app.models import HasilBersama, Pemeriksaan
from app.services import bersama
from app.services import pemeriksaan as modul_pemeriksaan
from app.services.pemeriksaan import hash_sesi
from tests.unit.test_pemeriksaan import ModelPalsu, hasil_url

RAHASIA = "RAHASIA-PENGGUNA-8812"
URL_BERBAHAYA = "https://hadiah-bri.xyz/unduh.apk"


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


async def _semua_pemeriksaan(fabrik) -> list[Pemeriksaan]:
    async with fabrik() as s:
        return list((await s.scalars(select(Pemeriksaan))).all())


def _id_pemeriksaan(html: str) -> str:
    cocok = re.search(r'name="pemeriksaan_id" value="([0-9a-f-]{36})"', html)
    assert cocok, "formulir Bagikan tidak ada di hasil"
    return cocok.group(1)


def _tautan_bersama(html: str) -> str:
    cocok = re.search(r'value="(http://uji/h/[A-Za-z0-9_-]{22})"', html)
    assert cocok, "tautan bersama tidak ada"
    return cocok.group(1)


async def test_beranda_200_dengan_dua_tab_dan_header(klien):
    r = await klien.get("/")
    assert r.status_code == 200
    assert "Teks/Tautan" in r.text and "Gambar QR" in r.text and "Segera hadir" in r.text
    assert '<textarea id="teks" name="teks"' in r.text
    assert "/static/js/htmx.min.js" in r.text
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert "<script>" not in r.text and "style=" not in r.text


async def test_berkas_statis_dilayani(klien):
    assert (await klien.get("/static/css/app.css")).status_code == 200
    r = await klien.get("/static/js/htmx.min.js")
    assert r.status_code == 200 and r.content.startswith(b"var htmx")


async def test_cek_biasa_halaman_penuh_simpan_dan_cookie(klien, fabrik):
    r = await klien.post("/cek", data={"teks": f"Selamat menang hadiah {RAHASIA}"})
    assert r.status_code == 200
    assert "<html" in r.text
    assert "Bahaya: kemungkinan besar penipuan" in r.text
    assert "mirip penipuan" in r.text and "90%" in r.text
    assert "Bagikan ke keluarga" in r.text and "Laporkan" in r.text
    assert "Hasil ini bantuan, bukan kepastian" in r.text

    set_cookie = r.headers["set-cookie"]
    assert set_cookie.startswith("cekdulu_sesi=")
    assert "HttpOnly" in set_cookie and "SameSite=lax" in set_cookie
    assert "Secure" not in set_cookie  # lokal tanpa HTTPS
    token = klien.cookies["cekdulu_sesi"]
    assert len(token) == 22

    (baris,) = await _semua_pemeriksaan(fabrik)
    assert baris.sesi_hash == hash_sesi(token) != token
    assert baris.jenis == "pesan" and baris.label == "penipuan"
    assert baris.ringkasan["tingkat"] == "bahaya"
    assert baris.ringkasan["judul"] == "Bahaya: kemungkinan besar penipuan"


async def test_cek_htmx_mengembalikan_partial(klien, fabrik):
    r = await klien.post("/cek", data={"teks": "Besok rapat jam 9"}, headers={"HX-Request": "true"})
    assert r.status_code == 200
    assert "<html" not in r.text and "<head" not in r.text
    assert 'class="hasil"' in r.text
    assert "cekdulu_sesi=" in r.headers["set-cookie"]
    (baris,) = await _semua_pemeriksaan(fabrik)
    assert baris.ringkasan is not None


async def test_cookie_secure_di_https_dan_lewat_env(aplikasi, monkeypatch):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=aplikasi), base_url="https://uji"
    ) as c:
        r = await c.post("/cek", data={"teks": "halo"})
    assert "Secure" in r.headers["set-cookie"]

    monkeypatch.setenv("COOKIE_SECURE", "1")
    async with klien_baru(aplikasi) as c:
        r = await c.post("/cek", data={"teks": "halo"})
    assert "Secure" in r.headers["set-cookie"]


async def test_cookie_dipakai_ulang_dan_cookie_rusak_diganti(klien, fabrik):
    await klien.post("/cek", data={"teks": "satu"})
    token = klien.cookies["cekdulu_sesi"]
    r = await klien.post("/cek", data={"teks": "dua"})
    assert "set-cookie" not in r.headers
    assert {p.sesi_hash for p in await _semua_pemeriksaan(fabrik)} == {hash_sesi(token)}

    klien.cookies.set("cekdulu_sesi", "rusak!")
    r = await klien.post("/cek", data={"teks": "tiga"})
    assert "cekdulu_sesi=" in r.headers["set-cookie"]


async def test_teks_pesan_tidak_tersimpan_di_database(klien, fabrik, hasil_analisis):
    hasil_analisis.append(hasil_url("https://contoh.co.id/a?token=rahasia"))
    teks = f"Transfer sekarang ke {RAHASIA} lewat https://contoh.co.id/a?token=rahasia"
    r = await klien.post("/cek", data={"teks": teks})
    assert r.status_code == 200
    async with fabrik() as s:
        for tabel in ("pemeriksaan", "hasil_url", "hasil_bersama"):
            baris = (await s.execute(text(f"select row_to_json(t)::text from {tabel} t"))).all()  # noqa: S608
            assert all(RAHASIA not in b[0] for b in baris), tabel
            assert all("token=rahasia" not in b[0] for b in baris), tabel
        jumlah = await s.scalar(text("select count(*) from hasil_url"))
    assert jumlah == 1


async def test_teks_kosong_dan_terlalu_panjang_ditolak(klien, fabrik):
    r = await klien.post("/cek", data={"teks": "   "})
    assert r.status_code == 422 and "Tempelkan pesan" in r.text
    r = await klien.post("/cek", data={"teks": "a" * 5001}, headers={"HX-Request": "true"})
    assert r.status_code == 422 and "Maksimal 5000" in r.text and "<html" not in r.text
    assert await _semua_pemeriksaan(fabrik) == []


async def test_body_terlalu_besar_ditolak_413(klien):
    r = await klien.post("/cek", data={"teks": "a" * 70_000})
    assert r.status_code == 413


async def test_xss_teks_dan_url_di_hasil_di_escape(klien, hasil_analisis):
    xss = "<script>alert(1)</script>"
    hasil_analisis.append(hasil_url('https://contoh.co.id/"><script>alert(2)</script>'))
    r = await klien.post("/cek", data={"teks": xss})
    assert xss not in r.text
    assert "<script>alert" not in r.text
    assert "&lt;script&gt;alert(1)" in r.text  # dipantulkan di textarea dalam bentuk aman
    r = await klien.post("/cek", data={"teks": xss}, headers={"HX-Request": "true"})
    assert "<script>alert" not in r.text


async def test_hasil_tautan_apk_menampilkan_kartu(klien, hasil_analisis):
    hasil_analisis.append(hasil_url(URL_BERBAHAYA, apk=True))
    r = await klien.post("/cek", data={"teks": URL_BERBAHAYA}, headers={"HX-Request": "true"})
    assert "hadiah-bri.xyz" in r.text
    assert "Tautan ini mengunduh aplikasi Android" in r.text
    assert "Pengalihan" in r.text and "Umur domain" in r.text and "Sekitar 400 hari" in r.text
    assert "diterbitkan oleh Contoh CA" in r.text


async def test_model_tidak_ada_tetap_menampilkan_hasil(aplikasi, klien, hasil_analisis):
    aplikasi.state.model = None
    r = await klien.post("/cek", data={"teks": "Besok rapat jam 9"})
    assert r.status_code == 200
    assert "Belum terlihat tanda penipuan" in r.text
    assert "Model teks belum aktif" in r.text


async def test_alur_penuh_cek_bagikan_buka_lalu_kedaluwarsa(
    klien, fabrik, hasil_analisis, monkeypatch
):
    hasil_analisis.append(hasil_url(URL_BERBAHAYA, apk=True))
    r = await klien.post("/cek", data={"teks": f"Klik {URL_BERBAHAYA} {RAHASIA}"})
    pid = _id_pemeriksaan(r.text)

    r = await klien.post("/bagikan", data={"pemeriksaan_id": pid}, headers={"HX-Request": "true"})
    assert r.status_code == 200 and "<html" not in r.text
    tautan = _tautan_bersama(r.text)
    token = tautan.rsplit("/", 1)[1]
    assert "Kirim lewat WA" in r.text and "Salin tautan" in r.text
    wa = re.search(r'href="(https://wa\.me/\?text=[^"]+)"', r.text)
    assert wa and "%3A%2F%2F" in wa.group(1) and token in wa.group(1)
    assert RAHASIA not in r.text

    async with fabrik() as s:
        baris = (await s.scalars(select(HasilBersama))).one()
        assert baris.token_hash == bersama.hash_token(token)
        assert token not in json.dumps(baris.ringkasan)

    async with klien_baru(app) as anonim:  # pembuka tanpa cookie, seperti HP keluarga
        r = await anonim.get(f"/h/{token}")
    assert r.status_code == 200
    assert "Bahaya: kemungkinan besar penipuan" in r.text
    assert '<meta name="robots" content="noindex">' in r.text
    assert '<meta property="og:title" content="Bahaya: kemungkinan besar penipuan">' in r.text
    assert 'property="og:description"' in r.text
    assert "ha********.xyz" in r.text and "hadiah-bri" not in r.text
    assert RAHASIA not in r.text
    assert r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-robots-tag"] == "noindex"
    assert "Hasil ini bantuan, bukan kepastian" in r.text

    # 7 hari lebih sedikit: kedaluwarsa (waktu dimajukan lewat monkeypatch).
    maju = datetime.now(UTC) + timedelta(days=7, seconds=5)
    monkeypatch.setattr(bersama, "_waktu", lambda sekarang=None: maju)
    r = await klien.get(f"/h/{token}")
    assert r.status_code == 410
    assert "Tautan sudah kedaluwarsa" in r.text
    assert r.headers["cache-control"] == "no-store"


async def test_get_menaikkan_hitungan_head_tidak(klien, fabrik, hasil_analisis):
    r = await klien.post("/cek", data={"teks": "halo"})
    r = await klien.post("/bagikan", data={"pemeriksaan_id": _id_pemeriksaan(r.text)})
    assert r.status_code == 200  # tanpa JS: halaman penuh
    assert "<html" in r.text
    token = _tautan_bersama(r.text).rsplit("/", 1)[1]

    async def dibuka() -> int:
        async with fabrik() as s:
            return (await s.scalars(select(HasilBersama.jumlah_dibuka))).one()

    head = await klien.head(f"/h/{token}")
    assert head.status_code == 200 and head.content == b""
    assert await dibuka() == 0
    await klien.get(f"/h/{token}")
    await klien.get(f"/h/{token}")
    assert await dibuka() == 2
    assert (await klien.head(f"/h/{token}")).status_code == 200
    assert await dibuka() == 2


async def test_token_acak_atau_rusak_404(klien):
    for token in ("A" * 22, "pendek", "x" * 80):
        r = await klien.get(f"/h/{token}")
        assert r.status_code == 404
        assert r.headers["cache-control"] == "no-store"
        assert "Tautan tidak ditemukan" in r.text
    assert (await klien.head(f"/h/{'B' * 22}")).status_code == 404


async def test_bagikan_milik_sesi_lain_404(aplikasi, fabrik):
    async with klien_baru(aplikasi) as pemilik, klien_baru(aplikasi) as lain:
        r = await pemilik.post("/cek", data={"teks": "halo"})
        pid = _id_pemeriksaan(r.text)
        await lain.post("/cek", data={"teks": "halo juga"})  # punya cookie sesi sendiri
        assert (await lain.post("/bagikan", data={"pemeriksaan_id": pid})).status_code == 404
    async with klien_baru(aplikasi) as tanpa_cookie:
        assert (
            await tanpa_cookie.post("/bagikan", data={"pemeriksaan_id": pid})
        ).status_code == 404
    async with fabrik() as s:
        assert await s.scalar(select(HasilBersama.id)) is None


async def test_bagikan_id_ngawur_404_dan_htmx_berupa_partial(klien):
    await klien.post("/cek", data={"teks": "halo"})
    for nilai in ("", "bukan-uuid", "00000000-0000-0000-0000-000000000000"):
        r = await klien.post("/bagikan", data={"pemeriksaan_id": nilai})
        assert r.status_code == 404
    r = await klien.post(
        "/bagikan",
        data={"pemeriksaan_id": "00000000-0000-0000-0000-000000000000"},
        headers={"HX-Request": "true"},
    )
    assert r.status_code == 404 and "<html" not in r.text


async def test_tentang_model_tanpa_metrics(klien, monkeypatch, tmp_path):
    monkeypatch.setenv("METRICS_PATH", str(tmp_path / "tidak-ada.json"))
    r = await klien.get("/tentang-model")
    assert r.status_code == 200
    assert "Model belum dilatih" in r.text
    assert "F1 macro" not in r.text and "Confusion matrix" not in r.text
    assert "Keterbatasan" in r.text and "bukan kepastian" in r.text


async def test_tentang_model_metrics_rusak_dianggap_belum_dilatih(klien, monkeypatch, tmp_path):
    rusak = tmp_path / "metrics.json"
    rusak.write_text("{bukan json", encoding="utf-8")
    monkeypatch.setenv("METRICS_PATH", str(rusak))
    assert "Model belum dilatih" in (await klien.get("/tentang-model")).text


async def test_tentang_model_dengan_metrics_contoh(klien, monkeypatch, tmp_path):
    metrics = {
        "versi": "uji-0.1",
        "tanggal": "2026-01-02T03:04:05+00:00",
        "algoritma": "logistic_regression",
        "jumlah_data": {
            "latih": {"normal": 111, "penipuan": 222, "promo": 333},
            "uji": {"normal": 11, "penipuan": 22, "promo": 33},
        },
        "test": {
            "accuracy": 0.8125,
            "f1_macro": 0.7777,
            "per_kelas": {
                "normal": {"presisi": 0.5, "recall": 0.6, "f1": 0.55, "dukungan": 11},
                "penipuan": {"presisi": 0.9, "recall": 0.8642, "f1": 0.88, "dukungan": 22},
                "promo": {"presisi": 0.7, "recall": 0.7, "f1": 0.7, "dukungan": 33},
            },
            "confusion_matrix": {
                "urutan_label": ["normal", "penipuan", "promo"],
                "matriks": [[7, 2, 2], [1, 19, 2], [3, 7, 23]],
            },
        },
    }
    path = tmp_path / "metrics.json"
    path.write_text(json.dumps(metrics), encoding="utf-8")
    monkeypatch.setenv("METRICS_PATH", str(path))
    r = await klien.get("/tentang-model")
    assert r.status_code == 200
    assert "Model belum dilatih" not in r.text
    for harus in ("uji-0.1", "Regresi logistik", "0.778", "0.864", "0.812", "mirip penipuan: 222"):
        assert harus in r.text, harus
    assert "2 Januari 2026" in r.text
    assert "Uji modus penipuan baru" not in r.text
    assert "<td>19</td>" in r.text and "<td>23</td>" in r.text
    assert "label prediksi" in r.text


def _metrics_modus_baru() -> dict:
    return {
        "versi": "uji-0.2",
        "tanggal": "2026-12-03T01:10:43+00:00",
        "algoritma": "linear_svc",
        "kriteria_pemilihan": "panjang dan teknis",
        "cv": {"n_lipatan": 5, "hasil": {"a": {}, "b": {}, "c": {}}},
        "jumlah_data": {"latih": {"normal": 1}, "uji": {"normal": 1}},
        "test": {"accuracy": 0.9, "f1_macro": 0.9, "per_kelas": {}},
        "uji_terpisah": {
            "modus_baru": {
                "jumlah_per_kelas": {"normal": 15, "penipuan": 45, "promo": 10, "total": 70},
                "accuracy": 0.8714,
                "recall_penipuan": 0.9556,
                "confusion_matrix": {
                    "urutan_label": ["normal", "penipuan", "promo"],
                    "matriks": [[10, 5, 0], [1, 43, 1], [0, 2, 8]],
                },
                "per_kelompok": {
                    "judol": {"jumlah": 6, "benar": 5},
                    "apk_kurir": {"jumlah": 7, "benar": 7},
                    "modus_x": {"jumlah": 3, "benar": 1},
                    "sah_kurir": {"jumlah": 4, "benar": 3},
                    "sah_umum": {"jumlah": 5, "benar": 5},
                },
                "near_duplikat_latih": {"persen": 4.3},
            }
        },
    }


async def test_tentang_model_bagian_modus_baru(klien, monkeypatch, tmp_path):
    path = tmp_path / "metrics.json"
    path.write_text(json.dumps(_metrics_modus_baru()), encoding="utf-8")
    monkeypatch.setenv("METRICS_PATH", str(path))
    r = await klien.get("/tentang-model")
    assert r.status_code == 200
    t = r.text
    assert "Uji modus penipuan baru" in t
    assert "43 dari 45 pesan penipuan dikenali" in t
    assert "0.871" in t
    assert "Judi online" in t and "APK berkedok kurir" in t
    assert t.index("APK berkedok kurir") < t.index("Judi online") < t.index("modus_x")
    assert "Pesan sah pembanding" in t and "Kurir resmi" in t and "Pesan sehari-hari" in t
    # normal 5 + promo 2 salah dari 15 + 10 = 25 pesan sah
    assert "7 dari 25 pesan sah keliru dianggap penipuan." in t
    assert "4,3%" in t
    assert "3 Desember 2026" in t and "LinearSVC (SVM linear)" in t
    assert "Dipilih dari tiga algoritma lewat 5-fold cross-validation" in t
    assert "SMS tahun 2018" in t


async def test_tentang_model_tanpa_uji_terpisah_tidak_menampilkan_bagian(
    klien, monkeypatch, tmp_path
):
    m = _metrics_modus_baru()
    del m["uji_terpisah"]
    path = tmp_path / "metrics.json"
    path.write_text(json.dumps(m), encoding="utf-8")
    monkeypatch.setenv("METRICS_PATH", str(path))
    r = await klien.get("/tentang-model")
    assert r.status_code == 200
    assert "Uji modus penipuan baru" not in r.text
    assert "Hasil pada test set" in r.text


async def test_tentang_model_uji_terpisah_rusak_tidak_error(klien, monkeypatch, tmp_path):
    m = _metrics_modus_baru()
    m["uji_terpisah"] = {"modus_baru": {"confusion_matrix": "rusak", "per_kelompok": []}}
    path = tmp_path / "metrics.json"
    path.write_text(json.dumps(m), encoding="utf-8")
    monkeypatch.setenv("METRICS_PATH", str(path))
    r = await klien.get("/tentang-model")
    assert r.status_code == 200
    assert "pesan sah keliru" not in r.text


async def test_healthz_tetap_ada(klien):
    r = await klien.get("/healthz")
    assert r.json() == {"status": "ok"}
    assert "content-security-policy" in r.headers


async def test_halaman_tak_ada_memakai_halaman_ramah_dengan_header(klien):
    r = await klien.get("/tidak-ada")
    assert r.status_code == 404 and "text/html" in r.headers["content-type"]
    assert "content-security-policy" in r.headers


async def test_rate_limit_cek_429_di_aplikasi_nyata(aplikasi, klien):
    aplikasi.state.pembatas = PembatasLaju()
    kode = [(await klien.post("/cek", data={"teks": "halo"})).status_code for _ in range(11)]
    assert kode[:10] == [200] * 10
    assert kode[10] == 429


def test_cek_html_tidak_memuat_skrip_atau_gaya_inline():
    templat = Path(__file__).resolve().parents[2] / "app" / "templates"
    daftar = sorted(templat.glob("*.html"))
    assert daftar, "folder template tidak ditemukan"
    for berkas in daftar:
        isi = berkas.read_text(encoding="utf-8")
        assert not re.search(r"<script(?![^>]*\bsrc=)", isi), berkas
        assert " style=" not in isi and "<style" not in isi, berkas
        assert not re.search(r"\son[a-z]+=", isi), berkas
        assert "|safe" not in isi, berkas


@pytest.mark.parametrize(
    "akhir",
    [
        "https://wa.me/6281234567890",
        "https://situs.co.id/u/budi@mail.com",
        "https://bank.co.id/rekening/1234567890123",
    ],
)
async def test_hasil_url_di_db_tanpa_data_pribadi_dari_path(klien, fabrik, hasil_analisis, akhir):
    hasil_analisis.append(hasil_url(akhir, akhir=akhir))
    r = await klien.post("/cek", data={"teks": akhir})
    assert r.status_code == 200
    async with fabrik() as s:
        baris = (await s.execute(text("select row_to_json(t)::text from hasil_url t"))).all()
    assert len(baris) == 1
    for terlarang in ("6281234567890", "budi", "mail.com", "1234567890123"):
        assert terlarang not in baris[0][0]


async def _bagikan_dari_hasil(klien) -> httpx.Response:
    r = await klien.post("/cek", data={"teks": "halo"})
    return await klien.post("/bagikan", data={"pemeriksaan_id": _id_pemeriksaan(r.text)})


async def test_bagikan_produksi_tanpa_base_url_gagal_ramah(klien, fabrik, monkeypatch, caplog):
    monkeypatch.setenv("LINGKUNGAN", "produksi")
    monkeypatch.delenv("BASE_URL_PUBLIK", raising=False)
    caplog.set_level("ERROR")
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://jahat.example") as c:
        r = await c.post("/cek", data={"teks": "halo"})
        r = await c.post("/bagikan", data={"pemeriksaan_id": _id_pemeriksaan(r.text)})
    assert r.status_code == 500 and "jahat.example" not in r.text
    assert "BASE_URL_PUBLIK" in caplog.text
    async with fabrik() as s:
        assert await s.scalar(select(HasilBersama.id)) is None


async def test_bagikan_produksi_memakai_base_url_publik(klien, monkeypatch):
    monkeypatch.setenv("LINGKUNGAN", "produksi")
    monkeypatch.setenv("BASE_URL_PUBLIK", "https://cekdulu.example/")
    r = await _bagikan_dari_hasil(klien)
    assert r.status_code == 200
    assert re.search(r'value="https://cekdulu\.example/h/[A-Za-z0-9_-]{22}"', r.text)


async def test_bagikan_pengembangan_memakai_host(klien, monkeypatch):
    monkeypatch.delenv("LINGKUNGAN", raising=False)
    monkeypatch.delenv("BASE_URL_PUBLIK", raising=False)
    r = await _bagikan_dari_hasil(klien)
    assert 'value="http://uji/h/' in r.text


@pytest.mark.parametrize("htmx", [False, True])
async def test_galat_500_generik_tanpa_bocor(aplikasi, monkeypatch, caplog, htmx):
    async def meledak(*a, **k):
        raise ValueError("RAHASIA-123")

    monkeypatch.setattr("app.routes.halaman.periksa_teks", meledak)
    caplog.set_level("DEBUG")
    transport = httpx.ASGITransport(app=aplikasi, raise_app_exceptions=False)
    headers = {"HX-Request": "true"} if htmx else {}
    async with httpx.AsyncClient(transport=transport, base_url="http://uji") as c:
        r = await c.post("/cek", data={"teks": "halo RAHASIA-123"}, headers=headers)
    assert r.status_code == 500
    assert "Maaf, ada gangguan" in r.text
    assert "RAHASIA" not in r.text and "Traceback" not in r.text and "ValueError" not in r.text
    assert ("<html" not in r.text) == htmx
    assert "content-security-policy" in r.headers
    assert "RAHASIA" not in caplog.text


async def test_405_mempertahankan_header_allow(klien):
    r = await klien.get("/cek")
    assert r.status_code == 405
    assert "POST" in r.headers["allow"]
    assert "text/html" in r.headers["content-type"]
    r = await klien.post("/healthz")
    assert r.status_code == 405 and "GET" in r.headers["allow"]


async def test_head_bersama_dibatasi_tetapi_tidak_menaikkan_hitungan(aplikasi, klien, fabrik):
    r = await _bagikan_dari_hasil(klien)
    token = _tautan_bersama(r.text).rsplit("/", 1)[1]
    aplikasi.state.pembatas = PembatasLaju()
    kode = [(await klien.head(f"/h/{token}")).status_code for _ in range(61)]
    assert kode[:60] == [200] * 60 and kode[60] == 429
    async with fabrik() as s:
        assert (await s.scalars(select(HasilBersama.jumlah_dibuka))).one() == 0
