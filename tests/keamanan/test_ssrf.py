"""Test pelindung SSRF (rancangan §5 "Keamanan wajib").

Tanpa jaringan sungguhan: DNS diganti resolver palsu dan transport dalam diganti
``httpx.MockTransport``.
"""

from __future__ import annotations

import ipaddress

import dns.exception
import dns.resolver
import httpx
import pytest

from app.services import jaringan_aman
from app.services.jaringan_aman import (
    BATAS_KONEKSI,
    AlamatDitolak,
    TransportAman,
    buat_klien,
    ip_diizinkan,
    resolve_aman,
    resolve_dns,
)
from app.services.rantai import ikuti_rantai

IP_PUBLIK = "93.184.216.34"
IP_PUBLIK_V6 = "2606:4700:4700::1111"


class ResolverPalsu:
    """Resolver DNS palsu: peta host -> daftar IP, mencatat host yang ditanyakan."""

    def __init__(self, peta: dict[str, list[str]]) -> None:
        self.peta = peta
        self.panggilan: list[str] = []

    async def __call__(self, host: str) -> list[str]:
        self.panggilan.append(host)
        return list(self.peta.get(host, []))


class ResolverBerubah:
    """Resolver yang jawabannya berganti tiap panggilan (simulasi DNS rebinding)."""

    def __init__(self, urutan: list[list[str]]) -> None:
        self.urutan = list(urutan)
        self.panggilan = 0

    async def __call__(self, host: str) -> list[str]:
        self.panggilan += 1
        indeks = min(self.panggilan - 1, len(self.urutan) - 1)
        return self.urutan[indeks]


class ResolverTerlarang:
    """Gagalkan test jika dipanggil: literal IP dan notasi aneh tidak boleh di-resolve."""

    async def __call__(self, host: str) -> list[str]:
        raise AssertionError(f"resolver tidak boleh dipanggil untuk {host!r}")


class TransportRekam:
    """Transport dalam palsu; mencatat setiap request yang SAMPAI ke jaringan."""

    def __init__(self, handler=None) -> None:
        self.request: list[httpx.Request] = []
        self._handler = handler or (lambda request: httpx.Response(200))
        self.transport = httpx.MockTransport(self._tangani)

    def _tangani(self, request: httpx.Request) -> httpx.Response:
        self.request.append(request)
        return self._handler(request)

    @property
    def host_tujuan(self) -> list[str]:
        return [r.url.host for r in self.request]


# --- ip_diizinkan -----------------------------------------------------------------

IP_TERLARANG = [
    "127.0.0.1",
    "127.255.255.254",
    "10.0.0.1",
    "10.255.255.255",
    "172.16.0.1",
    "172.31.255.255",
    "192.168.0.1",
    "192.168.255.255",
    "169.254.169.254",  # metadata Azure VM
    "169.254.0.1",
    "100.64.0.1",  # CGNAT
    "100.127.255.255",
    "0.0.0.0",  # noqa: S104 (data uji, bukan bind)
    "255.255.255.255",
    "198.18.0.1",
    "224.0.0.1",  # multicast
    "::1",
    "::",
    "fe80::1",
    "fc00::1",
    "fd12:3456::1",
    "ff02::1",  # multicast
    "::ffff:127.0.0.1",
    "::ffff:169.254.169.254",
    "::ffff:10.0.0.1",
    "64:ff9b::7f00:1",  # NAT64 -> 127.0.0.1
    "64:ff9b::a9fe:a9fe",  # NAT64 -> 169.254.169.254
    "2002:7f00:1::1",  # 6to4 -> 127.0.0.1
    "2002:a9fe:a9fe::1",  # 6to4 -> 169.254.169.254
    "2002:0a00:0001::1",  # 6to4 -> 10.0.0.1
    "::7f00:1",  # IPv4-compatible
    "::ffff:0:7f00:1",  # IPv4-translated
    "2001:0:7f00:1::1",  # Teredo dengan server 127.0.0.1
    "168.63.129.16",  # Azure WireServer/DNS/health probe
    "::ffff:168.63.129.16",
    "64:ff9b::a83f:8110",  # NAT64 -> 168.63.129.16
    "2002:a83f:8110::1",  # 6to4 -> 168.63.129.16
]


