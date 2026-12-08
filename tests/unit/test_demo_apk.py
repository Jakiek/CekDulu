"""Tautan demo APK (rancangan §12 "Persiapan H-1"): hanya aktif dengan DEMO_MODE=1.

Dua hal yang dijaga: (1) di luar demo kedua path 404 karena route tidak terdaftar, dan (2) saat
demo, analisis tautan sungguhan (``analisis_tautan`` + ``buat_klien``) mengikuti redirect lalu
mendeteksi APK dari header, tanpa pengecualian apa pun di pelindung SSRF. Tanpa jaringan nyata:
klien memakai ``httpx.ASGITransport`` ke aplikasi uji.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import yaml
from fastapi import FastAPI

from app.config import demo_aktif
from app.keamanan_http import CSP, pasang_keamanan
from app.main import pasang_rute_demo
from app.services.analisis_tautan import analisis_pesan_tautan, analisis_tautan
from app.services.apk import MIME_APK, PESAN_APK, deteksi_apk
from app.services.jaringan_aman import buat_klien
from tests.unit.test_info_jaringan import ResolverDnsPalsu, SambungPalsu, sertifikat

AKAR = Path(__file__).resolve().parents[2]
HOST_DEMO = "reguler-kelompok-27-cd.japanwest.cloudapp.azure.com"
IP_PUBLIK_VM = "20.78.149.106"  # IP publik VM demo; publik, jadi lolos pelindung SSRF
IP_PUBLIK_LAIN = "93.184.216.34"
URL_PENGALIHAN = f"https://{HOST_DEMO}/demo/undangan"
PATH_DEMO = ("/demo/undangan", "/demo/undangan.apk")


def buat_app(monkeypatch: pytest.MonkeyPatch, demo: str | None) -> FastAPI:
    if demo is None:
        monkeypatch.delenv("DEMO_MODE", raising=False)
    else:
        monkeypatch.setenv("DEMO_MODE", demo)
    app = FastAPI()
    pasang_rute_demo(app)
    pasang_keamanan(app, None)
    return app


def klien_asgi(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://uji", follow_redirects=False
    )


# ---------------------------------------------------------------- mati bila bukan "1"


@pytest.mark.parametrize("nilai", [None, "", "0", "true", "yes", "2", " 0 ", "on"])
@pytest.mark.parametrize("metode", ["GET", "HEAD"])
@pytest.mark.parametrize("path", PATH_DEMO)
async def test_tanpa_demo_mode_kedua_path_404(monkeypatch, nilai, metode, path) -> None:
    app = buat_app(monkeypatch, nilai)
    assert not demo_aktif()
    async with klien_asgi(app) as c:
        r = await c.request(metode, path)
    assert r.status_code == 404
    assert "content-disposition" not in r.headers


def test_demo_aktif_hanya_untuk_nilai_1(monkeypatch) -> None:
    monkeypatch.setenv("DEMO_MODE", "1")
    assert demo_aktif()
    for nilai in ("", "0", "true", "11", " 1 ", "1 "):
        monkeypatch.setenv("DEMO_MODE", nilai)
        assert not demo_aktif()
    monkeypatch.delenv("DEMO_MODE")
    assert not demo_aktif()


_KODE_PERIKSA_APLIKASI_ASLI = """
import asyncio, json
import httpx
from app.main import app

async def main():
    hasil = {}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://uji"
    ) as c:
        for metode in ("GET", "HEAD"):
            for path in ("/demo/undangan", "/demo/undangan.apk"):
                r = await c.request(metode, path)
                hasil[metode + " " + path] = r.status_code
    print(json.dumps(hasil))

