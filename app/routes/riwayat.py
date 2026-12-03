"""Riwayat saya (P8): daftar cek pada browser ini, lewat cookie sesi `cekdulu_sesi`.

Yang tampil hanya `ringkasan` aman (tingkat, judul, domain tersamar); teks pesan memang tidak
pernah disimpan. "Hapus riwayat" mengosongkan `sesi_hash` pada pemeriksaan milik sesi itu, jadi
data statistik tetap ada tetapi tidak lagi terhubung ke browser ini.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db import ambil_sesi
from app.format_id import waktu_indonesia
from app.models import Pemeriksaan
from app.routes import templates
from app.routes.asal import asal_sama
from app.routes.halaman import NAMA_TINGKAT, hash_sesi_dari_request

router = APIRouter()
SesiDB = Annotated[AsyncSession, Depends(ambil_sesi)]

HARI_RIWAYAT = 30
BARIS_MAKS = 50
HEADER = {"Cache-Control": "no-store"}
NAMA_JENIS = {"pesan": "Pesan", "tautan": "Tautan", "gambar_qr": "Gambar QR"}
IKON_JENIS = {"pesan": "pesan", "tautan": "tautan-putus", "gambar_qr": "qr"}
IKON_TINGKAT = {"aman": "perisai-centang", "waspada": "perisai-tanda-seru", "bahaya": "perisai-x"}
DOMAIN_MAKS_TAMPIL = 3
PESAN_TIDAK_TERSEDIA = "Hasil tidak tersedia"


@dataclass
class BarisRiwayat:
    waktu: str
    jenis: str
    ikon_jenis: str
    judul: str
    kelas: str | None = None  # None: tanpa tingkat (kartu QRIS atau ringkasan tidak ada)
    nama_tingkat: str | None = None
    ikon_tingkat: str | None = None
    domain: list[str] = field(default_factory=list)


def _baris(p: Pemeriksaan) -> BarisRiwayat:
    dasar: dict[str, Any] = {
        "waktu": waktu_indonesia(p.waktu),
        "jenis": NAMA_JENIS.get(p.jenis, p.jenis),
        "ikon_jenis": IKON_JENIS.get(p.jenis, "pesan"),
    }
    r = p.ringkasan if isinstance(p.ringkasan, dict) else None
    tingkat = r.get("tingkat") if r else None
    judul = r.get("judul") if r else None
    if tingkat in IKON_TINGKAT and isinstance(judul, str) and judul.strip():
        domain = r.get("domain_tersamar") if r else None
        return BarisRiwayat(
            **dasar,
            judul=judul,
            kelas=tingkat,
            nama_tingkat=NAMA_TINGKAT[tingkat][1],
            ikon_tingkat=IKON_TINGKAT[tingkat],
            domain=[d for d in domain if isinstance(d, str)][:DOMAIN_MAKS_TAMPIL]
            if isinstance(domain, list)
            else [],
        )
    for qr in p.hasil_qr:
        if qr.jenis_isi == "qris" and qr.qris_merchant:
            return BarisRiwayat(**dasar, judul=f"Kode QRIS: {qr.qris_merchant}")
    return BarisRiwayat(**dasar, judul=PESAN_TIDAK_TERSEDIA)


async def ambil_riwayat(
    sesi: AsyncSession, sesi_hash: str, sekarang: datetime | None = None
) -> list[BarisRiwayat]:
    """Pemeriksaan milik sesi ini dalam 30 hari terakhir: paling banyak 50, terbaru di atas."""
    batas = (sekarang or datetime.now(UTC)) - timedelta(days=HARI_RIWAYAT)
    hasil = await sesi.scalars(
        select(Pemeriksaan)
        .where(Pemeriksaan.sesi_hash == sesi_hash, Pemeriksaan.waktu >= batas)
        .options(selectinload(Pemeriksaan.hasil_qr))
        .order_by(Pemeriksaan.waktu.desc(), Pemeriksaan.id)
        .limit(BARIS_MAKS)
    )
    return [_baris(p) for p in hasil.all()]


@router.get("/riwayat", response_class=HTMLResponse)
async def riwayat(request: Request, sesi: SesiDB) -> Response:
    sesi_hash = hash_sesi_dari_request(request)
    baris = await ambil_riwayat(sesi, sesi_hash) if sesi_hash else []
    return templates.TemplateResponse(
        request,
        "riwayat.html",
        {
            "baris": baris,
            "dihapus": request.query_params.get("hapus") == "ok",
            "hari": HARI_RIWAYAT,
            "baris_maks": BARIS_MAKS,
        },
        headers=HEADER,
    )


@router.get("/riwayat/hapus", response_class=HTMLResponse)
async def konfirmasi_hapus(request: Request) -> Response:
    """Halaman konfirmasi (tanpa mengubah data); penghapusan hanya lewat POST."""
    return templates.TemplateResponse(request, "riwayat_hapus.html", {}, headers=HEADER)


@router.post("/riwayat/hapus", response_class=HTMLResponse)
async def hapus_riwayat(request: Request, sesi: SesiDB) -> Response:
    if not asal_sama(request):
        return templates.TemplateResponse(
            request,
            "galat.html",
            {"judul": "Permintaan ditolak", "pesan": "Coba lagi dari halaman Riwayat."},
            status_code=403,
            headers=HEADER,
        )
    sesi_hash = hash_sesi_dari_request(request)
    if sesi_hash:
        await sesi.execute(
            update(Pemeriksaan).where(Pemeriksaan.sesi_hash == sesi_hash).values(sesi_hash=None)
        )
        await sesi.commit()
    return RedirectResponse("/riwayat?hapus=ok", status_code=303, headers=HEADER)