@pytest.mark.parametrize("teks", IP_TERLARANG)
def test_ip_terlarang_ditolak(teks: str) -> None:
    assert ip_diizinkan(ipaddress.ip_address(teks)) is False


@pytest.mark.parametrize("teks", [IP_PUBLIK, "8.8.8.8", "1.1.1.1", IP_PUBLIK_V6, "2001:4860::8888"])
def test_ip_publik_diizinkan(teks: str) -> None:
    assert ip_diizinkan(ipaddress.ip_address(teks)) is True


def test_nat64_ke_ipv4_publik_diizinkan() -> None:
    assert ip_diizinkan(ipaddress.ip_address("64:ff9b::808:808")) is True


def test_teredo_dibongkar_server_dan_klien() -> None:
    teredo = ipaddress.IPv6Address("2001:0:7f00:1:0:0:0:0")
    server, _ = teredo.teredo
    assert str(server) == "127.0.0.1"
    assert server in jaringan_aman._ipv4_tersembunyi(teredo)


def test_ipv4_tidak_punya_alamat_tersembunyi() -> None:
    assert jaringan_aman._ipv4_tersembunyi(ipaddress.IPv4Address("8.8.8.8")) == []


# --- resolve_aman -----------------------------------------------------------------

HOST_LITERAL_TERLARANG = [
    "127.0.0.1",
    "127.0.0.1.",
    "169.254.169.254",
    "10.1.2.3",
    "[::1]",
    "::1",
    "[fe80::1]",
    "[::ffff:127.0.0.1]",
    "[::ffff:a9fe:a9fe]",
    "[64:ff9b::7f00:1]",
    "[2002:7f00:1::1]",
    "2130706433",  # desimal tunggal = 127.0.0.1
    "0177.0.0.1",  # oktal
    "010.0.0.1",
    "0x7f.1",  # hex
    "0x7f000001",
    "0x7f.0x0.0x0.0x1",
    "127.1",  # IPv4 tidak lengkap
    "1.2.3.4.5",
    "3232235521",  # 192.168.0.1
    "168.63.129.16",
    "[2606:4700:4700::1111%25eth0]",  # IPv6 bertanda zona
    "2606:4700:4700::1111%eth0",
    "[fe80::1%eth0]",
    "%31%32%37.0.0.1",  # percent-encoded
    "exa mple.com",
    "-bad.example.com",
    "a..b",
    "",
]


@pytest.mark.parametrize("host", HOST_LITERAL_TERLARANG)
async def test_host_literal_dan_notasi_aneh_ditolak_tanpa_dns(host: str) -> None:
    with pytest.raises(AlamatDitolak):
        await resolve_aman(host, ResolverTerlarang())


async def test_localhost_yang_resolve_ke_loopback_ditolak() -> None:
    resolver = ResolverPalsu({"localhost": ["127.0.0.1"]})
    with pytest.raises(AlamatDitolak) as info:
        await resolve_aman("localhost", resolver)
    assert "internal" in info.value.alasan


async def test_localhost_ipv6_ditolak() -> None:
    resolver = ResolverPalsu({"localhost": ["::1"]})
    with pytest.raises(AlamatDitolak):
        await resolve_aman("localhost", resolver)


async def test_host_publik_dengan_satu_record_privat_ditolak() -> None:
    resolver = ResolverPalsu({"campur.contoh.id": [IP_PUBLIK, "10.0.0.5"]})
    with pytest.raises(AlamatDitolak):
        await resolve_aman("campur.contoh.id", resolver)


async def test_record_privat_di_urutan_pertama_juga_ditolak() -> None:
    resolver = ResolverPalsu({"campur.contoh.id": ["169.254.169.254", IP_PUBLIK]})
    with pytest.raises(AlamatDitolak):
        await resolve_aman("campur.contoh.id", resolver)


