"""Mengikuti rantai redirect secara manual (rancangan §5, "Rantai redirect").

Setiap hop dikirim lewat klien dari ``jaringan_aman.buat_klien``, jadi pengecekan SSRF
berlaku di setiap lompatan. Body respons tidak pernah dibaca: yang dipakai hanya status
dan header.

Keterbatasan: redirect lewat ``<meta refresh>`` atau JavaScript tidak diikuti, karena itu
butuh membaca isi halaman. Rantai yang berakhir di halaman seperti itu terlihat "bersih".
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urljoin

import httpx

from app.services.jaringan_aman import AlamatDitolak

# Sumber: rancangan §5 (maks 5 hop) dan brief P1 Fase 2 (batas total 10 detik).
MAKS_LOMPATAN = 5
BATAS_WAKTU_TOTAL = 10.0

STATUS_REDIRECT = frozenset({301, 302, 303, 307, 308})
# 400/403/404 ikut: CDN/S3 dengan URL bertanda tangan sering menolak HEAD (keputusan orchestrator).
STATUS_HEAD_DITOLAK = frozenset({400, 403, 404, 405, 501})
HEADER_DISIMPAN = ("content-type", "content-disposition", "content-length", "location")


@dataclass(frozen=True)
class Lompatan:
    url: str
    status: int
    ip: str | None


@dataclass
class HasilRantai:
    """Hasil mengikuti rantai.

    ``url_akhir``, ``status_akhir``, dan ``header_akhir`` berasal dari respons terakhir
    yang benar-benar diterima. Jika sebuah hop ditolak (``ditolak``), tujuan yang ditolak
    itu tidak ikut tercatat di sini.
    """

    url_awal: str
    lompatan: list[Lompatan] = field(default_factory=list)
    url_akhir: str = ""
    status_akhir: int | None = None
    header_akhir: dict[str, str] = field(default_factory=dict)
    metode_akhir: Literal["HEAD", "GET"] = "HEAD"
    galat: str | None = None
    ditolak: str | None = None


async def _ambil_header(
    klien: httpx.AsyncClient, metode: Literal["HEAD", "GET"], url: str
) -> httpx.Response:
    """Kirim satu request dan tutup respons setelah header diterima (body tidak dibaca)."""
    async with klien.stream(metode, url) as respons:
        return respons


async def _satu_hop(
    klien: httpx.AsyncClient, url: str
) -> tuple[httpx.Response, Literal["HEAD", "GET"]]:
    """HEAD dulu; jika server menolak atau protokolnya gagal, ulangi dengan GET stream."""
    try:
        respons = await _ambil_header(klien, "HEAD", url)
    except httpx.RemoteProtocolError:
        return await _ambil_header(klien, "GET", url), "GET"
    if respons.status_code in STATUS_HEAD_DITOLAK:
        return await _ambil_header(klien, "GET", url), "GET"
    return respons, "HEAD"


async def _jalankan(
    url: str, klien: httpx.AsyncClient, maks_lompatan: int, hasil: HasilRantai
) -> None:
    saat_ini = url
    pengalihan = 0
    while True:
        try:
            respons, metode = await _satu_hop(klien, saat_ini)
        except AlamatDitolak as ditolak:
            hasil.ditolak = ditolak.alasan
            return
        except httpx.TimeoutException:
            hasil.galat = "Server tujuan terlalu lama menjawab"
            return
        except httpx.InvalidURL:
            hasil.galat = "Alamat pengalihan tidak valid"
            return
        except httpx.HTTPError:
            hasil.galat = "Tidak bisa terhubung ke server tujuan"
            return

        ip = respons.extensions.get("ip_terhubung")
        hasil.lompatan.append(Lompatan(saat_ini, respons.status_code, ip))
        hasil.url_akhir = saat_ini
        hasil.status_akhir = respons.status_code
        hasil.metode_akhir = metode
        hasil.header_akhir = {
            nama: respons.headers[nama] for nama in HEADER_DISIMPAN if nama in respons.headers
        }

        tujuan = respons.headers.get("location", "").strip()
        if respons.status_code not in STATUS_REDIRECT or not tujuan:
            return
        if pengalihan >= maks_lompatan:
            hasil.galat = "Terlalu banyak pengalihan"
            return
        pengalihan += 1
        try:
            saat_ini = urljoin(saat_ini, tujuan)
        except ValueError:
            hasil.galat = "Alamat pengalihan tidak valid"
            return


async def ikuti_rantai(
    url: str,
    klien: httpx.AsyncClient,
    maks_lompatan: int = MAKS_LOMPATAN,
    batas_waktu_total: float = BATAS_WAKTU_TOTAL,
) -> HasilRantai:
    """Ikuti redirect satu per satu dan kembalikan ``HasilRantai``.

    ``maks_lompatan`` adalah jumlah pengalihan yang boleh diikuti; pengalihan ke-
    ``maks_lompatan + 1`` menghasilkan ``galat``. Penolakan SSRF, timeout, dan error
    jaringan tidak melempar exception, hanya mengisi ``ditolak`` atau ``galat``.
    """
    hasil = HasilRantai(url_awal=url, url_akhir=url)
    try:
        async with asyncio.timeout(batas_waktu_total):
            await _jalankan(url, klien, maks_lompatan, hasil)
    except TimeoutError:
        hasil.galat = "Pemeriksaan tautan melewati batas waktu"
    return hasil
