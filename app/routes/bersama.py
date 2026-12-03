"""Bagikan ke keluarga: `POST /bagikan` dan halaman `GET /h/{token}` (rancangan §7).

Keterbatasan hitungan: `jumlah_dibuka` naik untuk setiap GET yang valid, termasuk crawler
pratinjau WhatsApp yang mengambil halaman saat tautan ditempel. Jadi angkanya bukan jumlah
manusia yang membuka. HEAD tidak menaikkan hitungan.

Token tidak pernah dicatat: access log memakai `SamarkanTokenLog`, dan halaman ini mengirim
`Referrer-Policy: no-referrer`, `Cache-Control: no-store`, serta `X-Robots-Tag: noindex`.
"""

from __future__ import annotations

import logging
import os
import re
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import ambil_sesi
from app.models import HasilBersama, Pemeriksaan
from app.routes import adalah_htmx, templates
from app.routes.halaman import BodyTerlaluBesar, baca_form, hash_sesi_dari_request
from app.services.bersama import PANJANG_TOKEN, buat_hasil_bersama, buka_hasil_bersama, hash_token
from app.services.putusan import DISCLAIMER, PENENANG, TINDAKAN

logger = logging.getLogger(__name__)
router = APIRouter()
SesiDB = Annotated[AsyncSession, Depends(ambil_sesi)]

# [placeholder: pastikan format wa.me/?text= masih berlaku dan pratinjau Open Graph tampil di WA]
URL_WA = "https://wa.me/?text="
HEADER_BERSAMA = {
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex",
}
_POLA_TOKEN = re.compile(rf"[A-Za-z0-9_-]{{{PANJANG_TOKEN}}}")
KELAS_TINGKAT = {"aman": "aman", "waspada": "waspada", "bahaya": "bahaya"}
IKON_TINGKAT = {"aman": "✓", "waspada": "!", "bahaya": "✕"}


def _tidak_ditemukan(request: Request, status_code: int, judul: str, pesan: str) -> Response:
    return templates.TemplateResponse(
        request,
        "bersama_tidak_ada.html",
        {"judul": judul, "pesan": pesan},
        status_code=status_code,
        headers=HEADER_BERSAMA,
    )


class BaseUrlTidakDiatur(RuntimeError):
    """Di produksi `BASE_URL_PUBLIK` wajib ada; header Host tidak boleh dipercaya."""


def _basis_url(request: Request) -> str:
    """Alamat dasar tautan Bagikan.

    `BASE_URL_PUBLIK` diutamakan. Tanpa itu, di `LINGKUNGAN=produksi` gagal (header Host bisa
    dipalsukan sehingga tautan menunjuk ke situs lain); di pengembangan memakai `base_url`.
    """
    publik = os.environ.get("BASE_URL_PUBLIK")
    if publik:
        return publik.rstrip("/")
    if os.environ.get("LINGKUNGAN", "").lower() == "produksi":
        logger.error("BASE_URL_PUBLIK belum diatur padahal LINGKUNGAN=produksi")
        raise BaseUrlTidakDiatur("BASE_URL_PUBLIK belum diatur")
    return str(request.base_url).rstrip("/")


def _kalimat_wa(ringkasan: dict[str, Any], tautan: str) -> str:
    judul = str(ringkasan.get("judul", "")).strip()
    return f"Aku cek pesan ini di CekDulu. Hasilnya: {judul}. Lihat penjelasannya di sini: {tautan}"


def _uuid_atau_none(nilai: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(nilai)
    except ValueError:
        return None


@router.post("/bagikan", response_class=HTMLResponse)
async def bagikan(request: Request, sesi: SesiDB) -> Response:
    sesi_hash = hash_sesi_dari_request(request)
    try:
        pemeriksaan_id = (await baca_form(request)).get("pemeriksaan_id", "")
    except BodyTerlaluBesar:
        pemeriksaan_id = ""
    id_ = _uuid_atau_none(pemeriksaan_id)
    ringkasan = None
    if sesi_hash is not None and id_ is not None:
        # Hanya pemeriksaan milik sesi pemanggil; selain itu sama dengan "tidak ada" (404).
        ringkasan = await sesi.scalar(
            select(Pemeriksaan.ringkasan).where(
                Pemeriksaan.id == id_, Pemeriksaan.sesi_hash == sesi_hash
            )
        )
    if ringkasan is None:
        pesan = "Hasil pemeriksaan ini tidak ditemukan. Coba cek ulang pesannya."
        if adalah_htmx(request):
            return templates.TemplateResponse(
                request, "_galat.html", {"pesan": pesan}, status_code=404
            )
        return _tidak_ditemukan(request, 404, "Hasil tidak ditemukan", pesan)
    basis = _basis_url(request)  # sebelum menulis ke DB: gagal konfigurasi tidak meninggalkan baris
    token = await buat_hasil_bersama(sesi, id_, ringkasan)
    tautan = f"{basis}/h/{token}"
    konteks = {
        "tautan": tautan,
        "tautan_wa": URL_WA + quote(_kalimat_wa(ringkasan, tautan), safe=""),
    }
    templat = "_bagikan.html" if adalah_htmx(request) else "bagikan.html"
    return templates.TemplateResponse(
        request, templat, konteks, headers={"Cache-Control": "no-store"}
    )


async def _intip(sesi: AsyncSession, token: str) -> str:
    """Status tautan tanpa menaikkan hitungan: ok, kedaluwarsa, atau tidak_ada (untuk HEAD)."""
    if not _POLA_TOKEN.fullmatch(token):
        return "tidak_ada"
    kedaluwarsa = await sesi.scalar(
        select(HasilBersama.kedaluwarsa_pada).where(HasilBersama.token_hash == hash_token(token))
    )
    if kedaluwarsa is None:
        return "tidak_ada"
    return "ok" if kedaluwarsa >= datetime.now(UTC) else "kedaluwarsa"


@router.api_route("/h/{token}", methods=["GET", "HEAD"], response_class=HTMLResponse)
async def buka_bersama(request: Request, token: str, sesi: SesiDB) -> Response:
    if request.method == "HEAD":
        status = await _intip(sesi, token)
        kode = {"ok": 200, "kedaluwarsa": 410, "tidak_ada": 404}[status]
        return Response(status_code=kode, media_type="text/html", headers=HEADER_BERSAMA)

    hasil = await buka_hasil_bersama(sesi, token)
    if hasil.status == "kedaluwarsa":
        return _tidak_ditemukan(
            request, 410, "Tautan sudah kedaluwarsa", "Tautan ini sudah tidak berlaku (7 hari)."
        )
    if hasil.status != "ok" or hasil.ringkasan is None:
        return _tidak_ditemukan(
            request, 404, "Tautan tidak ditemukan", "Tautan ini tidak ditemukan atau salah ketik."
        )
    r = hasil.ringkasan
    tingkat = KELAS_TINGKAT.get(str(r.get("tingkat")), "waspada")
    return templates.TemplateResponse(
        request,
        "bersama.html",
        {
            "r": r,
            "kelas": tingkat,
            "ikon": IKON_TINGKAT[tingkat],
            "penenang": PENENANG[tingkat],
            "tindakan": TINDAKAN[tingkat],
            "domain": [d for d in r.get("domain_tersamar", []) if isinstance(d, str)],
            "disclaimer": DISCLAIMER,
        },
        headers=HEADER_BERSAMA,
    )
