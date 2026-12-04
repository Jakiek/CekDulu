"""Halaman Statistik (P2, rancangan §11 Fase 7): angka anonim dari Azure Function + Cosmos DB.

Fitur mati bila `STATISTIK_URL_BACA` kosong. Bila Function tidak bisa dihubungi halaman tetap
200 dengan pesan ramah, bukan 500.
"""

from __future__ import annotations

from fastapi import APIRouter, Request, Response
from fastapi.responses import HTMLResponse

from app.routes import templates
from app.services import statistik as layanan

router = APIRouter()


@router.get("/statistik", response_class=HTMLResponse)
async def halaman_statistik(request: Request) -> Response:
    konteks: dict[str, object] = {"keadaan": "nonaktif", "ringkasan": None}
    if layanan.konfigurasi().url_baca:
        dokumen = await layanan.ambil_statistik()
        if dokumen is None:
            konteks["keadaan"] = "tidak_tersedia"
        else:
            ringkasan = layanan.ringkas_statistik(dokumen, layanan.hari_ini_utc())
            konteks["ringkasan"] = ringkasan
            konteks["keadaan"] = "ada" if ringkasan.ada_data else "kosong"
    return templates.TemplateResponse(request, "statistik.html", konteks)
