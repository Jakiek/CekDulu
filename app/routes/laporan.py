"""Laporan pengguna (W4): `GET /laporan/form` dan `POST /laporan` (rancangan §3, §8).

Teks pesan cek biasa tidak disimpan, jadi pengguna mengirim ulang teksnya dengan persetujuan
eksplisit. Yang tersimpan hanya teks tersamarkan (`saring_data_pribadi`); teks asli tidak masuk
DB, log, maupun pesan galat. Balasan menampilkan teks yang benar-benar tersimpan.

Pertahanan POST: batas laju per IP (`MiddlewareKeamanan`, aturan "laporan"), cek `Origin`/
`Referer`, persetujuan wajib (constraint DB `persetujuan = true` sebagai jaring kedua), batas
ukuran body form, dan label dari daftar tertutup.
"""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import HTMLResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import ambil_sesi
from app.routes import adalah_htmx, templates
from app.routes.asal import asal_sama
from app.routes.halaman import BodyTerlaluBesar, baca_form
from app.services import laporan as layanan
from app.services.pemeriksaan import PANJANG_TEKS_MAKS

logger = logging.getLogger(__name__)
router = APIRouter()
SesiDB = Annotated[AsyncSession, Depends(ambil_sesi)]

HEADER = {"Cache-Control": "no-store"}


def _konteks_form(**tambahan: Any) -> dict[str, Any]:
    return {
        "teks": "",
        "label_usulan": layanan.LABEL_BAWAAN,
        "galat": None,
        "batas_teks": PANJANG_TEKS_MAKS,
        "pilihan_label": layanan.NAMA_LABEL_USULAN,
        **tambahan,
    }


def _respons(
    request: Request, partial: str, konteks: dict[str, Any], status_code: int = 200
) -> Response:
    """HTMX: potongan HTML untuk wadah. Tanpa HTMX: halaman penuh (`laporan.html`)."""
    templat = partial if adalah_htmx(request) else "laporan.html"
    return templates.TemplateResponse(
        request,
        templat,
        {**konteks, "tampil": partial},
        status_code=status_code,
        headers=HEADER,
    )


def _galat_umum(request: Request, status_code: int, judul: str, pesan: str) -> Response:
    templat = "_galat.html" if adalah_htmx(request) else "galat.html"
    return templates.TemplateResponse(
        request, templat, {"judul": judul, "pesan": pesan}, status_code=status_code, headers=HEADER
    )


@router.get("/laporan/form", response_class=HTMLResponse)
async def formulir(request: Request) -> Response:
    """Formulir kosong. Teksnya diisi `app.js` dari kotak pesan di beranda, jika ada."""
    return _respons(request, "_laporan_form.html", _konteks_form())


@router.post("/laporan", response_class=HTMLResponse)
async def kirim(request: Request, sesi: SesiDB) -> Response:
    if not asal_sama(request):
        logger.warning("Laporan ditolak: Origin/Referer asing")
        return _galat_umum(request, 403, "Permintaan ditolak", "Coba lagi dari halaman CekDulu.")
    try:
        form = await baca_form(request)
    except BodyTerlaluBesar:
        return _galat_umum(request, 413, "Laporan terlalu besar", layanan.PESAN_TEKS_PANJANG)

    teks = form.get("teks", "")
    label = form.get("label_usulan", "")
    galat: str | None = None
    if form.get("persetujuan") != layanan.NILAI_PERSETUJUAN:
        galat = layanan.PESAN_BELUM_SETUJU
    else:
        try:
            hasil = await layanan.simpan_laporan(sesi, teks, label)
        except layanan.LaporanTidakValid as g:
            galat = str(g)
        except SQLAlchemyError as g:
            # Hanya jenis galat: pesan SQLAlchemy memuat parameter, yaitu teks laporan.
            logger.error("Laporan gagal disimpan (%s)", type(g).__name__)
            return _galat_umum(
                request,
                503,
                "Laporan belum bisa disimpan",
                "Ada gangguan di server. Coba lagi sebentar lagi.",
            )
    if galat is not None:
        # Kotak persetujuan sengaja tidak dicentang ulang: persetujuan harus diberikan lagi.
        konteks = _konteks_form(
            teks=teks,
            label_usulan=label if label in layanan.LABEL_SAH else layanan.LABEL_BAWAAN,
            galat=galat,
        )
        return _respons(request, "_laporan_form.html", konteks, status_code=422)

    logger.info("Laporan diterima label=%s baru=%s", label, hasil.baru)
    return _respons(
        request,
        "_laporan_terima.html",
        {"teks_tersimpan": hasil.teks_tersimpan, "baru": hasil.baru},
    )