async def test_cname_ke_metadata_yang_resolve_ke_link_local_ditolak() -> None:
    resolver = ResolverPalsu({"metadata.contoh.id": ["169.254.169.254"]})
    with pytest.raises(AlamatDitolak):
        await resolve_aman("metadata.contoh.id", resolver)


async def test_domain_dengan_record_wireserver_azure_ditolak() -> None:
    resolver = ResolverPalsu({"wire.contoh.id": ["168.63.129.16"]})
    with pytest.raises(AlamatDitolak):
        await resolve_aman("wire.contoh.id", resolver)


async def test_domain_tanpa_record_ditolak() -> None:
    with pytest.raises(AlamatDitolak):
        await resolve_aman("tidak-ada.contoh.id", ResolverPalsu({}))


async def test_resolver_gagal_ditolak() -> None:
    async def gagal(host: str) -> list[str]:
        raise dns.exception.Timeout()

    with pytest.raises(AlamatDitolak):
        await resolve_aman("contoh.id", gagal)


async def test_jawaban_dns_bukan_ip_ditolak() -> None:
    with pytest.raises(AlamatDitolak):
        await resolve_aman("contoh.id", ResolverPalsu({"contoh.id": ["bukan-ip"]}))


async def test_host_publik_lolos() -> None:
    resolver = ResolverPalsu({"contoh.id": [IP_PUBLIK, IP_PUBLIK_V6]})
    hasil = await resolve_aman("Contoh.id".lower(), resolver)
    assert [str(ip) for ip in hasil] == [IP_PUBLIK, IP_PUBLIK_V6]


async def test_ip_literal_publik_lolos_tanpa_dns() -> None:
    hasil = await resolve_aman("93.184.216.34", ResolverTerlarang())
    assert str(hasil[0]) == IP_PUBLIK
    hasil = await resolve_aman("[2606:4700:4700::1111]", ResolverTerlarang())
    assert str(hasil[0]) == IP_PUBLIK_V6


# --- resolve_dns (dnspython diganti palsu) ------------------------------------------


class _Rdata:
    def __init__(self, teks: str) -> None:
        self._teks = teks

    def to_text(self) -> str:
        return self._teks


def _pasang_dns_palsu(monkeypatch: pytest.MonkeyPatch, jawaban: dict) -> list:
    dibuat: list = []

    class ResolverDnsPalsu:
        def __init__(self) -> None:
            self.timeout = None
            self.lifetime = None
            dibuat.append(self)

        async def resolve(self, host: str, jenis: str):
            hasil = jawaban[jenis]
            if isinstance(hasil, Exception):
                raise hasil
            return [_Rdata(teks) for teks in hasil]

    monkeypatch.setattr(jaringan_aman.dns.asyncresolver, "Resolver", ResolverDnsPalsu)
    return dibuat


async def test_resolve_dns_menggabungkan_a_dan_aaaa_dengan_timeout_3_detik(monkeypatch) -> None:
    dibuat = _pasang_dns_palsu(monkeypatch, {"A": [IP_PUBLIK], "AAAA": [IP_PUBLIK_V6]})
    assert await resolve_dns("contoh.id") == [IP_PUBLIK, IP_PUBLIK_V6]
    assert dibuat[0].timeout == 3.0
    assert dibuat[0].lifetime == 3.0


async def test_resolve_dns_noanswer_dan_nxdomain_berarti_kosong(monkeypatch) -> None:
    _pasang_dns_palsu(monkeypatch, {"A": dns.resolver.NoAnswer(), "AAAA": dns.resolver.NXDOMAIN()})
    assert await resolve_dns("contoh.id") == []


async def test_resolve_dns_timeout_merambat_lalu_ditolak_oleh_resolve_aman(monkeypatch) -> None:
    _pasang_dns_palsu(monkeypatch, {"A": dns.exception.Timeout(), "AAAA": []})
    with pytest.raises(dns.exception.Timeout):
        await resolve_dns("contoh.id")
    with pytest.raises(AlamatDitolak):
        await resolve_aman("contoh.id", resolve_dns)


