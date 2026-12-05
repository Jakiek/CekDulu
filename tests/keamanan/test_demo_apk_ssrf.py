"""Tautan demo APK tidak menambah pengecualian SSRF (rancangan §5 "Keamanan wajib").

Aturan proyek: semua request keluar lewat pelindung yang sama. Route demo hanya lolos karena host
publik aplikasi resolve ke IP publik. Alamat lokal/privat dengan path yang sama tetap ditolak
sebelum satu request pun sampai ke transport.
"""

from __future__ import annotations

import inspect

import httpx
import pytest
from fastapi import FastAPI

from app.main import pasang_rute_demo
from app.services import jaringan_aman, rantai
from app.services.analisis_tautan import analisis_tautan
from app.services.jaringan_aman import buat_klien
from app.services.rantai import ikuti_rantai
from tests.unit.test_demo_apk import IP_PUBLIK_VM, TransportUji
from tests.unit.test_info_jaringan import ResolverDnsPalsu

URL_LOKAL = [
    "http://localhost/demo/undangan",
    "http://localhost/demo/undangan.apk",
    "https://127.0.0.1/demo/undangan.apk",
    "https://127.0.0.1/demo/undangan",
    "http://127.1/demo/undangan.apk",
    "https://[::1]/demo/undangan.apk",
    "https://[::ffff:127.0.0.1]/demo/undangan.apk",
    "http://10.0.0.5/demo/undangan.apk",
    "http://172.16.0.9/demo/undangan",
    "http://192.168.1.10/demo/undangan.apk",
    "http://169.254.169.254/demo/undangan.apk",
    "http://169.254.169.254/demo/undangan",
    "http://168.63.129.16/demo/undangan.apk",
    "http://2130706433/demo/undangan.apk",
    "http://0x7f.0.0.1/demo/undangan.apk",
    "http://[fe80::1]/demo/undangan.apk",
    "http://0.0.0.0/demo/undangan.apk",
    # Port tak lazim di host publik: sama saja ditolak.
    "https://reguler-kelompok-27-cd.japanwest.cloudapp.azure.com:8000/demo/undangan",
]


class ResolverLokal:
    """DNS yang menjawab alamat lokal untuk nama publik (rebinding ke IP privat)."""

    def __init__(self, jawaban: list[str]) -> None:
        self.jawaban = jawaban
        self.panggilan: list[str] = []

    async def __call__(self, host: str) -> list[str]:
        self.panggilan.append(host)
        if host == "localhost":
            return ["127.0.0.1"]
        return self.jawaban


def aplikasi_demo(monkeypatch: pytest.MonkeyPatch) -> FastAPI:
    monkeypatch.setenv("DEMO_MODE", "1")
    app = FastAPI()
    pasang_rute_demo(app)
    return app


@pytest.mark.parametrize("url", URL_LOKAL)
async def test_alamat_lokal_dengan_path_demo_ditolak_sebelum_request(monkeypatch, url) -> None:
    transport = TransportUji(aplikasi_demo(monkeypatch))
    async with buat_klien(ResolverLokal(["127.0.0.1"]), transport) as klien:
        hasil = await ikuti_rantai(url, klien)
    assert hasil.ditolak
    assert hasil.lompatan == []
    assert transport.dipanggil == []  # tidak ada request yang sampai ke aplikasi


@pytest.mark.parametrize(
    "jawaban",
    [["127.0.0.1"], ["10.1.2.3"], ["169.254.169.254"], ["::1"], [IP_PUBLIK_VM, "192.168.0.7"]],
)
async def test_nama_publik_yang_resolve_ke_ip_lokal_ditolak(monkeypatch, jawaban) -> None:
    transport = TransportUji(aplikasi_demo(monkeypatch))
    resolver = ResolverLokal(jawaban)
    async with buat_klien(resolver, transport) as klien:
        hasil = await ikuti_rantai("https://undangan.contoh.id/demo/undangan", klien)
    assert hasil.ditolak == "Alamat mengarah ke jaringan internal"
    assert transport.dipanggil == []


async def test_analisis_tautan_lokal_tidak_menyentuh_aplikasi(monkeypatch) -> None:
    transport = TransportUji(aplikasi_demo(monkeypatch))
    resolver = ResolverLokal(["127.0.0.1"])
    async with buat_klien(resolver, transport) as klien:
        hasil = await analisis_tautan(
            "http://127.0.0.1/demo/undangan",
            klien,
            resolver=ResolverDnsPalsu({"A": ["127.0.0.1"]}),
            resolver_ip=resolver,
        )
    assert hasil.rantai.ditolak
    assert transport.dipanggil == []


async def test_redirect_dari_host_publik_ke_alamat_lokal_ditolak() -> None:
    """Rantai penipu: host publik mengalihkan ke /demo/undangan.apk di alamat dalam."""

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["Host"] == "jahat.contoh.id", "request ke tujuan lokal lolos"
        return httpx.Response(302, headers={"Location": "http://169.254.169.254/demo/undangan.apk"})

    class ResolverPublik:
        async def __call__(self, host: str) -> list[str]:
            return ["169.254.169.254"] if host == "169.254.169.254" else [IP_PUBLIK_VM]

    async with buat_klien(ResolverPublik(), httpx.MockTransport(handler)) as klien:
        hasil = await ikuti_rantai("https://jahat.contoh.id/x", klien)
    assert hasil.ditolak
    assert [lompat.status for lompat in hasil.lompatan] == [302]


def test_pelindung_ssrf_dan_rantai_tidak_mengenal_path_demo() -> None:
    """Tidak ada pengecualian untuk /demo atau host aplikasi di kode jalur request keluar."""
    for modul in (jaringan_aman, rantai):
        teks = inspect.getsource(modul).lower()
        assert "demo" not in teks, modul.__name__
        assert "undangan" not in teks, modul.__name__
    assert jaringan_aman.PORT_DIIZINKAN == frozenset({80, 443})
