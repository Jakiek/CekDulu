"""Pelindung SSRF di tingkat transport.

Semua request keluar aplikasi (analisis tautan, RDAP, dan lain-lain) wajib memakai
klien dari ``buat_klien``. Pengecekan dilakukan di dalam transport, jadi tidak ada
jalur yang bisa melewatinya, termasuk setiap hop redirect.

Rancangan §5 "Keamanan wajib": resolve DNS dulu, tolak IP privat, loopback,
link-local, dan terutama 169.254.169.254 (metadata Azure VM).

Keterbatasan yang diketahui:
- Hanya IP pertama hasil resolve yang dipakai untuk terhubung (tanpa fallback).
- Batas jumlah request per IP (rate limit) ada di lapisan route, bukan di sini.
- Ukuran respons dibatasi dengan tidak pernah membaca body (lihat ``rantai``).
"""

from __future__ import annotations

import asyncio
import http.cookiejar
import ipaddress
import re
from collections.abc import Awaitable, Callable

import dns.asyncresolver
import dns.exception
import dns.resolver
import httpx

type IPAddr = ipaddress.IPv4Address | ipaddress.IPv6Address
type Resolver = Callable[[str], Awaitable[list[str]]]

# Sumber: brief P1 Fase 2 (keputusan orchestrator) dan rancangan §5.
PORT_DIIZINKAN = frozenset({80, 443})
SKEMA_DIIZINKAN = frozenset({"http", "https"})
BATAS_WAKTU_DNS = 3.0
BATAS_WAKTU_KLIEN = 5.0  # rancangan §5: timeout 5 detik
USER_AGENT = "CekDulu/0.1 (+pemeriksa tautan)"
# Tanpa keep-alive: koneksi dikunci ke IP, bukan ke nama host, sehingga koneksi TLS
# tidak boleh dipakai ulang untuk host lain di IP yang sama.
BATAS_KONEKSI = httpx.Limits(max_keepalive_connections=0)

# IP virtual platform Azure (WireServer, DNS, health probe). Secara teknis "global",
# tetapi hanya terjangkau dari dalam VM Azure, jadi harus diblokir seperti 169.254.169.254.
# Sumber: dokumentasi Microsoft "What is IP address 168.63.129.16?".
_IP_DILARANG = frozenset({ipaddress.IPv4Address("168.63.129.16")})

# Blok IPv6 yang menyamarkan IPv4 atau tidak pernah sah sebagai tujuan publik.
_IPV6_TERLARANG = (
    ipaddress.IPv6Network("::/96"),  # IPv4-compatible (usang), mis. ::7f00:1
    ipaddress.IPv6Network("::ffff:0:0:0/96"),  # IPv4-translated (SIIT)
)
_NAT64 = ipaddress.IPv6Network("64:ff9b::/96")

# Label host yang tampak seperti angka: desimal "2130706433", hex "0x7f".
_LABEL_ANGKA = re.compile(r"[0-9]+|0[xX][0-9a-fA-F]*")
_HOST_SAH = re.compile(r"[A-Za-z0-9_](?:[A-Za-z0-9_-]*[A-Za-z0-9_])?")


class AlamatDitolak(Exception):
    """Alamat tujuan ditolak oleh pelindung SSRF atau tidak bisa diperiksa dengan aman."""

    def __init__(self, alasan: str) -> None:
        super().__init__(alasan)
        self.alasan = alasan


def _ipv4_tersembunyi(ip: IPAddr) -> list[ipaddress.IPv4Address]:
    """Bongkar IPv4 yang disembunyikan di dalam alamat IPv6."""
    if isinstance(ip, ipaddress.IPv4Address):
        return []
    hasil: list[ipaddress.IPv4Address] = []
    if ip.ipv4_mapped is not None:
        hasil.append(ip.ipv4_mapped)
    if ip.sixtofour is not None:
        hasil.append(ip.sixtofour)
    if ip.teredo is not None:
        server, klien = ip.teredo
        hasil.extend([server, klien])
    if ip in _NAT64:
        hasil.append(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF))
    return hasil


def ip_diizinkan(ip: IPAddr) -> bool:
    """True hanya untuk IP publik. IPv4 yang disembunyikan di IPv6 ikut diperiksa."""
    if not ip.is_global or ip.is_multicast or ip in _IP_DILARANG:
        return False
    if isinstance(ip, ipaddress.IPv6Address):
        if any(ip in blok for blok in _IPV6_TERLARANG):
            return False
        for tersembunyi in _ipv4_tersembunyi(ip):
            if not ip_diizinkan(tersembunyi):
                return False
    return True


async def resolve_dns(host: str) -> list[str]:
    """Resolve A dan AAAA lewat dnspython. Jawaban kosong berarti domain tidak ada."""
    resolver = dns.asyncresolver.Resolver()
    resolver.timeout = BATAS_WAKTU_DNS
    resolver.lifetime = BATAS_WAKTU_DNS

    async def tanya(jenis: str) -> list[str]:
        try:
            jawaban = await resolver.resolve(host, jenis)
        except (dns.resolver.NoAnswer, dns.resolver.NXDOMAIN):
            return []
        return [rdata.to_text() for rdata in jawaban]

    ipv4, ipv6 = await asyncio.gather(tanya("A"), tanya("AAAA"))
    return ipv4 + ipv6


def _bersihkan_host(host: str) -> str:
    host = host.strip()
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    # Titik penutup ("example.com.") valid di DNS; buang agar IP literal tetap terbaca.
    return host.rstrip(".")


