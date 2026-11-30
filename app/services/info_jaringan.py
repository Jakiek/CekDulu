"""Info jaringan sebuah tautan: DNS, TLS, dan umur domain (rancangan §5).

Semua koneksi keluar lewat pelindung SSRF di ``jaringan_aman``: TLS memanggil
``resolve_aman`` sebelum terhubung, dan RDAP memakai klien dari ``buat_klien``.

Keterbatasan:
- Umur domain bergantung pada RDAP. ``[placeholder: ketersediaan RDAP untuk domain .id
  (PANDI)]``; jika registri tidak mendukung RDAP, ``hari`` bernilai ``None``.
- Sertifikat yang gagal diverifikasi tidak bisa dibaca isinya, jadi tanggal dan penerbit
  hanya terisi untuk sertifikat yang valid.
- Hanya IP pertama hasil resolve yang dipakai untuk TLS (sama seperti ``jaringan_aman``).
"""

from __future__ import annotations

import asyncio
import json
import ssl
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol
from urllib.parse import quote, urljoin, urlsplit

import dns.asyncresolver
import dns.exception
import dns.resolver
import httpx

from app.services.jaringan_aman import (
    BATAS_WAKTU_DNS,
    PORT_DIIZINKAN,
    AlamatDitolak,
    Resolver,
    resolve_aman,
    resolve_dns,
)

# Sumber: brief P2 Fase 2 (keputusan orchestrator) dan rancangan §5.
BATAS_WAKTU_TLS = 5.0
URL_RDAP = "https://rdap.org/domain/"
MAKS_PENGALIHAN_RDAP = 3
MAKS_BYTE_RDAP = 200 * 1024
BATAS_WAKTU_RDAP = 8.0  # keputusan desain (total, termasuk redirect)
BATAS_WAKTU_TUTUP = 1.0  # keputusan desain: batas menunggu socket TLS ditutup
PESAN_UMUR_TIDAK_ADA = "Umur domain tidak tersedia"

STATUS_REDIRECT = frozenset({301, 302, 303, 307, 308})


class ResolverDns(Protocol):
    """Objek mirip ``dns.asyncresolver.Resolver``: ``await resolve(host, jenis)``."""

    def resolve(self, host: str, jenis: str, /) -> Awaitable[Any]: ...


type Sambung = Callable[..., Awaitable[tuple[Any, Any]]]


# ---------------------------------------------------------------- DNS


@dataclass
class InfoDns:
    ada: bool
    a: list[str] = field(default_factory=list)
    aaaa: list[str] = field(default_factory=list)
    cname: str | None = None
    mx: list[str] = field(default_factory=list)
    galat: str | None = None


def _resolver_bawaan() -> dns.asyncresolver.Resolver:
    resolver = dns.asyncresolver.Resolver()
    resolver.timeout = BATAS_WAKTU_DNS
    resolver.lifetime = BATAS_WAKTU_DNS
    return resolver


def _teks_target(teks: str) -> str:
    """Ambil nama dari rdata (MX berbentuk "10 mail.contoh.id."), tanpa titik penutup."""
    return teks.split()[-1].rstrip(".")


async def periksa_dns(host: str, resolver: ResolverDns | None = None) -> InfoDns:
    """Cari A, AAAA, CNAME, dan MX. NXDOMAIN berarti ``ada=False`` tanpa galat."""
    resolver = resolver or _resolver_bawaan()
    nama = host.rstrip(".")
    if not nama.isascii():
        try:
            nama = nama.encode("idna").decode("ascii")
        except UnicodeError:
            return InfoDns(ada=False, galat="Nama domain tidak valid")

    async def tanya(jenis: str) -> list[str] | None:
        """Daftar teks rdata; ``[]`` jika tidak ada jawaban; ``None`` jika NXDOMAIN."""
        try:
            jawaban = await resolver.resolve(nama, jenis)
        except dns.resolver.NXDOMAIN:
            return None
        except dns.resolver.NoAnswer:
            return []
        return [rdata.to_text() for rdata in jawaban]

    try:
        async with asyncio.timeout(BATAS_WAKTU_DNS + 1):
            a, aaaa, cname, mx = await asyncio.gather(
                tanya("A"), tanya("AAAA"), tanya("CNAME"), tanya("MX")
            )
    except (dns.exception.DNSException, TimeoutError):
        return InfoDns(ada=False, galat="Pencarian DNS gagal atau terlalu lama")

    if a is None or aaaa is None:
        return InfoDns(ada=False)
    cname = cname or []
    mx = mx or []
    return InfoDns(
        ada=bool(a or aaaa or cname or mx),
        a=a,
        aaaa=aaaa,
        cname=_teks_target(cname[0]) if cname else None,
        mx=[_teks_target(teks) for teks in mx],
    )


