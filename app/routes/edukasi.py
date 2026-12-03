"""Edukasi modus penipuan (P4): `GET /edukasi` dan `GET /edukasi/{id}`.

Isi artikel disimpan di kolom `isi` sebagai JSON berstruktur (ringkasan, ciri,
yang_harus_dilakukan, sumber), bukan HTML. Templat merendernya dengan autoescape; tidak ada
`|safe`. Rujukan `{id}` boleh berupa nomor artikel atau nama modus (misalnya `apk`) agar tautan
dari halaman lain stabil.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.db import ambil_sesi
from app.models import ArtikelEdukasi
from app.routes import templates

router = APIRouter()
SesiDB = Annotated[AsyncSession, Depends(ambil_sesi)]

IKON_MODUS = {
    "apk": "pesan",
    "qris": "qr",
    "lowongan": "koper",
    "investasi": "uang-coret",
    "judol": "dadu",
    "hadiah": "hadiah",
}
IKON_BAWAAN = "info"
SKEMA_AMAN = "https://"
ARTIKEL_APK = "apk"


@dataclass
class IsiArtikel:
    ringkasan: str = ""
    ciri: list[str] = field(default_factory=list)
    yang_harus_dilakukan: list[str] = field(default_factory=list)
    sumber: list[dict[str, str]] = field(default_factory=list)


def _daftar_teks(nilai: object) -> list[str]:
    return [x for x in nilai if isinstance(x, str)] if isinstance(nilai, list) else []


def baca_isi(teks: str) -> IsiArtikel:
    """Urai kolom `isi`; bentuk yang tidak dikenal menjadi bagian kosong, bukan galat.

    Tautan sumber hanya diterima jika berskema https (menolak `javascript:` dan sejenisnya).
    """
    try:
        data = json.loads(teks)
    except ValueError:
        return IsiArtikel()
    if not isinstance(data, dict):
        return IsiArtikel()
    sumber: list[dict[str, str]] = []
    mentah = data.get("sumber")
    for s in mentah if isinstance(mentah, list) else []:
        if (
            isinstance(s, dict)
            and isinstance(s.get("nama"), str)
            and isinstance(s.get("url"), str)
            and s["url"].startswith(SKEMA_AMAN)
        ):
            sumber.append({"nama": s["nama"], "url": s["url"]})
    ringkasan = data.get("ringkasan")
    return IsiArtikel(
        ringkasan=ringkasan if isinstance(ringkasan, str) else "",
        ciri=_daftar_teks(data.get("ciri")),
        yang_harus_dilakukan=_daftar_teks(data.get("yang_harus_dilakukan")),
        sumber=sumber,
    )


def _ikon(modus: str) -> str:
    return IKON_MODUS.get(modus, IKON_BAWAAN)


@router.get("/edukasi", response_class=HTMLResponse)
async def daftar_edukasi(request: Request, sesi: SesiDB) -> Response:
    artikel = (
        await sesi.scalars(
            select(ArtikelEdukasi)
            .where(ArtikelEdukasi.diterbitkan.is_(True))
            .order_by(ArtikelEdukasi.id)
        )
    ).all()
    kartu = [
        {
            "id": a.id,
            "judul": a.judul,
            "ikon": _ikon(a.modus),
            "ringkasan": baca_isi(a.isi).ringkasan,
        }
        for a in artikel
    ]
    return templates.TemplateResponse(request, "edukasi.html", {"kartu": kartu})


@router.get("/edukasi/{rujukan}", response_class=HTMLResponse)
async def artikel_edukasi(request: Request, rujukan: str, sesi: SesiDB) -> Response:
    kondisi = ArtikelEdukasi.diterbitkan.is_(True)
    if rujukan.isascii() and rujukan.isdigit() and len(rujukan) <= 9:
        kondisi = kondisi & (ArtikelEdukasi.id == int(rujukan))
    else:
        kondisi = kondisi & (ArtikelEdukasi.modus == rujukan)
    a = await sesi.scalar(select(ArtikelEdukasi).where(kondisi))
    if a is None:
        raise StarletteHTTPException(404)
    return templates.TemplateResponse(
        request,
        "edukasi_artikel.html",
        {"judul": a.judul, "ikon": _ikon(a.modus), "isi": baca_isi(a.isi)},
    )