# --- TransportAman: skema, userinfo, port ---------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://contoh.id/berkas",
        "gopher://contoh.id/_pesan",
        "ws://contoh.id/",
        "data:text/plain,halo",
    ],
)
async def test_skema_selain_http_https_ditolak_oleh_pelindung(url: str) -> None:
    rekam = TransportRekam()
    klien = buat_klien(ResolverPalsu({"contoh.id": [IP_PUBLIK]}), rekam.transport)
    async with klien:
        with pytest.raises(AlamatDitolak) as info:
            await klien.get(url)
    assert info.value.alasan == "Skema tautan tidak didukung"
    assert rekam.request == []


async def test_skema_ditolak_lewat_transport_langsung() -> None:
    rekam = TransportRekam()
    transport = TransportAman(ResolverPalsu({"contoh.id": [IP_PUBLIK]}), rekam.transport)
    for url in ("file:///etc/passwd", "ftp://contoh.id/", "gopher://contoh.id/"):
        with pytest.raises(AlamatDitolak):
            await transport.handle_async_request(httpx.Request("GET", url))
    assert rekam.request == []


@pytest.mark.parametrize(
    "url",
    [
        "http://bank.co.id@10.0.0.1/",
        "http://pengguna:sandi@contoh.id/",
        "https://bank.co.id@contoh.id/",
        "http://x:@contoh.id/",
    ],
)
async def test_userinfo_ditolak(url: str) -> None:
    rekam = TransportRekam()
    klien = buat_klien(ResolverPalsu({"contoh.id": [IP_PUBLIK]}), rekam.transport)
    async with klien:
        with pytest.raises(AlamatDitolak):
            await klien.get(url)
    assert rekam.request == []


@pytest.mark.parametrize("port", [0, 21, 22, 25, 3306, 5432, 6379, 8000, 8080, 8443])
async def test_port_tidak_lazim_ditolak(port: int) -> None:
    rekam = TransportRekam()
    klien = buat_klien(ResolverPalsu({"contoh.id": [IP_PUBLIK]}), rekam.transport)
    async with klien:
        with pytest.raises(AlamatDitolak) as info:
            await klien.get(f"http://contoh.id:{port}/")
    assert info.value.alasan == "Port tidak lazim"
    assert rekam.request == []


@pytest.mark.parametrize(
    "url", ["http://contoh.id:80/", "https://contoh.id:443/", "http://contoh.id/"]
)
async def test_port_80_dan_443_diizinkan(url: str) -> None:
    rekam = TransportRekam()
    klien = buat_klien(ResolverPalsu({"contoh.id": [IP_PUBLIK]}), rekam.transport)
    async with klien:
        respons = await klien.get(url)
    assert respons.status_code == 200
    assert len(rekam.request) == 1


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/",
        "http://127.0.0.1:8000/",
        "http://[::1]/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::ffff:169.254.169.254]/",
        "http://2130706433/",
        "http://0x7f.1/",
        "http://168.63.129.16/machine?comp=goodstate",
        "http://[2606:4700:4700::1111%25eth0]/",
        "http://localhost/",
    ],
)
async def test_tujuan_internal_langsung_ditolak_dan_tidak_sampai_ke_jaringan(url: str) -> None:
    rekam = TransportRekam()
    klien = buat_klien(ResolverPalsu({"localhost": ["127.0.0.1"]}), rekam.transport)
    async with klien:
        with pytest.raises(AlamatDitolak):
            await klien.get(url)
    assert rekam.request == []


async def test_notasi_oktal_ditolak_parser_httpx_sebelum_transport() -> None:
    """httpx sendiri menolak "0177.0.0.1"; pelindung kita menolaknya di resolve_aman."""
    rekam = TransportRekam()
    async with buat_klien(ResolverPalsu({}), rekam.transport) as klien:
        with pytest.raises(httpx.InvalidURL):
            await klien.get("http://0177.0.0.1/")
    assert rekam.request == []


# --- Pinning IP ------------------------------------------------------------------------