# ---------------------------------------------------------------- TLS


@dataclass
class InfoTls:
    valid: bool | None
    penerbit: str | None = None
    berlaku_mulai: datetime | None = None
    berlaku_sampai: datetime | None = None
    umur_sertifikat_hari: int | None = None
    alasan_tidak_valid: str | None = None


def _alasan_verifikasi(galat: ssl.SSLCertVerificationError) -> str:
    pesan = (galat.verify_message or str(galat)).lower()
    if "expired" in pesan:
        return "Sertifikat keamanan situs sudah kedaluwarsa"
    if "mismatch" in pesan or "match" in pesan:
        return "Nama pada sertifikat tidak cocok dengan alamat situs"
    if "issuer" in pesan or "self" in pesan or "untrusted" in pesan:
        return "Sertifikat diterbitkan oleh pihak yang tidak dikenal"
    return "Sertifikat keamanan situs tidak lolos pemeriksaan"


def _penerbit(sertifikat: dict[str, Any]) -> str | None:
    nilai: dict[str, str] = {}
    for rdn in sertifikat.get("issuer", ()):
        for kunci, isi in rdn:
            nilai.setdefault(kunci, isi)
    return nilai.get("organizationName") or nilai.get("commonName")


def _tanggal(teks: str) -> datetime:
    return datetime.fromtimestamp(ssl.cert_time_to_seconds(teks), UTC)


async def _tutup(writer: Any) -> None:
    try:
        writer.close()
        async with asyncio.timeout(BATAS_WAKTU_TUTUP):
            await writer.wait_closed()
    except Exception:  # noqa: BLE001  # penutupan koneksi tidak boleh menggagalkan hasil
        return


async def periksa_tls(
    host: str,
    port: int = 443,
    sambung: Sambung | None = None,
    resolver_ip: Resolver = resolve_dns,
) -> InfoTls:
    """Handshake TLS ke ``host`` setelah lolos ``resolve_aman`` (pelindung SSRF).

    Tidak pernah melempar exception: penolakan SSRF dan galat jaringan menghasilkan
    ``valid=None`` dengan alasan, sertifikat bermasalah menghasilkan ``valid=False``.
    """
    sambung = sambung or asyncio.open_connection
    if port not in PORT_DIIZINKAN:
        return InfoTls(valid=None, alasan_tidak_valid="Port tidak lazim")
    host = host.strip()
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    try:
        daftar_ip = await resolve_aman(host, resolver_ip)
    except AlamatDitolak as ditolak:
        return InfoTls(valid=None, alasan_tidak_valid=ditolak.alasan)

    nama = host.strip().rstrip(".")
    if not nama.isascii():
        nama = nama.encode("idna").decode("ascii")

    konteks = ssl.create_default_context()
    writer: Any = None
    try:
        async with asyncio.timeout(BATAS_WAKTU_TLS):
            _, writer = await sambung(str(daftar_ip[0]), port, ssl=konteks, server_hostname=nama)
            sertifikat = writer.get_extra_info("ssl_object").getpeercert()
    except ssl.SSLCertVerificationError as galat:
        return InfoTls(valid=False, alasan_tidak_valid=_alasan_verifikasi(galat))
    except TimeoutError:
        return InfoTls(valid=None, alasan_tidak_valid="Situs terlalu lama menjawab")
    except (ssl.SSLError, OSError):
        return InfoTls(valid=None, alasan_tidak_valid="Tidak bisa membuat sambungan aman")
    finally:
        if writer is not None:
            await _tutup(writer)

    if not sertifikat:
        return InfoTls(valid=None, alasan_tidak_valid="Sertifikat tidak bisa dibaca")
    try:
        mulai = _tanggal(sertifikat["notBefore"])
        sampai = _tanggal(sertifikat["notAfter"])
    except (KeyError, ValueError):
        return InfoTls(valid=None, alasan_tidak_valid="Tanggal sertifikat tidak bisa dibaca")
    umur = max(0, (datetime.now(UTC) - mulai).days)
    return InfoTls(
        valid=True,
        penerbit=_penerbit(sertifikat),
        berlaku_mulai=mulai,
        berlaku_sampai=sampai,
        umur_sertifikat_hari=umur,
    )


