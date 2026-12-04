"""SSRF pada request keluar statistik (semua request keluar wajib lewat pelindung yang sama).

URL Function berasal dari env, tetapi tetap diperlakukan tidak tepercaya: kirim event dan baca
statistik memakai `buat_klien`, jadi IP privat, loopback, link-local, metadata Azure, IPv6, port
tak lazim, dan DNS yang berbalik ke IP lokal ditolak sebelum satu byte pun dikirim.
"""

from __future__ import annotations

import httpx
import pytest

from app.services import statistik as modul
from app.services.jaringan_aman import buat_klien
from app.services.statistik import ambil_statistik, kirim_event, kirim_event_aman

IP_PUBLIK = "93.184.216.34"
KUNCI = "kunci-fungsi-uji-ssrf"
EVENT = {
    "jenis": "pesan",
    "tingkat": "bahaya",
    "label": "penipuan",
    "domain": "a.xyz",
    "ada_apk": False,
    "latensi_ms": 5,
}

URL_TERLARANG = [
    "http://169.254.169.254/metadata/instance",
    "https://169.254.169.254/api/event",
    "http://168.63.129.16/machine",  # WireServer Azure
    "https://127.0.0.1/api/event",
    "https://127.1/api/event",
    "https://[::1]/api/event",
    "https://[::ffff:169.254.169.254]/api/event",
    "https://[fe80::1]/api/event",
    "https://10.0.0.5/api/event",
    "https://172.16.0.9/api/event",
    "https://192.168.1.1/api/event",
    "https://100.64.0.1/api/event",
    "https://0.0.0.0/api/event",
    "http://2130706433/api/event",  # 127.0.0.1 sebagai angka desimal
    "http://0x7f.0.0.1/api/event",
    "http://localhost:7071/api/event",  # port 7071 tidak diizinkan, dan loopback
    "https://fn.example.net:8443/api/event",  # port tak lazim
    "ftp://fn.example.net/api/event",
    "https://user:sandi@fn.example.net/api/event",
]


class Resolver:
    def __init__(self, peta: dict[str, list[str]] | None = None) -> None:
        self.peta = peta or {}
        self.panggilan: list[str] = []

    async def __call__(self, host: str) -> list[str]:
        self.panggilan.append(host)
        if host in self.peta:
            return self.peta[host]
        if host == "localhost":
            return ["127.0.0.1", "::1"]
        return [IP_PUBLIK]


class Dalam:
    """Transport sungguhan di bawah pelindung: tidak boleh tersentuh untuk tujuan terlarang."""

    def __init__(self, handler=None) -> None:
        self.request: list[httpx.Request] = []
        self._handler = handler or (lambda r: httpx.Response(201, json=[]))

    def transport(self) -> httpx.MockTransport:
        def tangani(request: httpx.Request) -> httpx.Response:
            self.request.append(request)
            return self._handler(request)

        return httpx.MockTransport(tangani)


def pasang(monkeypatch, resolver: Resolver, dalam: Dalam) -> None:
    monkeypatch.setattr(
        modul, "buat_klien", lambda *a, **k: buat_klien(resolver, dalam.transport())
    )


@pytest.fixture(autouse=True)
def bersih():
    modul.kosongkan_cache()
    yield
    modul.kosongkan_cache()


@pytest.mark.parametrize("url", URL_TERLARANG)
async def test_event_ke_alamat_terlarang_tidak_dikirim(monkeypatch, url):
    monkeypatch.setenv(modul.ENV_URL_EVENT, url)
    monkeypatch.setenv(modul.ENV_KUNCI, KUNCI)
    dalam = Dalam()
    pasang(monkeypatch, Resolver(), dalam)
    assert await kirim_event_aman(EVENT) is False
    assert dalam.request == [], f"request keluar ke {url}"


@pytest.mark.parametrize("url", URL_TERLARANG)
async def test_baca_statistik_dari_alamat_terlarang_ditolak(monkeypatch, url):
    monkeypatch.setenv(modul.ENV_URL_BACA, url)
    monkeypatch.setenv(modul.ENV_KUNCI, KUNCI)
    dalam = Dalam()
    pasang(monkeypatch, Resolver(), dalam)
    assert await ambil_statistik() is None
    assert dalam.request == []


