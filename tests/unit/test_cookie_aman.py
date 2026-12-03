"""Flag Secure cookie: skema https, COOKIE_SECURE=1, atau LINGKUNGAN=produksi.

Uvicorn di belakang Caddy hanya melihat http, jadi di produksi skema saja tidak cukup.
Berlaku untuk cookie sesi umum (`cekdulu_sesi`) dan cookie Admin.
"""

from __future__ import annotations

import pytest
from fastapi import Response
from starlette.requests import Request

from app.routes import admin as rute_admin
from app.routes import halaman


def _request(skema: str = "http") -> Request:
    return Request(
        {
            "type": "http",
            "scheme": skema,
            "method": "GET",
            "path": "/",
            "headers": [],
            "query_string": b"",
            "server": ("uji", 80),
        }
    )


@pytest.fixture(autouse=True)
def _bersih(monkeypatch):
    monkeypatch.delenv("COOKIE_SECURE", raising=False)
    monkeypatch.delenv("LINGKUNGAN", raising=False)


@pytest.mark.parametrize(
    ("skema", "env", "harapan"),
    [
        ("http", {}, False),
        ("https", {}, True),
        ("http", {"COOKIE_SECURE": "1"}, True),
        ("http", {"COOKIE_SECURE": "0"}, False),
        ("http", {"LINGKUNGAN": "produksi"}, True),
        ("http", {"LINGKUNGAN": "Produksi"}, True),
        ("http", {"LINGKUNGAN": "pengembangan"}, False),
        ("http", {"LINGKUNGAN": ""}, False),
    ],
)
def test_cookie_aman(monkeypatch, skema, env, harapan):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert halaman._cookie_aman(_request(skema)) is harapan


def test_cookie_sesi_umum_dan_admin_secure_di_produksi(monkeypatch):
    monkeypatch.setenv("LINGKUNGAN", "produksi")
    req = _request("http")
    umum = Response()
    halaman._pasang_cookie(umum, req, "T" * 22)
    admin = Response()
    rute_admin._pasang_cookie(admin, req, rute_admin.NAMA_COOKIE_SESI, "nilai", 60)
    rute_admin._hapus_cookie_sesi(admin, req)
    for respons in (umum, admin):
        for baris in respons.headers.getlist("set-cookie"):
            assert "secure" in baris.lower() and "httponly" in baris.lower(), baris


def test_cookie_tanpa_secure_di_pengembangan_http():
    umum = Response()
    halaman._pasang_cookie(umum, _request("http"), "T" * 22)
    assert "secure" not in umum.headers["set-cookie"].lower()
