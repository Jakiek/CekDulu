"""Aplikasi FastAPI CekDulu: perakitan route, middleware keamanan, dan model teks."""

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.keamanan_http import (
    pasang_batas_unggahan,
    pasang_filter_log,
    pasang_header,
    pasang_keamanan,
    pembatas_bawaan,
)
from app.ml.model import ModelTidakDitemukan, muat_model
from app.routes import DIR_APP, adalah_htmx, templates
from app.routes import bersama as rute_bersama
from app.routes import halaman as rute_halaman
from app.services.gambar_qr import tutup_pekerja

logger = logging.getLogger(__name__)


def muat_model_aplikasi():
    """Muat model dari `MODEL_PATH`; tanpa model aplikasi tetap berjalan (putusan dari tautan)."""
    path = Path(os.environ.get("MODEL_PATH") or rute_halaman.PATH_MODEL_BAWAAN)
    try:
        model = muat_model(path)
    except ModelTidakDitemukan:
        logger.warning("Model teks belum ada di %s; aplikasi berjalan tanpa model", path)
        return None
    except Exception as galat:  # noqa: BLE001  # model rusak tidak boleh menjatuhkan aplikasi
        logger.warning("Model teks gagal dimuat (%s); berjalan tanpa model", type(galat).__name__)
        return None
    logger.info("Model teks %s (%s) dimuat", model.versi, model.algoritma)
    return model


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    pasang_filter_log()
    app.state.model = muat_model_aplikasi()
    yield
    tutup_pekerja()  # hentikan proses anak pembaca QR


app = FastAPI(title="CekDulu", lifespan=lifespan)
app.state.model = None
app.mount("/static", StaticFiles(directory=DIR_APP / "static"), name="static")
app.include_router(rute_halaman.router)
app.include_router(rute_bersama.router)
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
