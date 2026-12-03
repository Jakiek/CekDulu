"""Header keamanan, rate limit, dan penyamaran token di access log."""

from __future__ import annotations

import logging

import httpx
import pytest
from fastapi import FastAPI

from app.keamanan_http import (
    ATURAN_LAJU,
    CSP,
    AturanLaju,
    PembatasLaju,
    SamarkanTokenLog,
    pasang_keamanan,
    samarkan_token,
)


def buat_app(pembatas: PembatasLaju | None = None) -> FastAPI:
    app = FastAPI()

    @app.get("/")
    async def beranda():
        return {"ok": True}

    @app.post("/cek")
    async def cek():
        return {"ok": True}

    @app.post("/bagikan")
    async def bagikan():
        return {"ok": True}

    @app.get("/h/{token}")
    async def bersama(token: str):
        return {"ok": True}

    pasang_keamanan(app, pembatas)
    return app


def klien(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://uji")


@pytest.mark.parametrize("path", ["/", "/tidak-ada"])
async def test_header_ada_di_semua_respons(path):
    async with klien(buat_app()) as c:
        r = await c.get(path)
    assert r.headers["content-security-policy"] == CSP
    assert "script-src 'self'" in CSP and "frame-ancestors 'none'" in CSP
    assert "form-action 'self'" in CSP and "base-uri 'self'" in CSP
    assert "unsafe-inline" not in CSP
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "camera=()" in r.headers["permissions-policy"]


async def test_halaman_bersama_tanpa_referrer_dan_tanpa_cache():
    async with klien(buat_app()) as c:
        r = await c.get("/h/abc")
    assert r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-robots-tag"] == "noindex"


def pembatas_kecil() -> PembatasLaju:
    return PembatasLaju((AturanLaju("cek", ("POST",), "/cek", False, maks=3, jendela_detik=60),))


async def test_rate_limit_429_setelah_batas_dengan_halaman_ramah():
    async with klien(buat_app(pembatas_kecil())) as c:
        kode = [(await c.post("/cek")).status_code for _ in range(3)]
        r = await c.post("/cek")
        lain = await c.get("/")
    assert kode == [200, 200, 200]
    assert r.status_code == 429
    assert int(r.headers["retry-after"]) >= 1
    assert "text/html" in r.headers["content-type"]
    assert "Terlalu banyak permintaan" in r.text
    assert r.headers["content-security-policy"] == CSP
    assert lain.status_code == 200  # aturan hanya untuk POST /cek


async def test_rate_limit_balasan_htmx_berupa_partial():
    async with klien(buat_app(pembatas_kecil())) as c:
        for _ in range(3):
            await c.post("/cek")
        r = await c.post("/cek", headers={"HX-Request": "true"})
    assert r.status_code == 429
    assert "<html" not in r.text
    assert "terlalu sering" in r.text


async def test_rate_limit_nonaktif_jika_pembatas_none():
    async with klien(buat_app(None)) as c:
        kode = {(await c.post("/cek")).status_code for _ in range(30)}
    assert kode == {200}


def test_aturan_bawaan_sesuai_brief():
    ringkas = {(a.nama, a.metode, a.maks, a.jendela_detik) for a in ATURAN_LAJU}
    assert ringkas == {
        ("cek", ("POST",), 10, 60),
        ("cek_qr", ("POST",), 10, 60),
        ("bagikan", ("POST",), 20, 3600),
        ("buka_bersama", ("GET", "HEAD"), 60, 60),
        ("masuk_admin", ("POST",), 5, 15 * 60),
        ("laporan", ("POST",), 5, 3600),
    }


@pytest.mark.parametrize(
    ("path", "ketat"),
    [
        ("/admin", True),
        ("/admin/masuk", True),
        ("/admin/moderasi/3", True),
        ("/administrasi", False),
        ("/adminx", False),
        ("/", False),
    ],
)
def test_header_ketat_hanya_untuk_admin_dan_bersama(path, ketat):
    from fastapi import Response

    from app.keamanan_http import pasang_header

    r = Response()
    pasang_header(path, r)
    assert (r.headers.get("cache-control") == "no-store") is ketat
    assert (r.headers.get("x-robots-tag") == "noindex") is ketat
    assert (r.headers["referrer-policy"] != "strict-origin-when-cross-origin") is ketat
    assert r.headers["content-security-policy"] == CSP


@pytest.mark.parametrize(
    ("path", "kebijakan"),
    [
        ("/admin", "same-origin"),
        ("/admin/masuk", "same-origin"),
        ("/admin/moderasi/3", "same-origin"),
        ("/h/abc123", "no-referrer"),
        ("/", "strict-origin-when-cross-origin"),
    ],
)
def test_referrer_policy_per_jalur(path, kebijakan):
    # Admin TIDAK boleh `no-referrer`: peramban lalu mengirim `Origin: null` pada POST
    # formulir, yang ditolak ``asal_sama``, sehingga login Admin mustahil (bug P1).
    # `/h/*` tidak punya formulir POST, jadi tetap `no-referrer`.
    from fastapi import Response

    from app.keamanan_http import pasang_header

    r = Response()
    pasang_header(path, r)
    assert r.headers["referrer-policy"] == kebijakan


def test_jendela_geser_dan_ip_terpisah():
    waktu = [0.0]
    aturan = AturanLaju("cek", ("POST",), "/cek", False, maks=2, jendela_detik=60)
    p = PembatasLaju((aturan,), jam=lambda: waktu[0])
    assert p.periksa(aturan, "1.1.1.1") == 0
    waktu[0] = 10
    assert p.periksa(aturan, "1.1.1.1") == 0
    assert p.periksa(aturan, "1.1.1.1") > 0
    assert p.periksa(aturan, "2.2.2.2") == 0  # IP lain tidak terpengaruh
    waktu[0] = 61  # permintaan pertama (t=0) keluar dari jendela
    assert p.periksa(aturan, "1.1.1.1") == 0
    assert p.periksa(aturan, "1.1.1.1") > 0


def test_get_h_dibatasi_dengan_awalan():
    p = PembatasLaju()
    assert p.aturan_untuk("GET", "/h/token-apa-saja").nama == "buka_bersama"
    assert p.aturan_untuk("HEAD", "/h/x").nama == "buka_bersama"
    assert p.aturan_untuk("POST", "/h/x") is None
    assert p.aturan_untuk("GET", "/cek") is None


def test_filter_log_menyamarkan_token():
    token = "AbCdEfGhIjKlMnOpQrStUv"  # noqa: S105
    assert samarkan_token(f"GET /h/{token} HTTP/1.1") == "GET /h/[disembunyikan] HTTP/1.1"
    assert samarkan_token(f"/h/{token}?x=1") == "/h/[disembunyikan]?x=1"
    assert samarkan_token("/healthz") == "/healthz"
    rec = logging.LogRecord(
        "uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
        ("1.2.3.4:5", "GET", f"/h/{token}", "1.1", 200), None,
    )  # fmt: skip
    assert SamarkanTokenLog().filter(rec)
    assert token not in rec.getMessage()
    assert "/h/[disembunyikan]" in rec.getMessage()


def test_filter_terpasang_di_logger_uvicorn_access():
    buat_app()
    log = logging.getLogger("uvicorn.access")
    assert sum(isinstance(f, SamarkanTokenLog) for f in log.filters) == 1
    buat_app()  # idempoten
    assert sum(isinstance(f, SamarkanTokenLog) for f in log.filters) == 1