async def test_pinning_http_memakai_ip_dan_host_asli() -> None:
    rekam = TransportRekam()
    klien = buat_klien(ResolverPalsu({"contoh.id": [IP_PUBLIK]}), rekam.transport)
    async with klien:
        respons = await klien.get("http://contoh.id/jalur?x=1")
    kiriman = rekam.request[0]
    assert kiriman.url.host == IP_PUBLIK
    assert kiriman.headers["host"] == "contoh.id"
    assert kiriman.url.path == "/jalur"
    assert dict(kiriman.url.params) == {"x": "1"}
    assert "sni_hostname" not in kiriman.extensions
    assert respons.extensions["ip_terhubung"] == IP_PUBLIK


async def test_pinning_https_menyetel_sni_ke_nama_asli() -> None:
    rekam = TransportRekam()
    klien = buat_klien(ResolverPalsu({"contoh.id": [IP_PUBLIK]}), rekam.transport)
    async with klien:
        await klien.get("https://contoh.id/")
    kiriman = rekam.request[0]
    assert kiriman.url.host == IP_PUBLIK
    assert kiriman.url.scheme == "https"
    assert kiriman.headers["host"] == "contoh.id"
    assert kiriman.extensions["sni_hostname"] == "contoh.id"


async def test_pinning_ipv6_memakai_kurung_siku_di_host_header_asli() -> None:
    rekam = TransportRekam()
    klien = buat_klien(ResolverPalsu({"v6.contoh.id": [IP_PUBLIK_V6]}), rekam.transport)
    async with klien:
        await klien.get("https://v6.contoh.id/")
    kiriman = rekam.request[0]
    assert kiriman.url.host == IP_PUBLIK_V6
    assert kiriman.url.netloc == b"[2606:4700:4700::1111]"
    assert kiriman.headers["host"] == "v6.contoh.id"
    assert kiriman.extensions["sni_hostname"] == "v6.contoh.id"


async def test_pinning_port_nondefault_tetap_di_host_header() -> None:
    rekam = TransportRekam()
    klien = buat_klien(ResolverPalsu({"contoh.id": [IP_PUBLIK]}), rekam.transport)
    async with klien:
        await klien.get("https://contoh.id:443/")
        await klien.get("http://contoh.id:80/")
    assert [r.headers["host"] for r in rekam.request] == ["contoh.id", "contoh.id"]


async def test_header_host_dari_pemanggil_tidak_bisa_menimpa_host_asli() -> None:
    rekam = TransportRekam()
    klien = buat_klien(ResolverPalsu({"contoh.id": [IP_PUBLIK]}), rekam.transport)
    async with klien:
        await klien.get("http://contoh.id/", headers={"Host": "internal.lokal"})
    assert rekam.request[0].headers["host"] == "contoh.id"


async def test_ip_literal_publik_tanpa_sni() -> None:
    rekam = TransportRekam()
    klien = buat_klien(ResolverTerlarang(), rekam.transport)
    async with klien:
        await klien.get("https://93.184.216.34/")
    kiriman = rekam.request[0]
    assert kiriman.url.host == IP_PUBLIK
    assert "sni_hostname" not in kiriman.extensions


