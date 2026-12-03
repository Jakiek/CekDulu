"""Login Admin: serangan dan kasus tepi. Tanpa Postgres: DB diganti sesi palsu di memori.

Yang diuji: pesan galat seragam dan verifikasi argon2 tiruan, pembatas laju, cookie palsu atau
kedaluwarsa, password diganti, admin dihapus, CSRF (token, Origin, Referer), fitur mati tanpa
kunci, header no-store, dan pola "default-tolak" untuk halaman Admin berikutnya.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from argon2 import PasswordHasher
from fastapi import APIRouter, Depends, FastAPI, Request
from fastapi.responses import PlainTextResponse

from app.db import ambil_sesi
from app.keamanan_http import CSP, PembatasLaju
from app.main import app
from app.models import Admin
from app.routes import admin as rute
from app.services import admin as layanan

ROOT = Path(__file__).resolve().parents[2]
KUNCI = "k" * 40
PASSWORD = "kata-sandi-uji-123"  # noqa: S105 (nilai uji)
HASH = layanan.HASHER.hash(PASSWORD)
COOKIE = rute.NAMA_COOKIE_SESI


class SesiPalsu:
    """Cukup untuk ``sesi.get``, ``sesi.scalar(select(Admin)...)``, dan ``commit``."""

    def __init__(self) -> None:
        self.admins: dict[int, Admin] = {}
        self.jumlah_commit = 0

    def tambah(self, admin_id: int, username: str, password_hash: str) -> Admin:
        admin = Admin(id=admin_id, username=username, password_hash=password_hash)
        self.admins[admin_id] = admin
        return admin

    async def get(self, model: type, pk: int) -> Admin | None:
        assert model is Admin
        return self.admins.get(pk)

    async def scalar(self, stmt) -> Admin | None:
        nama = next(iter(stmt.compile().params.values()))
        return next((a for a in self.admins.values() if a.username == nama), None)

    async def commit(self) -> None:
        self.jumlah_commit += 1


class Pengintai:
    """Bungkus PasswordHasher: catat hash yang diverifikasi."""

    def __init__(self, asli: PasswordHasher) -> None:
        self.asli = asli
        self.diverifikasi: list[str] = []

    def verify(self, password_hash: str, password: str) -> bool:
        self.diverifikasi.append(password_hash)
        return self.asli.verify(password_hash, password)

    def __getattr__(self, nama: str):
        return getattr(self.asli, nama)


@pytest.fixture(autouse=True)
def _reset_catatan():
    rute._alasan_tercatat.clear()
    yield
    rute._alasan_tercatat.clear()


@pytest.fixture
def db() -> SesiPalsu:
    sesi = SesiPalsu()
    sesi.tambah(1, "budi", HASH)
    sesi.tambah(2, "sari", layanan.HASHER.hash("sandi-lain-sari-456"))
    return sesi


@pytest.fixture
async def klien(db: SesiPalsu, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[httpx.AsyncClient]:
    monkeypatch.setenv(layanan.NAMA_ENV_KUNCI, KUNCI)
    monkeypatch.delenv("COOKIE_SECURE", raising=False)
    monkeypatch.delenv("BASE_URL_PUBLIK", raising=False)

    async def sesi_uji():
        yield db

    app.dependency_overrides[ambil_sesi] = sesi_uji
    lama = getattr(app.state, "pembatas", None)
    app.state.pembatas = None
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://uji"
    ) as c:
        yield c
    app.dependency_overrides.pop(ambil_sesi, None)
    app.state.pembatas = lama


def csrf_dari(html: str) -> str:
    cocok = re.search(r'name="csrf" value="([^"]+)"', html)
    assert cocok, "token csrf tidak ada di halaman"
    return cocok.group(1)


async def kirim_masuk(
    c: httpx.AsyncClient, username: str = "budi", password: str = PASSWORD, **header: str
) -> httpx.Response:
    token = csrf_dari((await c.get("/admin/masuk")).text)
    return await c.post(
        "/admin/masuk",
        data={"csrf": token, "username": username, "password": password},
        headers=header,
    )


async def masuk_sebagai(c: httpx.AsyncClient, username: str = "budi", password: str = PASSWORD):
    r = await kirim_masuk(c, username, password)
    assert r.status_code == 303, r.text
    return r


def pesan_galat(html: str) -> str:
    cocok = re.search(r'id="galat-masuk">\s*<p>.*?</svg>\s*(.*?)</p>', html, re.S)
    assert cocok, html
    return cocok.group(1).strip()


async def buka(c: httpx.AsyncClient, cookie: str | None, path: str = "/admin", **h: str):
    headers = {"Cookie": f"{COOKIE}={cookie}"} if cookie is not None else {}
    return await c.get(path, headers={**headers, **h})


def tanpa_sesi(r: httpx.Response) -> bool:
    return r.status_code == 303 and r.headers["location"] == "/admin/masuk"


# ------------------------------------------------------------------ login


async def test_login_sukses_pasang_cookie_ketat_lalu_beranda_terbuka(klien):
    r = await masuk_sebagai(klien)
    assert r.headers["location"] == "/admin"
    sesi = next(h for h in r.headers.get_list("set-cookie") if h.startswith(f"{COOKIE}="))
    kecil = sesi.lower()
    assert "httponly" in kecil and "samesite=strict" in kecil and "path=/admin" in kecil
    assert f"max-age={layanan.MASA_SESI_DETIK}" in kecil
    assert "secure" not in kecil  # http biasa; lihat test COOKIE_SECURE di bawah
    assert PASSWORD not in sesi
    # cookie pra-login dihapus
    assert any(
        h.startswith(f"{rute.NAMA_COOKIE_PRA}=") and "max-age=0" in h.lower()
        for h in r.headers.get_list("set-cookie")
    )
    b = await klien.get("/admin")
    assert b.status_code == 200 and "budi" in b.text and "Moderasi" in b.text


async def test_cookie_secure_di_produksi_walau_skema_http(klien, monkeypatch):
    # Uvicorn di belakang Caddy melihat http; LINGKUNGAN=produksi tetap menyalakan Secure.
    monkeypatch.setenv("LINGKUNGAN", "produksi")
    r = await klien.get("/admin/masuk")
    baris = r.headers["set-cookie"].lower()
    assert baris.startswith(f"{rute.NAMA_COOKIE_PRA}=") and "secure" in baris
    # Cookie sesi dan penghapusannya: dibangun langsung (klien http tak mengirim ulang Secure).
    from fastapi import Response
    from starlette.requests import Request

    req = Request(
        {
            "type": "http",
            "scheme": "http",
            "method": "GET",
            "path": "/",
            "headers": [],
            "query_string": b"",
        }
    )
    res = Response()
    rute._pasang_cookie(res, req, rute.NAMA_COOKIE_SESI, "nilai", 60)
    rute._hapus_cookie_sesi(res, req)
    assert all("secure" in h.lower() for h in res.headers.getlist("set-cookie"))
    monkeypatch.setenv("LINGKUNGAN", "pengembangan")
    res2 = Response()
    rute._pasang_cookie(res2, req, rute.NAMA_COOKIE_SESI, "nilai", 60)
    assert "secure" not in res2.headers["set-cookie"].lower()


async def test_cookie_secure_di_https_dan_mengikuti_cookie_secure(klien, monkeypatch):
    # Lewat https: atribut Secure dipasang (cookie pra-login dan sesi).
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://uji"
    ) as aman:
        r = await masuk_sebagai(aman)
        for nama in (COOKIE, rute.NAMA_COOKIE_PRA):
            baris = next(h for h in r.headers.get_list("set-cookie") if h.startswith(f"{nama}="))
            assert "secure" in baris.lower() and "httponly" in baris.lower()
    # Di belakang proxy yang menutup TLS: COOKIE_SECURE=1 memaksa Secure walau skema http.
    monkeypatch.setenv("COOKIE_SECURE", "1")
    r = await klien.get("/admin/masuk")
    assert "secure" in r.headers["set-cookie"].lower()


async def test_username_dinormalisasi_saat_login(klien):
    assert (await kirim_masuk(klien, "  BUDI ")).status_code == 303


async def test_gagal_pesan_sama_untuk_user_tidak_ada_dan_password_salah(klien, caplog):
    caplog.set_level(logging.INFO, logger="app.routes.admin")
    tak_ada = await kirim_masuk(klien, "hantu", "password-salah-123")
    salah = await kirim_masuk(klien, "budi", "password-salah-123")
    bentuk_buruk = await kirim_masuk(klien, "bu di", "password-salah-123")
    assert [tak_ada.status_code, salah.status_code, bentuk_buruk.status_code] == [401] * 3
    pesan = {pesan_galat(r.text) for r in (tak_ada, salah, bentuk_buruk)}
    assert pesan == {rute.PESAN_GAGAL} == {"Username atau password salah."}
    assert not any(c.name == COOKIE for c in klien.cookies.jar)
    assert (await klien.get("/admin")).status_code == 303
    # Kegagalan dicatat (IP + jejak HMAC), isian username dan password tidak.
    catatan = caplog.text
    assert catatan.count("Login admin gagal") == 3 and "ip=" in catatan
    jejak = layanan.jejak_username(KUNCI.encode(), "hantu")
    assert f"jejak={jejak}" in catatan and len(jejak) == 8
    assert "hantu" not in catatan and "budi" not in catatan
    assert "password-salah-123" not in catatan and PASSWORD not in catatan


@pytest.mark.parametrize(
    "isian",
    [
        "correcthorsebatterystaple",  # password sungguhan yang cocok dengan pola username
        "kata-sandi-uji-123",  # password benar yang salah diketik di kolom username
        "Sandi RAHASIA!\nLogin admin berhasil admin_id=1",
    ],
)
async def test_log_gagal_tidak_membocorkan_isian_username(klien, caplog, isian):
    caplog.set_level(logging.DEBUG)
    r = await kirim_masuk(klien, isian, "password-salah-123")
    assert r.status_code == 401
    inti = isian.split("\n")[0]
    assert inti not in caplog.text and "RAHASIA" not in caplog.text
    assert "\nLogin admin berhasil" not in caplog.text
    assert "Login admin gagal" in caplog.text
    # Formulir yang ditampilkan ulang pun tidak menggemakan isian itu.
    assert inti not in r.text


async def test_jejak_username_berkunci_dan_stabil():
    k1, k2 = KUNCI.encode(), b"z" * 40
    assert layanan.jejak_username(k1, " Budi ") == layanan.jejak_username(k1, "budi")
    assert layanan.jejak_username(k1, "budi") != layanan.jejak_username(k2, "budi")
    assert layanan.jejak_username(k1, "budi") != layanan.jejak_username(k1, "sari")
    import hashlib

    assert layanan.jejak_username(k1, "budi") != hashlib.sha256(b"budi").hexdigest()[:8]


async def test_verifikasi_tiruan_dijalankan_saat_user_tidak_ada(klien, monkeypatch):
    spy = Pengintai(layanan.HASHER)
    monkeypatch.setattr(layanan, "HASHER", spy)
    await kirim_masuk(klien, "hantu", "password-salah-123")
    assert spy.diverifikasi == [layanan._HASH_TIRUAN]
    await kirim_masuk(klien, "bu di", "password-salah-123")  # bentuk username tak valid
    assert spy.diverifikasi == [layanan._HASH_TIRUAN] * 2
    await kirim_masuk(klien, "budi", "x" * (layanan.PASSWORD_MAKS + 1))  # password raksasa
    assert spy.diverifikasi[-1] == HASH and len(spy.diverifikasi) == 3
    await kirim_masuk(klien, "budi", "password-salah-123")
    assert spy.diverifikasi[-1] == HASH and len(spy.diverifikasi) == 4


async def test_password_raksasa_ditolak_walau_diawali_password_benar(klien):
    r = await kirim_masuk(klien, "budi", PASSWORD + "x" * layanan.PASSWORD_MAKS)
    assert r.status_code == 401


async def test_hash_tiruan_adalah_argon2id_berparameter_sama():
    assert layanan._HASH_TIRUAN.startswith("$argon2id$")
    assert not layanan.HASHER.check_needs_rehash(layanan._HASH_TIRUAN)


async def test_hash_rusak_di_db_menolak_login_tanpa_galat_server(klien, db):
    db.admins[1].password_hash = "bukan-hash"  # noqa: S105
    assert (await kirim_masuk(klien)).status_code == 401


async def test_hash_lama_di_rehash_dan_sesi_baru_tetap_sah(klien, db):
    lemah = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
    db.admins[1].password_hash = lemah.hash(PASSWORD)
    lama = db.admins[1].password_hash
    await masuk_sebagai(klien)
    assert db.admins[1].password_hash != lama and db.jumlah_commit == 1
    assert db.admins[1].password_hash.startswith("$argon2id$")
    assert not layanan.HASHER.check_needs_rehash(db.admins[1].password_hash)
    assert (await klien.get("/admin")).status_code == 200  # cookie memakai sidik hash baru


async def test_rate_limit_login_5_per_15_menit_per_ip(klien):
    app.state.pembatas = PembatasLaju()
    kode = [(await kirim_masuk(klien, "budi", "salah-salah-salah")).status_code for _ in range(5)]
    assert kode == [401] * 5
    r = await kirim_masuk(klien, "budi", PASSWORD)  # password benar pun tertahan
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    assert (await klien.get("/admin/masuk")).status_code == 200  # membuka formulir tak dibatasi
    assert (await klien.get("/admin")).status_code == 303


# ------------------------------------------------------------------ cookie sesi


async def test_cookie_palsu_ditolak_dan_dihapus(klien):
    await masuk_sebagai(klien)
    asli = klien.cookies.get(COOKIE, path="/admin")
    assert asli
    awal, tanda = asli.rsplit(".", 1)
    palsu = [
        f"{awal}.{'A' * 43}",  # tanda tangan diganti
        asli.replace(".1.", ".2.", 1),  # admin_id diganti, tanda tangan lama
        f"{awal.replace('.1.', '.2.', 1)}.{tanda}",
        "v1.2.1.0000000000000000." + tanda,
        "",
        "sampah",
        layanan.buat_cookie_sesi(b"z" * 40, 1, HASH),  # ditandatangani kunci lain
    ]
    for nilai in palsu:
        r = await buka(klien, nilai)
        assert tanpa_sesi(r), nilai
        hapus = r.headers["set-cookie"].lower()
        assert f"{COOKIE}=" in hapus and "max-age=0" in hapus
    assert (await buka(klien, asli)).status_code == 200  # yang asli tetap jalan


async def test_cookie_admin_lain_tidak_bisa_diambil_alih_dengan_ganti_id(klien):
    await masuk_sebagai(klien, "budi")
    asli = klien.cookies.get(COOKIE, path="/admin")
    assert asli
    r = await buka(klien, asli.replace(".1.", ".2.", 1))
    assert tanpa_sesi(r)


async def test_cookie_kedaluwarsa_setelah_8_jam(klien, monkeypatch):
    await masuk_sebagai(klien)
    cookie = klien.cookies.get(COOKIE, path="/admin")
    sekarang = layanan.sekarang()
    monkeypatch.setattr(layanan, "sekarang", lambda: sekarang + layanan.MASA_SESI_DETIK - 5)
    assert (await buka(klien, cookie)).status_code == 200
    monkeypatch.setattr(layanan, "sekarang", lambda: sekarang + layanan.MASA_SESI_DETIK + 5)
    assert tanpa_sesi(await buka(klien, cookie))


async def test_ganti_password_mencabut_sesi_lama(klien, db):
    await masuk_sebagai(klien)
    cookie = klien.cookies.get(COOKIE, path="/admin")
    assert (await buka(klien, cookie)).status_code == 200
    db.admins[1].password_hash = layanan.HASHER.hash("password-baru-987654")
    assert tanpa_sesi(await buka(klien, cookie))
    # Password lama tak lagi bisa masuk; yang baru bisa.
    assert (await kirim_masuk(klien, "budi", PASSWORD)).status_code == 401
    assert (await kirim_masuk(klien, "budi", "password-baru-987654")).status_code == 303


async def test_admin_dihapus_mencabut_sesi(klien, db):
    await masuk_sebagai(klien)
    cookie = klien.cookies.get(COOKIE, path="/admin")
    del db.admins[1]
    assert tanpa_sesi(await buka(klien, cookie))


async def test_tanpa_login_303_untuk_biasa_dan_401_fragmen_untuk_htmx(klien):
    r = await klien.get("/admin")
    assert tanpa_sesi(r)
    h = await klien.get("/admin", headers={"HX-Request": "true"})
    assert h.status_code == 401
    assert "<html" not in h.text and "/admin/masuk" in h.text and "Sesi Admin berakhir" in h.text
    assert "location" not in h.headers


async def test_post_tanpa_sesi_dialihkan_bukan_dieksekusi(klien):
    r = await klien.post("/admin/keluar", data={"csrf": "apa-saja"})
    assert tanpa_sesi(r)


# ------------------------------------------------------------------ CSRF (setelah masuk)


async def _siap_csrf(klien) -> str:
    await masuk_sebagai(klien)
    return csrf_dari((await klien.get("/admin")).text)


async def _masih_masuk(klien) -> bool:
    return (await klien.get("/admin")).status_code == 200


async def test_token_csrf_di_halaman_terikat_ke_sesi_dan_ada_di_hx_headers(klien):
    await masuk_sebagai(klien)
    html = (await klien.get("/admin")).text
    token = csrf_dari(html)
    cookie = klien.cookies.get(COOKIE, path="/admin")
    assert token == layanan.token_csrf_sesi(KUNCI.encode(), cookie)
    hx = json.loads(re.search(r"hx-headers='([^']*)'", html).group(1))
    assert hx == {"X-CSRF-Token": token}


async def test_post_tanpa_token_ditolak_dan_sesi_tidak_berubah(klien):
    await masuk_sebagai(klien)
    r = await klien.post("/admin/keluar")
    assert r.status_code == 403 and "ditolak" in r.text
    assert await _masih_masuk(klien)


async def test_post_token_salah_ditolak(klien):
    token = await _siap_csrf(klien)
    for salah in ["", "salah", token[:-1] + ("A" if token[-1] != "A" else "B"), token + "x", "é"]:
        r = await klien.post("/admin/keluar", data={"csrf": salah})
        assert r.status_code == 403, salah
        if salah.isascii():
            r = await klien.post("/admin/keluar", headers={"X-CSRF-Token": salah})
            assert r.status_code == 403, salah
    assert await _masih_masuk(klien)


async def test_token_dari_sesi_lain_ditolak(klien, db):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://uji"
    ) as lain:
        await masuk_sebagai(lain, "sari", "sandi-lain-sari-456")
        token_lain = csrf_dari((await lain.get("/admin")).text)
    await masuk_sebagai(klien)
    assert (await klien.post("/admin/keluar", data={"csrf": token_lain})).status_code == 403
    assert await _masih_masuk(klien)


async def test_token_pra_login_tidak_berlaku_sebagai_token_sesi(klien):
    await masuk_sebagai(klien)
    nonce = layanan.buat_nonce()
    pra = layanan.token_csrf_pra(KUNCI.encode(), nonce)
    assert (await klien.post("/admin/keluar", data={"csrf": pra})).status_code == 403


@pytest.mark.parametrize(
    "header",
    [
        {"Origin": "https://jahat.example"},
        {"Origin": "null"},
        {"Origin": ""},
        {"Origin": "http://uji.jahat.example"},
        {"Origin": "http://uji@jahat.example"},
        {"Origin": "http://jahat.example/uji"},
        {"Referer": "https://jahat.example/halaman"},
        {"Referer": "http://jahat.example/uji"},
        {"Origin": "https://jahat.example", "Referer": "http://uji/admin"},
        {"Origin": "http://uji", "Referer": "https://jahat.example/x"},  # keduanya diperiksa
        {"Origin": "http://["},  # tak bisa diurai: ditolak, bukan 500
        {"Referer": "http://["},
        {"Origin": "http://uji", "Referer": "http://[::1"},
    ],
)
async def test_origin_atau_referer_asing_ditolak_walau_token_benar(klien, header):
    token = await _siap_csrf(klien)
    r = await klien.post("/admin/keluar", data={"csrf": token}, headers=header)
    assert r.status_code == 403, header
    assert await _masih_masuk(klien)


@pytest.mark.parametrize(
    "header",
    [{}, {"Origin": "http://uji"}, {"Origin": "http://UJI"}, {"Referer": "http://uji/admin"}],
)
async def test_asal_sama_dan_token_benar_diterima(klien, header):
    token = await _siap_csrf(klien)
    r = await klien.post("/admin/keluar", data={"csrf": token}, headers=header)
    assert r.status_code == 303 and r.headers["location"] == "/admin/masuk"
    assert "max-age=0" in r.headers["set-cookie"].lower()


async def test_header_x_csrf_token_dipakai_htmx(klien):
    token = await _siap_csrf(klien)
    r = await klien.post("/admin/keluar", headers={"X-CSRF-Token": token, "HX-Request": "true"})
    assert r.status_code == 303


async def test_base_url_publik_diterima_sebagai_asal(klien, monkeypatch):
    monkeypatch.setenv("BASE_URL_PUBLIK", "https://cekdulu.example")
    token = await _siap_csrf(klien)
    ok = await klien.post(
        "/admin/keluar", data={"csrf": token}, headers={"Origin": "https://cekdulu.example"}
    )
    assert ok.status_code == 303
    token = await _siap_csrf(klien)
    buruk = await klien.post(
        "/admin/keluar", data={"csrf": token}, headers={"Origin": "https://lain.example"}
    )
    assert buruk.status_code == 403


async def test_get_keluar_tidak_mengeluarkan_siapa_pun(klien):
    await masuk_sebagai(klien)
    r = await klien.get("/admin/keluar")
    assert r.status_code == 405
    assert await _masih_masuk(klien)


async def test_body_terlalu_besar_di_post_admin_ditolak(klien):
    token = await _siap_csrf(klien)
    r = await klien.post("/admin/keluar", data={"csrf": token, "isi": "x" * 70_000})
    assert r.status_code == 413
    assert await _masih_masuk(klien)


# ------------------------------------------------------------------ CSRF (formulir login)


async def test_login_tanpa_token_atau_cookie_pra_ditolak(klien):
    r = await klien.post("/admin/masuk", data={"username": "budi", "password": PASSWORD})
    assert r.status_code == 403 and "kedaluwarsa" in r.text
    assert (await klien.get("/admin")).status_code == 303


async def test_login_token_salah_ditolak_walau_password_benar(klien):
    await klien.get("/admin/masuk")
    r = await klien.post(
        "/admin/masuk", data={"csrf": "salah", "username": "budi", "password": PASSWORD}
    )
    assert r.status_code == 403
    assert not any(c.name == COOKIE for c in klien.cookies.jar)
    assert (await klien.get("/admin")).status_code == 303


async def test_login_token_dari_peramban_lain_ditolak(klien):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://uji"
    ) as lain:
        token_lain = csrf_dari((await lain.get("/admin/masuk")).text)
    await klien.get("/admin/masuk")  # nonce klien ini berbeda dari milik `lain`
    r = await klien.post(
        "/admin/masuk", data={"csrf": token_lain, "username": "budi", "password": PASSWORD}
    )
    assert r.status_code == 403


async def test_login_dari_origin_asing_ditolak(klien):
    r = await kirim_masuk(klien, Origin="https://jahat.example")
    assert r.status_code == 403
    assert (await klien.get("/admin")).status_code == 303


async def test_login_token_dipakai_ulang_tetap_sah_selama_nonce_berlaku(klien):
    # Token pra-login tidak sekali-pakai (pengguna bisa salah ketik lalu kirim ulang).
    await klien.get("/admin/masuk")
    gagal = await klien.post("/admin/masuk", data={"csrf": "x", "username": "a", "password": "b"})
    token = csrf_dari(gagal.text)  # halaman 403 memuat token yang sah untuk nonce yang sama
    r = await klien.post(
        "/admin/masuk", data={"csrf": token, "username": "budi", "password": PASSWORD}
    )
    assert r.status_code == 303


# ------------------------------------------------------------------ fitur mati tanpa kunci


@pytest.mark.parametrize("nilai", [None, "", "a" * 31])
async def test_tanpa_kunci_semua_admin_mati_404(klien, monkeypatch, caplog, nilai):
    caplog.set_level(logging.WARNING, logger="app.routes.admin")
    if nilai is None:
        monkeypatch.delenv(layanan.NAMA_ENV_KUNCI)
    else:
        monkeypatch.setenv(layanan.NAMA_ENV_KUNCI, nilai)
    jawaban = [
        await klien.get("/admin"),
        await klien.get("/admin/masuk"),
        await klien.post("/admin/masuk", data={"username": "budi", "password": PASSWORD}),
        await klien.post("/admin/keluar"),
        await klien.get("/admin/masuk", headers={"HX-Request": "true"}),
    ]
    assert [r.status_code for r in jawaban] == [404] * 5
    assert not any("set-cookie" in r.headers for r in jawaban)
    assert all("Halaman tidak ditemukan" in r.text for r in jawaban[:4])
    pesan = [r.getMessage() for r in caplog.records if "Fitur Admin mati" in r.getMessage()]
    assert len(pesan) == 1 and layanan.NAMA_ENV_KUNCI in pesan[0]  # dicatat sekali saja
    assert ("terlalu pendek" if nilai else "belum diatur") in pesan[0]
    if nilai:
        assert nilai not in pesan[0]


async def test_cookie_lama_tidak_berlaku_jika_kunci_dihapus_lalu_diganti(klien, monkeypatch):
    await masuk_sebagai(klien)
    cookie = klien.cookies.get(COOKIE, path="/admin")
    monkeypatch.setenv(layanan.NAMA_ENV_KUNCI, "y" * 40)  # rotasi rahasia
    assert tanpa_sesi(await buka(klien, cookie))


# ------------------------------------------------------------------ header


@pytest.mark.parametrize(
    ("metode", "path"),
    [
        ("GET", "/admin"),
        ("GET", "/admin/masuk"),
        ("GET", "/admin/tidak-ada"),
        ("POST", "/admin/keluar"),
    ],
)
async def test_semua_respons_admin_no_store_noindex(klien, metode, path):
    for r in (
        await klien.request(metode, path),
        await klien.request(metode, path, headers={"HX-Request": "true"}),
    ):
        assert r.headers["cache-control"] == "no-store", (path, r.status_code)
        assert r.headers["x-robots-tag"] == "noindex"
        # `same-origin`, bukan `no-referrer`: lihat test_login_meniru_peramban di bawah.
        assert r.headers["referrer-policy"] == "same-origin"
        assert r.headers["content-security-policy"] == CSP
        assert "unsafe-inline" not in r.headers["content-security-policy"]


def _origin_peramban(kebijakan: str, asal_halaman: str) -> dict[str, str]:
    """Header asal yang dikirim peramban pada POST formulir same-origin untuk kebijakan tertentu.

    Chromium: `no-referrer` -> `Origin: null` dan tanpa Referer; kebijakan yang masih
    mengirim asal sendiri (`same-origin`, `strict-origin-when-cross-origin`, ...) ->
    `Origin` dan `Referer` asal sendiri.
    """
    if kebijakan == "no-referrer":
        return {"Origin": "null"}
    return {"Origin": asal_halaman, "Referer": f"{asal_halaman}/admin/masuk"}


async def test_login_meniru_peramban_dengan_origin_dan_referer_sah(klien):
    # Klien uji biasanya tidak mengirim Origin/Referer, jadi cek asal tak pernah teruji dan bug
    # `Referrer-Policy: no-referrer` (peramban mengirim `Origin: null`, login 403) lolos. Di sini
    # header yang dikirim peramban diturunkan dari Referrer-Policy yang benar-benar disajikan
    # halaman login.
    halaman = await klien.get("/admin/masuk")
    kebijakan = halaman.headers["referrer-policy"]
    assert kebijakan != "no-referrer"
    header = _origin_peramban(kebijakan, "http://uji")
    assert header["Origin"] == "http://uji" and header["Referer"].startswith("http://uji/")
    r = await klien.post(
        "/admin/masuk",
        data={"csrf": csrf_dari(halaman.text), "username": "budi", "password": PASSWORD},
        headers=header,
    )
    assert r.status_code == 303 and r.headers["location"] == "/admin"
    assert (await klien.get("/admin")).status_code == 200


async def test_origin_null_tetap_ditolak_di_login(klien):
    # `asal_sama` tidak dilonggarkan: `Origin: null` (iframe bersandbox, data:, atau
    # `no-referrer`) ditolak walau token dan password benar.
    r = await kirim_masuk(klien, Origin="null")
    assert r.status_code == 403
    assert (await klien.get("/admin")).status_code == 303


async def test_halaman_admin_tidak_no_referrer(klien):
    # `no-referrer` membuat peramban mengirim `Origin: null` pada POST formulir, yang ditolak
    # ``asal_sama``: login Admin dari peramban mustahil. Semua halaman admin, termasuk galat,
    # harus memakai kebijakan yang tetap mengirim asal sendiri.
    await masuk_sebagai(klien)
    for path in ("/admin", "/admin/masuk", "/admin/tidak-ada"):
        r = await klien.get(path)
        assert r.headers["referrer-policy"] == "same-origin", path


async def test_header_juga_ada_saat_halaman_masuk_dan_beranda(klien):
    await masuk_sebagai(klien)
    for path in ("/admin", "/admin/masuk"):
        r = await klien.get(path)
        assert r.headers["cache-control"] == "no-store" and r.headers["x-robots-tag"] == "noindex"
        assert 'name="robots" content="noindex, nofollow"' in r.text


async def test_header_juga_ada_saat_fitur_mati(klien, monkeypatch):
    monkeypatch.delenv(layanan.NAMA_ENV_KUNCI)
    r = await klien.get("/admin")
    assert r.status_code == 404 and r.headers["cache-control"] == "no-store"


# ------------------------------------------------------------------ pola default-tolak


async def test_router_admin_baru_otomatis_butuh_sesi_dan_csrf(db, monkeypatch):
    monkeypatch.setenv(layanan.NAMA_ENV_KUNCI, KUNCI)
    mini = FastAPI()
    router = rute.buat_router_admin()

    @router.get("/contoh")
    async def baca(request: Request, admin: rute.AdminSaatIni):
        return PlainTextResponse(f"halo {admin.username}")

    @router.post("/contoh")
    async def tulis(request: Request, admin: rute.AdminSaatIni, form: rute.FormAdmin):
        return PlainTextResponse(f"ubah {form.get('nilai')}")

    mini.include_router(router)

    async def sesi_uji():
        yield db

    mini.dependency_overrides[ambil_sesi] = sesi_uji
    cookie = layanan.buat_cookie_sesi(KUNCI.encode(), 1, HASH)
    token = layanan.token_csrf_sesi(KUNCI.encode(), cookie)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=mini), base_url="http://uji"
    ) as c:
        sah = {"Cookie": f"{COOKIE}={cookie}"}
        assert tanpa_sesi(await c.get("/admin/contoh"))
        assert tanpa_sesi(await c.post("/admin/contoh", data={"nilai": "1"}))
        assert (await c.get("/admin/contoh", headers=sah)).text == "halo budi"
        assert (await c.post("/admin/contoh", data={"nilai": "1"}, headers=sah)).status_code == 403
        r = await c.post("/admin/contoh", data={"nilai": "1", "csrf": token}, headers=sah)
        assert r.status_code == 200 and r.text == "ubah 1"
        asing = {**sah, "Origin": "https://jahat.example"}
        assert (
            await c.post("/admin/contoh", data={"nilai": "1", "csrf": token}, headers=asing)
        ).status_code == 403


# ------------------------------------------------------------------ templat


def test_templat_admin_tanpa_skrip_gaya_inline_dan_ikon_ada():
    berkas = sorted((ROOT / "app" / "templates" / "admin").glob("*.html"))
    assert len(berkas) >= 5
    sprite = (ROOT / "app" / "static" / "ikon.svg").read_text(encoding="utf-8")
    ada = set(re.findall(r'<symbol id="([a-z-]+)"', sprite))
    for f in berkas:
        isi = f.read_text(encoding="utf-8")
        assert not re.search(r"<script", isi), f
        assert " style=" not in isi and "<style" not in isi, f
        assert not re.search(r"\son[a-z]+=", isi), f
        assert "|safe" not in isi, f
        assert set(re.findall(r"ikon\.svg#([a-z-]+)", isi)) <= ada, f


# ------------------------------------------------------------------ inventaris default-tolak
#
# FastAPI baru tidak lagi meratakan router yang di-include ke ``app.routes`` (``_IncludedRouter``
# lazy), jadi dependensi tidak bisa dibaca dari daftar route. Inventaris memakai perilaku:
# path ``/admin*`` dikumpulkan dari skema OpenAPI (route FastAPI) dan dari ``app.routes``
# (Route/Mount biasa), lalu tiap path dipukul tanpa sesi (harus 303 ke login) dan, untuk metode
# tak aman, dengan sesi sah tanpa token CSRF (harus 403). Route yang disembunyikan dari skema
# (``include_in_schema=False``) di dalam router FastAPI tidak terjangkau; cakupan itu
# keterbatasan yang diterima.

METODE_AMAN = {"GET", "HEAD", "OPTIONS"}


def jalur_admin(aplikasi: FastAPI) -> list[tuple[str, str]]:
    def admin(path: str) -> bool:
        return path == "/admin" or path.startswith("/admin/")

    def isi_parameter(path: str) -> str:
        return re.sub(r"\{[^}]+\}", "1", path)

    hasil: set[tuple[str, str]] = set()
    for path, operasi in aplikasi.openapi()["paths"].items():
        if admin(path):
            hasil |= {(m.upper(), isi_parameter(path)) for m in operasi}
    for r in aplikasi.routes:
        path = getattr(r, "path", None)
        if path and admin(path):
            metode = getattr(r, "methods", None) or {"GET"}
            hasil |= {(m, isi_parameter(path)) for m in metode if m != "HEAD"}
    return sorted(hasil)


async def rute_admin_tak_terlindungi(aplikasi: FastAPI, db: SesiPalsu) -> list[str]:
    async def sesi_uji():
        yield db

    aplikasi.dependency_overrides[ambil_sesi] = sesi_uji
    cookie = {"Cookie": f"{COOKIE}={layanan.buat_cookie_sesi(KUNCI.encode(), 1, HASH)}"}
    buruk: list[str] = []
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=aplikasi), base_url="http://uji"
        ) as c:
            for metode, path in jalur_admin(aplikasi):
                if path == "/admin/masuk":
                    continue
                r = await c.request(metode, path)
                if not (r.status_code == 303 and r.headers.get("location") == "/admin/masuk"):
                    buruk.append(f"{metode} {path}: tanpa sesi -> {r.status_code}")
                if metode not in METODE_AMAN:
                    r = await c.request(metode, path, headers=cookie)
                    if r.status_code != 403:
                        buruk.append(f"{metode} {path}: tanpa token CSRF -> {r.status_code}")
    finally:
        aplikasi.dependency_overrides.pop(ambil_sesi, None)
    return buruk


async def test_semua_route_admin_nyata_terlindungi_kecuali_masuk(klien, db):
    jalur = jalur_admin(app)
    assert {("GET", "/admin"), ("POST", "/admin/keluar")} <= set(jalur)
    assert await rute_admin_tak_terlindungi(app, db) == []


def test_masuk_satu_satunya_route_admin_publik():
    publik = {(m, p) for m, p in jalur_admin(app) if p == "/admin/masuk"}
    assert publik == {("GET", "/admin/masuk"), ("POST", "/admin/masuk")}


async def test_inventaris_menangkap_route_admin_yang_lupa_dilindungi(db, monkeypatch):
    monkeypatch.setenv(layanan.NAMA_ENV_KUNCI, KUNCI)
    mini = FastAPI()
    biasa = APIRouter(prefix="/admin")  # lupa buat_router_admin

    @biasa.get("/bocor")
    async def bocor():
        return "x"

    setengah = APIRouter(prefix="/admin", route_class=rute.RuteAdmin)

    @setengah.post("/setengah", dependencies=[Depends(rute.wajib_admin)])  # tanpa CSRF
    async def tanpa_csrf():
        return "x"

    aman = rute.buat_router_admin()

    @aman.get("/aman")
    async def ok():
        return "x"

    @aman.post("/aman")
    async def ok_tulis():
        return "x"

    for r in (biasa, setengah, aman):
        mini.include_router(r)

    async def starlette(request):
        return PlainTextResponse("x")

    mini.add_route("/admin/starlette", starlette)
    buruk = await rute_admin_tak_terlindungi(mini, db)
    assert sorted(b.split(":")[0] for b in buruk) == [
        "GET /admin/bocor",
        "GET /admin/starlette",
        "POST /admin/setengah",
    ]


@pytest.mark.parametrize(
    "header", [{"Origin": "http://["}, {"Referer": "http://["}, {"Origin": "http://[::1"}]
)
async def test_login_dengan_origin_atau_referer_cacat_ditolak_403_bukan_500(klien, header):
    r = await kirim_masuk(klien, **header)
    assert r.status_code == 403
    assert "set-cookie" not in r.headers or COOKIE not in r.headers["set-cookie"]


async def test_base_url_publik_cacat_dianggap_tidak_ada_bukan_galat(klien, monkeypatch):
    monkeypatch.setenv("BASE_URL_PUBLIK", "http://[")
    r = await kirim_masuk(klien, Origin="http://uji")
    assert r.status_code == 303  # host sendiri tetap sah
    r = await kirim_masuk(klien, Origin="https://jahat.example")
    assert r.status_code == 403