def _parse_ip_literal(host: str) -> IPAddr | None:
    """Parse IP literal. Alamat IPv6 bertanda zona (``%eth0``) dianggap tidak valid."""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return None
    if getattr(ip, "scope_id", None):
        return None
    return ip


async def resolve_aman(host: str, resolver: Resolver = resolve_dns) -> list[IPAddr]:
    """Resolve ``host`` dan pastikan SEMUA IP-nya publik.

    Raises:
        AlamatDitolak: host kosong/tidak sah, notasi IPv4 tidak baku, DNS gagal atau
            kosong, atau salah satu IP bukan alamat publik.
    """
    host = _bersihkan_host(host)
    if not host:
        raise AlamatDitolak("Alamat tidak valid")
    if not host.isascii():
        # Domain IDN (mis. "münchen.de") di-resolve dalam bentuk punycode "xn--".
        try:
            host = host.encode("idna").decode("ascii")
        except UnicodeError as galat:
            raise AlamatDitolak("Alamat tidak valid") from galat

    literal = _parse_ip_literal(host)
    if literal is not None:
        daftar: list[IPAddr] = [literal]
    else:
        if ":" in host:
            raise AlamatDitolak("Alamat tidak valid")
        label = host.split(".")
        if all(_LABEL_ANGKA.fullmatch(bagian) for bagian in label):
            # Desimal tunggal, oktal, hex, atau IPv4 tidak lengkap: dulu dipakai untuk
            # menyelundupkan 127.0.0.1. Bukan dotted-decimal baku, jadi tolak.
            raise AlamatDitolak("Notasi alamat IP tidak baku")
        if not all(_HOST_SAH.fullmatch(bagian) for bagian in label):
            raise AlamatDitolak("Nama host mengandung karakter tidak sah")
        try:
            jawaban = await resolver(host)
        except (dns.exception.DNSException, OSError, TimeoutError) as galat:
            raise AlamatDitolak("Nama domain tidak bisa diterjemahkan") from galat
        daftar = []
        for teks in jawaban:
            ip = _parse_ip_literal(teks)
            if ip is None:
                raise AlamatDitolak("Jawaban DNS tidak valid")
            daftar.append(ip)
        if not daftar:
            raise AlamatDitolak("Domain tidak ditemukan")

    for ip in daftar:
        if not ip_diizinkan(ip):
            raise AlamatDitolak("Alamat mengarah ke jaringan internal")
    return daftar


class TransportAman(httpx.AsyncBaseTransport):
    """Transport httpx yang memeriksa dan mengunci (pin) IP tujuan di setiap request."""

    def __init__(
        self,
        resolver: Resolver | None = None,
        transport_dalam: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._resolver: Resolver = resolver or resolve_dns
        self._dalam = transport_dalam or httpx.AsyncHTTPTransport(limits=BATAS_KONEKSI)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        if url.scheme not in SKEMA_DIIZINKAN:
            raise AlamatDitolak("Skema tautan tidak didukung")
        if url.userinfo:
            raise AlamatDitolak("Tautan memuat nama pengguna atau kata sandi")
        port = url.port if url.port is not None else (443 if url.scheme == "https" else 80)
        if port not in PORT_DIIZINKAN:
            raise AlamatDitolak("Port tidak lazim")

        # raw_host: bentuk ASCII/punycode (xn--), bukan unicode.
        host_asli = url.raw_host.decode("ascii")
        daftar = await resolve_aman(host_asli, self._resolver)
        ip = daftar[0]

        # Pinning: sambung ke IP yang sudah lolos cek. Header Host dan SNI tetap nama
        # asli, jadi sertifikat diverifikasi terhadap nama host, bukan IP.
        host_header = url.netloc.decode("ascii")
        request.headers["Host"] = host_header
        if url.scheme == "https" and _parse_ip_literal(_bersihkan_host(host_asli)) is None:
            request.extensions["sni_hostname"] = host_asli
        request.url = url.copy_with(host=str(ip))

        respons = await self._dalam.handle_async_request(request)
        respons.extensions["ip_terhubung"] = str(ip)
        return respons

    async def aclose(self) -> None:
        await self._dalam.aclose()


class KebijakanTanpaCookie(http.cookiejar.CookiePolicy):
    """Kebijakan cookie yang menolak semua cookie.

    Request dipin ke IP, jadi cookie yang tersimpan bisa terbawa lintas host atau
    lintas pengguna. Klien ini tidak boleh punya sesi.
    """

    netscape = True
    rfc2965 = False
    hide_cookie2 = False

    def set_ok(self, cookie, request) -> bool:
        return False

    def return_ok(self, cookie, request) -> bool:
        return False

    def domain_return_ok(self, domain, request) -> bool:
        return False

    def path_return_ok(self, path, request) -> bool:
        return False


def buat_klien(
    resolver: Resolver | None = None,
    transport_dalam: httpx.AsyncBaseTransport | None = None,
) -> httpx.AsyncClient:
    """Klien httpx untuk semua request keluar: tanpa redirect otomatis, tanpa proxy env."""
    klien = httpx.AsyncClient(
        transport=TransportAman(resolver, transport_dalam),
        follow_redirects=False,
        max_redirects=0,
        trust_env=False,
        timeout=httpx.Timeout(BATAS_WAKTU_KLIEN),
        headers={"User-Agent": USER_AGENT},
    )
    klien.cookies.jar.set_policy(KebijakanTanpaCookie())
    return klien