# ---------------------------------------------------------------- Umur domain (RDAP)


@dataclass
class InfoUmur:
    hari: int | None
    tanggal_daftar: datetime | None = None
    sumber: str | None = None
    galat: str | None = None


def _tidak_tersedia(alasan: str | None = None) -> InfoUmur:
    galat = PESAN_UMUR_TIDAK_ADA if alasan is None else f"{PESAN_UMUR_TIDAK_ADA} ({alasan})"
    return InfoUmur(hari=None, galat=galat)


async def _baca_terbatas(respons: httpx.Response) -> bytes | None:
    """Baca body paling banyak ``MAKS_BYTE_RDAP``; ``None`` jika melebihi batas."""
    potongan: list[bytes] = []
    total = 0
    async for bagian in respons.aiter_bytes():
        total += len(bagian)
        if total > MAKS_BYTE_RDAP:
            return None
        potongan.append(bagian)
    return b"".join(potongan)


def _tanggal_registrasi(data: Any) -> datetime | None:
    if not isinstance(data, dict):
        return None
    for peristiwa in data.get("events") or []:
        if isinstance(peristiwa, dict) and peristiwa.get("eventAction") == "registration":
            try:
                waktu = datetime.fromisoformat(str(peristiwa.get("eventDate")))
            except ValueError:
                return None
            return waktu if waktu.tzinfo else waktu.replace(tzinfo=UTC)
    return None


async def umur_domain(domain: str, klien: httpx.AsyncClient) -> InfoUmur:
    """Umur domain dari RDAP, dibatasi ``BATAS_WAKTU_RDAP`` detik (lihat ``_umur_domain``)."""
    try:
        async with asyncio.timeout(BATAS_WAKTU_RDAP):
            return await _umur_domain(domain, klien)
    except TimeoutError:
        return _tidak_tersedia("registri terlalu lama menjawab")


async def _umur_domain(domain: str, klien: httpx.AsyncClient) -> InfoUmur:
    """Umur domain dari RDAP (``rdap.org``, lalu registri lewat redirect manual).

    ``klien`` wajib dari ``buat_klien`` agar setiap hop (termasuk redirect ke registri)
    melewati pelindung SSRF. ``[placeholder: ketersediaan RDAP untuk domain .id (PANDI)]``.
    """
    nama = domain.strip().rstrip(".").lower()
    if not nama or "." not in nama:
        return _tidak_tersedia("bukan nama domain")
    try:
        nama = nama.encode("idna").decode("ascii")
    except UnicodeError:
        return _tidak_tersedia("nama domain tidak valid")

    url = URL_RDAP + quote(nama, safe="")
    pengalihan = 0
    try:
        while True:
            async with klien.stream(
                "GET",
                url,
                headers={"Accept": "application/rdap+json", "Accept-Encoding": "identity"},
            ) as respons:
                if respons.status_code in STATUS_REDIRECT and respons.headers.get("location"):
                    if pengalihan >= MAKS_PENGALIHAN_RDAP:
                        return _tidak_tersedia("terlalu banyak pengalihan")
                    pengalihan += 1
                    url = urljoin(url, respons.headers["location"])
                    continue
                if respons.status_code == 404:
                    return _tidak_tersedia()
                if respons.status_code != 200:
                    return _tidak_tersedia(f"registri menjawab {respons.status_code}")
                try:
                    panjang = int(respons.headers.get("content-length", "0"))
                except ValueError:
                    panjang = 0
                if panjang > MAKS_BYTE_RDAP:
                    return _tidak_tersedia("jawaban registri terlalu besar")
                isi = await _baca_terbatas(respons)
                break
    except AlamatDitolak:
        return _tidak_tersedia("tujuan ditolak")
    except (httpx.HTTPError, httpx.InvalidURL, ValueError):
        return _tidak_tersedia("registri tidak terjangkau")

    if isi is None:
        return _tidak_tersedia("jawaban registri terlalu besar")
    try:
        data = json.loads(isi)
    except ValueError:
        return _tidak_tersedia("jawaban registri tidak terbaca")
    daftar = _tanggal_registrasi(data)
    if daftar is None:
        return _tidak_tersedia()
    return InfoUmur(
        hari=max(0, (datetime.now(UTC) - daftar).days),
        tanggal_daftar=daftar,
        sumber=urlsplit(url).hostname,
    )
