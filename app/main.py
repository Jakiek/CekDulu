"""Aplikasi FastAPI CekDulu: perakitan route, middleware keamanan, dan model teks."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.config import demo_aktif
from app.db import buka_sesi
from app.keamanan_http import (
    pasang_batas_unggahan,
    pasang_filter_log,
    pasang_header,
    pasang_keamanan,
    pembatas_bawaan,
)
from app.routes import DIR_APP, adalah_htmx, templates
from app.routes import admin as rute_admin
from app.routes import admin_model as rute_admin_model
from app.routes import admin_moderasi as rute_admin_moderasi
from app.routes import bersama as rute_bersama
from app.routes import demo as rute_demo
from app.routes import edukasi as rute_edukasi
from app.routes import halaman as rute_halaman
from app.routes import laporan as rute_laporan
from app.routes import riwayat as rute_riwayat
from app.routes import statistik as rute_statistik
from app.services.gambar_qr import tutup_pekerja
from app.services.versi_model import buat_penyedia, pemanasan

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    pasang_filter_log()
    # Model teks mengikuti versi aktif di DB (cache per proses, dicek ulang tiap ~15 detik);
    # `app.state.model` tetap berisi model yang sedang dipakai agar kode lain tidak rusak.
    penyedia = buat_penyedia(app.state, buka_sesi)
    app.state.penyedia_model = penyedia
    await pemanasan(penyedia)
    yield
    app.state.penyedia_model = None
    tutup_pekerja()  # hentikan proses anak pembaca QR


def pasang_rute_demo(aplikasi: FastAPI) -> None:
    """Daftarkan tautan demo APK hanya bila ``DEMO_MODE=1``; selain itu tidak terdaftar (404)."""
    if demo_aktif():
        aplikasi.include_router(rute_demo.router)


app = FastAPI(title="CekDulu", lifespan=lifespan)
app.state.model = None
app.state.penyedia_model = None
app.mount("/static", StaticFiles(directory=DIR_APP / "static"), name="static")
app.include_router(rute_halaman.router)
app.include_router(rute_bersama.router)
app.include_router(rute_admin.router)
app.include_router(rute_admin_model.router)
app.include_router(rute_admin_moderasi.router)
app.include_router(rute_riwayat.router)
app.include_router(rute_edukasi.router)
app.include_router(rute_laporan.router)
app.include_router(rute_statistik.router)
pasang_rute_demo(app)
pasang_keamanan(app, pembatas_bawaan())
pasang_batas_unggahan(app)  # sesudah pasang_keamanan: lapisan paling luar


def _halaman_galat(
    request: Request,
    status_code: int,
    judul: str,
    pesan: str,
    headers: dict[str, str] | None = None,
) -> Response:
    templat = "_galat.html" if adalah_htmx(request) else "galat.html"
    respons = templates.TemplateResponse(
        request,
        templat,
        {"judul": judul, "pesan": pesan},
        status_code=status_code,
        headers=headers,
    )
    pasang_header(request.url.path, respons)
    return respons


@app.exception_handler(StarletteHTTPException)
async def galat_http(request: Request, galat: StarletteHTTPException) -> Response:
    if galat.status_code == 404:
        return _halaman_galat(request, 404, "Halaman tidak ditemukan", "Halaman itu tidak ada.")
    if galat.status_code == 405:
        return _halaman_galat(
            request,
            405,
            "Cara akses tidak didukung",
            "Coba dari halaman utama.",
            headers=dict(galat.headers or {}),  # termasuk `Allow`
        )
    return _halaman_galat(
        request, galat.status_code, "Terjadi masalah", "Coba lagi nanti.", dict(galat.headers or {})
    )


@app.exception_handler(Exception)
async def galat_server(request: Request, galat: Exception) -> Response:
    # Tanpa detail galat: tidak ada teks pengguna atau jejak yang bocor ke halaman.
    logger.error("Galat tak tertangani di %s (%s)", request.method, type(galat).__name__)
    return _halaman_galat(
        request, 500, "Maaf, ada gangguan", "Terjadi masalah di server. Coba lagi sebentar lagi."
    )