async def test_kirim_event_melempar_alamat_ditolak_agar_terlihat_di_log(monkeypatch):
    from app.services.jaringan_aman import AlamatDitolak

    monkeypatch.setenv(modul.ENV_URL_EVENT, "https://169.254.169.254/api/event")
    dalam = Dalam()
    pasang(monkeypatch, Resolver(), dalam)
    with pytest.raises(AlamatDitolak):
        await kirim_event(EVENT)


@pytest.mark.parametrize(
    "jawaban_dns",
    [
        ["169.254.169.254"],
        ["127.0.0.1"],
        ["10.1.2.3"],
        ["::1"],
        ["::ffff:10.0.0.1"],
        [IP_PUBLIK, "169.254.169.254"],  # satu IP lokal di antara yang publik
    ],
)
async def test_nama_host_yang_menunjuk_ke_ip_lokal_ditolak(monkeypatch, jawaban_dns):
    monkeypatch.setenv(modul.ENV_URL_EVENT, "https://fn.contoh-azure.net/api/event")
    dalam = Dalam()
    pasang(monkeypatch, Resolver({"fn.contoh-azure.net": jawaban_dns}), dalam)
    assert await kirim_event_aman(EVENT) is False
    assert dalam.request == []


async def test_dns_berbalik_ke_ip_lokal_pada_request_berikutnya_ditolak(monkeypatch):
    """Resolve ulang di setiap request: jawaban pertama publik tidak 'mengunci' host itu."""
    monkeypatch.setenv(modul.ENV_URL_EVENT, "https://fn.contoh-azure.net/api/event")
    urutan = [[IP_PUBLIK], ["169.254.169.254"]]

    async def berubah(host: str) -> list[str]:
        return urutan.pop(0) if len(urutan) > 1 else urutan[0]

    dalam = Dalam()
    monkeypatch.setattr(modul, "buat_klien", lambda *a, **k: buat_klien(berubah, dalam.transport()))
    assert await kirim_event_aman(EVENT) is True
    assert await kirim_event_aman(EVENT) is False
    assert len(dalam.request) == 1


async def test_tujuan_publik_dikunci_ke_ip_hasil_resolve_dan_kunci_di_header(monkeypatch):
    monkeypatch.setenv(modul.ENV_URL_EVENT, "https://fn.contoh-azure.net/api/event")
    monkeypatch.setenv(modul.ENV_KUNCI, KUNCI)
    dalam = Dalam()
    pasang(monkeypatch, Resolver(), dalam)
    assert await kirim_event_aman(EVENT) is True
    (r,) = dalam.request
    assert r.url.host == IP_PUBLIK  # terhubung ke IP yang lolos pemeriksaan
    assert r.headers["host"] == "fn.contoh-azure.net"
    assert r.headers[modul.HEADER_KUNCI] == KUNCI
    assert "code=" not in str(r.url) and KUNCI not in str(r.url)


async def test_redirect_ke_ip_lokal_tidak_diikuti_baik_kirim_maupun_baca(monkeypatch):
    def arahkan(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://169.254.169.254/metadata/instance"})

    for env, panggil in (
        (modul.ENV_URL_EVENT, lambda: kirim_event_aman(EVENT)),
        (modul.ENV_URL_BACA, ambil_statistik),
    ):
        modul.kosongkan_cache()
        monkeypatch.setenv(env, "https://fn.contoh-azure.net/api/x")
        dalam = Dalam(arahkan)
        pasang(monkeypatch, Resolver(), dalam)
        hasil = await panggil()
        assert not hasil  # False atau None
        assert len(dalam.request) == 1, "redirect tidak boleh diikuti"
        assert dalam.request[0].url.host == IP_PUBLIK


async def test_kunci_tidak_dikirim_ke_tujuan_yang_ditolak(monkeypatch):
    monkeypatch.setenv(modul.ENV_URL_EVENT, "https://10.0.0.5/api/event")
    monkeypatch.setenv(modul.ENV_KUNCI, KUNCI)
    dalam = Dalam()
    pasang(monkeypatch, Resolver(), dalam)
    await kirim_event_aman(EVENT)
    assert dalam.request == []


def test_modul_statistik_tidak_membuat_klien_httpx_sendiri():
    from pathlib import Path

    sumber = (Path(modul.__file__)).read_text(encoding="utf-8")
    assert "httpx.AsyncClient(" not in sumber and "httpx.Client(" not in sumber
    assert "buat_klien" in sumber