asyncio.run(main())
"""


@pytest.mark.parametrize(
    ("nilai", "status"),
    [(None, (404, 404)), ("0", (404, 404)), ("1", (302, 200))],
    ids=["tanpa-env", "DEMO_MODE=0", "DEMO_MODE=1"],
)
def test_aplikasi_asli_saat_startup_hanya_aktif_dengan_demo_mode_1(nilai, status) -> None:
    """Proses baru mengimpor ``app.main`` (rakitan produksi) dengan env yang berbeda-beda."""
    env = {k: v for k, v in os.environ.items() if k != "DEMO_MODE"}
    if nilai is not None:
        env["DEMO_MODE"] = nilai
    hasil = subprocess.run(  # noqa: S603  # perintah tetap, tanpa masukan pengguna
        [sys.executable, "-c", _KODE_PERIKSA_APLIKASI_ASLI],
        cwd=AKAR,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    diterima = json.loads(hasil.stdout.strip().splitlines()[-1])
    harapan = {}
    for metode in ("GET", "HEAD"):
        harapan[f"{metode} /demo/undangan"] = status[0]
        harapan[f"{metode} /demo/undangan.apk"] = status[1]
    assert diterima == harapan


# ---------------------------------------------------------------- aktif


@pytest.mark.parametrize("metode", ["GET", "HEAD"])
async def test_undangan_302_ke_apk_relatif_tanpa_isi(monkeypatch, metode) -> None:
    app = buat_app(monkeypatch, "1")
    async with klien_asgi(app) as c:
        r = await c.request(metode, "/demo/undangan")
    assert r.status_code == 302
    assert r.headers["location"] == "/demo/undangan.apk"
    assert r.content == b""
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-robots-tag"] == "noindex"
    assert r.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("metode", ["GET", "HEAD"])
async def test_apk_200_header_persis_isi_kosong(monkeypatch, metode) -> None:
    app = buat_app(monkeypatch, "1")
    async with klien_asgi(app) as c:
        r = await c.request(metode, "/demo/undangan.apk")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/vnd.android.package-archive"
    assert r.headers["content-disposition"] == 'attachment; filename="undangan.apk"'
    assert r.headers["content-length"] == "0"
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-robots-tag"] == "noindex"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.content == b""


async def test_middleware_keamanan_tetap_berlaku_di_route_demo(monkeypatch) -> None:
    app = buat_app(monkeypatch, "1")
    async with klien_asgi(app) as c:
        r = await c.get("/demo/undangan.apk")
    assert r.headers["content-security-policy"] == CSP
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["cache-control"] == "no-store"  # tidak ditimpa oleh pasang_header


@pytest.mark.parametrize("path", PATH_DEMO)
@pytest.mark.parametrize("metode", ["POST", "PUT", "DELETE"])
async def test_metode_selain_get_head_ditolak(monkeypatch, path, metode) -> None:
    app = buat_app(monkeypatch, "1")
    async with klien_asgi(app) as c:
        r = await c.request(metode, path)
    assert r.status_code == 405


async def test_detektor_apk_mengenali_respons_route(monkeypatch) -> None:
    app = buat_app(monkeypatch, "1")
    async with klien_asgi(app) as c:
        r = await c.get("/demo/undangan.apk")
    terdeteksi, alasan = deteksi_apk(str(r.url), dict(r.headers))
    assert terdeteksi
    assert r.headers["content-type"] == MIME_APK
    assert any("Content-Type" in a for a in alasan)  # dari header saja, bukan hanya dari path
    # Header saja sudah cukup: tanpa petunjuk dari URL akhir pun tetap terdeteksi.
    assert deteksi_apk("https://contoh.id/halaman", dict(r.headers))[0]


# ---------------------------------------------------------------- analisis tautan end-to-end


def _rdap_tua() -> httpx.Response:
    waktu = datetime.now(UTC) - timedelta(days=3650)
    data = {"events": [{"eventAction": "registration", "eventDate": waktu.isoformat()}]}
    return httpx.Response(200, json=data)


class TransportUji(httpx.AsyncBaseTransport):
    """Transport di bawah ``TransportAman``: RDAP palsu, sisanya ke aplikasi uji lewat ASGI."""

    def __init__(self, app: FastAPI, *, tolak_head: bool = False) -> None:
        self._asgi = httpx.ASGITransport(app=app)
        self._tolak_head = tolak_head
        self.dipanggil: list[tuple[str, str, str]] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        host = request.headers["Host"]
        self.dipanggil.append((request.method, host, request.url.path))
        if host == "rdap.org":
            return _rdap_tua()
        if self._tolak_head and request.method == "HEAD":
            return httpx.Response(405)
        return await self._asgi.handle_async_request(request)


class ResolverIp:
    def __init__(self, peta: dict[str, list[str]]) -> None:
        self.peta = peta

    async def __call__(self, host: str) -> list[str]:
        return self.peta.get(host, [IP_PUBLIK_LAIN])  # mis. rdap.org


@pytest.mark.parametrize("tolak_head", [False, True], ids=["HEAD", "GET-setelah-HEAD-ditolak"])
async def test_analisis_tautan_demo_mengikuti_redirect_lalu_deteksi_apk(
    monkeypatch, tolak_head
) -> None:
    app = buat_app(monkeypatch, "1")
    transport = TransportUji(app, tolak_head=tolak_head)
    resolver = ResolverIp({HOST_DEMO: [IP_PUBLIK_VM]})
    klien = buat_klien(resolver, transport)
    async with klien:
        hasil = await analisis_tautan(
            URL_PENGALIHAN,
            klien,
            resolver=ResolverDnsPalsu({"A": [IP_PUBLIK_VM]}),
            resolver_ip=resolver,
            sambung=SambungPalsu(sertifikat(umur_hari=200)),
        )

    assert hasil.rantai.ditolak is None and hasil.rantai.galat is None
    assert [(lompat.url, lompat.status) for lompat in hasil.rantai.lompatan] == [
        (URL_PENGALIHAN, 302),
        (URL_PENGALIHAN + ".apk", 200),
    ]
    assert all(lompat.ip == IP_PUBLIK_VM for lompat in hasil.rantai.lompatan)
    assert hasil.rantai.metode_akhir == ("GET" if tolak_head else "HEAD")
    assert hasil.rantai.header_akhir["content-type"] == MIME_APK
    assert hasil.apk
    assert hasil.skor == 1.0 and hasil.tingkat == "bahaya"
    assert hasil.alasan[0] == PESAN_APK
    # APK terdeteksi dari header di ujung rantai, bukan sekadar dari ejaan URL awal.
    assert any("Content-Type" in a for a in hasil.alasan_apk)
    metode = {m for m, host, path in transport.dipanggil if host == HOST_DEMO}
    assert metode == ({"HEAD", "GET"} if tolak_head else {"HEAD"})


async def test_pesan_undangan_dengan_tautan_demo_bahaya(monkeypatch) -> None:
    app = buat_app(monkeypatch, "1")
    resolver = ResolverIp({HOST_DEMO: [IP_PUBLIK_VM]})
    pesan = f"Kepada Yth. keluarga, kami mengundang Anda. Lihat undangan di {URL_PENGALIHAN}"
    async with buat_klien(resolver, TransportUji(app)) as klien:
        hasil = await analisis_pesan_tautan(
            pesan,
            klien,
            resolver=ResolverDnsPalsu({"A": [IP_PUBLIK_VM]}),
            resolver_ip=resolver,
            sambung=SambungPalsu(sertifikat(umur_hari=200)),
        )
    assert len(hasil) == 1
    assert hasil[0].apk and hasil[0].tingkat == "bahaya"


# ---------------------------------------------------------------- konfigurasi deploy


def test_compose_produksi_meneruskan_demo_mode_dengan_bawaan_mati() -> None:
    compose = yaml.safe_load((AKAR / "deploy" / "compose.prod.yml").read_text(encoding="utf-8"))
    assert compose["services"]["app"]["environment"]["DEMO_MODE"] == "${DEMO_MODE:-0}"


def test_contoh_env_produksi_mematikan_demo_mode() -> None:
    baris = (AKAR / ".env.produksi.example").read_text(encoding="utf-8").splitlines()
    nilai = dict(b.split("=", 1) for b in baris if b and not b.startswith("#") and "=" in b)
    assert nilai["DEMO_MODE"] == "0"