async def test_transport_dalam_ditutup_bersama_klien() -> None:
    ditutup: list[bool] = []

    class Dalam(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            return httpx.Response(200)

        async def aclose(self) -> None:
            ditutup.append(True)

    async with buat_klien(ResolverPalsu({}), Dalam()):
        pass
    assert ditutup == [True]


def test_transport_bawaan_dibuat_dengan_batas_koneksi_tanpa_keepalive(monkeypatch) -> None:
    diterima: dict = {}

    class TransportPalsu(httpx.AsyncBaseTransport):
        def __init__(self, **kwargs) -> None:
            diterima.update(kwargs)

    monkeypatch.setattr(jaringan_aman.httpx, "AsyncHTTPTransport", TransportPalsu)
    TransportAman()
    assert diterima["limits"] is BATAS_KONEKSI
    assert BATAS_KONEKSI.max_keepalive_connections == 0


# --- DNS rebinding ----------------------------------------------------------------------


async def test_dns_rebinding_permintaan_kedua_ditolak() -> None:
    rekam = TransportRekam()
    resolver = ResolverBerubah([[IP_PUBLIK], ["169.254.169.254"]])
    klien = buat_klien(resolver, rekam.transport)
    async with klien:
        await klien.get("http://berubah.contoh.id/")
        with pytest.raises(AlamatDitolak):
            await klien.get("http://berubah.contoh.id/")
    assert rekam.host_tujuan == [IP_PUBLIK]


async def test_dns_rebinding_di_tengah_rantai_redirect() -> None:
    rekam = TransportRekam(
        lambda r: httpx.Response(302, headers={"Location": "http://berubah.contoh.id/lanjut"})
    )
    resolver = ResolverBerubah([[IP_PUBLIK], ["10.0.0.5"]])
    async with buat_klien(resolver, rekam.transport) as klien:
        hasil = await ikuti_rantai("http://berubah.contoh.id/", klien)
    assert hasil.ditolak is not None
    assert resolver.panggilan == 2
    assert rekam.host_tujuan == [IP_PUBLIK]


async def test_dns_dipanggil_ulang_di_setiap_request_tanpa_cache() -> None:
    rekam = TransportRekam()
    resolver = ResolverPalsu({"contoh.id": [IP_PUBLIK]})
    async with buat_klien(resolver, rekam.transport) as klien:
        await klien.get("http://contoh.id/")
        await klien.get("http://contoh.id/")
    assert resolver.panggilan == ["contoh.id", "contoh.id"]


# --- Redirect ke alamat internal ----------------------------------------------------------


def _redirect_ke(tujuan: str):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers["host"] == "contoh.id":
            return httpx.Response(302, headers={"Location": tujuan})
        return httpx.Response(200)

    return handler


@pytest.mark.parametrize(
    "tujuan",
    [
        "http://169.254.169.254/latest/meta-data/",
        "http://169.254.169.254/metadata/instance?api-version=2021-02-01",
        "http://168.63.129.16/machine?comp=goodstate",
        "http://[::ffff:168.63.129.16]/",
        "http://wire.contoh.id/",
        "http://contoh.id:0/",
        "http://[2606:4700:4700::1111%25eth0]/",
        "http://127.0.0.1:8000/",
        "http://127.0.0.1/",
        "http://[::1]/",
        "http://[::ffff:169.254.169.254]/",
        "http://2130706433/",
        "http://contoh.id:22/",
        "http://dalam.contoh.id/",
        "file:///etc/passwd",
        "ftp://contoh.id/x",
        "gopher://contoh.id/_x",
        "http://bank.co.id@10.0.0.1/",
    ],
)
async def test_redirect_ke_alamat_internal_ditolak(tujuan: str) -> None:
    rekam = TransportRekam(_redirect_ke(tujuan))
    resolver = ResolverPalsu(
        {
            "contoh.id": [IP_PUBLIK],
            "dalam.contoh.id": ["10.0.0.9"],
            "wire.contoh.id": ["168.63.129.16"],
        }
    )
    async with buat_klien(resolver, rekam.transport) as klien:
        hasil = await ikuti_rantai("http://contoh.id/awal", klien)
    assert hasil.ditolak is not None
    assert hasil.galat is None
    # Hanya request pertama (ke IP publik) yang pernah sampai ke jaringan.
    assert rekam.host_tujuan == [IP_PUBLIK]


async def test_metadata_azure_tidak_pernah_diterima_transport_dalam() -> None:
    rekam = TransportRekam(_redirect_ke("http://169.254.169.254/latest/meta-data/"))
    resolver = ResolverPalsu({"contoh.id": [IP_PUBLIK]})
    async with buat_klien(resolver, rekam.transport) as klien:
        hasil = await ikuti_rantai("https://contoh.id/", klien)
    assert hasil.ditolak == "Alamat mengarah ke jaringan internal"
    assert all(r.url.host != "169.254.169.254" for r in rekam.request)
    assert len(rekam.request) == 1


# --- Konfigurasi klien -------------------------------------------------------------------


async def test_klien_tidak_mengikuti_redirect_dan_mengabaikan_proxy_env() -> None:
    async with buat_klien() as klien:
        assert klien.trust_env is False
        assert klien.follow_redirects is False
        assert klien.max_redirects == 0
        assert klien.timeout == httpx.Timeout(5.0)
        assert klien.headers["user-agent"] == "CekDulu/0.1 (+pemeriksa tautan)"
        assert isinstance(klien._transport, TransportAman)


async def test_proxy_dari_environment_diabaikan(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.internal:3128")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.internal:3128")
    monkeypatch.setenv("ALL_PROXY", "http://proxy.internal:3128")
    async with buat_klien() as klien:
        assert klien._mounts == {}


# --- Host IDN / punycode ------------------------------------------------------------------


async def test_host_idn_di_resolve_sebagai_punycode_dan_dipin() -> None:
    rekam = TransportRekam()
    resolver = ResolverPalsu({"xn--mnchen-3ya.de": [IP_PUBLIK]})
    async with buat_klien(resolver, rekam.transport) as klien:
        await klien.get("https://münchen.de/")
    assert resolver.panggilan == ["xn--mnchen-3ya.de"]
    kiriman = rekam.request[0]
    assert kiriman.url.host == IP_PUBLIK
    assert kiriman.headers["host"] == "xn--mnchen-3ya.de"
    assert kiriman.extensions["sni_hostname"] == "xn--mnchen-3ya.de"


async def test_host_idn_lewat_ikuti_rantai_tidak_ditolak() -> None:
    rekam = TransportRekam()
    resolver = ResolverPalsu({"xn--mnchen-3ya.de": [IP_PUBLIK]})
    async with buat_klien(resolver, rekam.transport) as klien:
        hasil = await ikuti_rantai("https://münchen.de/", klien)
    assert hasil.ditolak is None
    assert hasil.galat is None
    assert hasil.status_akhir == 200


async def test_host_punycode_langsung_lolos_jika_ip_publik() -> None:
    rekam = TransportRekam()
    resolver = ResolverPalsu({"xn--bca-xyz.com": [IP_PUBLIK]})
    async with buat_klien(resolver, rekam.transport) as klien:
        respons = await klien.get("http://xn--bca-xyz.com/")
    assert respons.status_code == 200
    assert resolver.panggilan == ["xn--bca-xyz.com"]
    assert rekam.request[0].headers["host"] == "xn--bca-xyz.com"


async def test_host_idn_yang_resolve_ke_loopback_ditolak() -> None:
    rekam = TransportRekam()
    resolver = ResolverPalsu({"xn--mnchen-3ya.de": ["127.0.0.1"]})
    async with buat_klien(resolver, rekam.transport) as klien:
        with pytest.raises(AlamatDitolak):
            await klien.get("https://münchen.de/")
    assert rekam.request == []


async def test_resolve_aman_idn_unicode_diubah_ke_idna() -> None:
    resolver = ResolverPalsu({"xn--mnchen-3ya.de": [IP_PUBLIK]})
    hasil = await resolve_aman("münchen.de", resolver)
    assert [str(ip) for ip in hasil] == [IP_PUBLIK]


@pytest.mark.parametrize("host", ["a" * 70 + ".münchen.de", "mün..chen.de", "\u200b.de"])
async def test_resolve_aman_idn_gagal_encode_ditolak(host: str) -> None:
    with pytest.raises(AlamatDitolak) as info:
        await resolve_aman(host, ResolverTerlarang())
    assert info.value.alasan == "Alamat tidak valid"


# --- Cookie ------------------------------------------------------------------------------


async def test_cookie_dari_respons_tidak_disimpan_dan_tidak_dikirim_ulang() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"Set-Cookie": "sesi=rahasia; Path=/"})

    rekam = TransportRekam(handler)
    resolver = ResolverPalsu({"a.contoh.id": [IP_PUBLIK], "b.contoh.id": [IP_PUBLIK]})
    async with buat_klien(resolver, rekam.transport) as klien:
        await klien.get("http://a.contoh.id/")
        await klien.get("http://a.contoh.id/")
        await klien.get("http://b.contoh.id/")
        assert len(klien.cookies.jar) == 0
    assert all("cookie" not in r.headers for r in rekam.request)
    assert len(rekam.request) == 3
