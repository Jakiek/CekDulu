"""Admin: Moderasi laporan pengguna (`/admin/moderasi`, rancangan §9).

Memakai `buat_router_admin()` (default-tolak): sesi Admin, cek asal, dan token CSRF berlaku di
semua route. Alur:
- GET: antrean `menunggu` (terlama di atas, 20 per halaman), ringkasan jumlah, dan tebakan model
  aktif sebagai pembanding.
- POST setujui: label akhir + teks (boleh disunting; disaring ulang) -> `data_latih_tambahan`.
  Teks identik dengan label sama tidak ditambah dua kali; dengan label lain ditolak (422).
- POST tolak: status `ditolak` dan teks dikosongkan.
- Galat DB: rollback, dicatat tanpa isi teks, dan Admin melihat pesan gagal (bukan traceback).
HTMX mengganti satu baris (`article`); tanpa JavaScript, form biasa dijawab redirect 303.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, Path, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import ambil_sesi
from app.format_id import waktu_indonesia
from app.models import Laporan
from app.routes import adalah_htmx, templates
from app.routes.admin import (
    AdminSaatIni,
    FormAdmin,
    buat_router_admin,
    konteks_admin,
    respons_ditolak,
)
from app.services import laporan as layanan
from app.services.privasi import ke_teks_model

logger = logging.getLogger(__name__)
router = buat_router_admin()
SesiDB = Annotated[AsyncSession, Depends(ambil_sesi)]

# Batas int4 kolom `laporan.id`; id di luar rentang dijawab 422 sebelum menyentuh DB.
ID_MAKS = 2_147_483_647
IdLaporan = Annotated[int, Path(ge=1, le=ID_MAKS)]

# Kode hasil di query `?hasil=` untuk fallback tanpa JavaScript. Hanya kunci ini yang dikenali,
# jadi tidak ada teks dari query yang tampil di halaman.
PESAN_HASIL = {
    "disetujui": "Laporan disetujui dan masuk data latih.",
    "ditolak": "Laporan ditolak dan teksnya dihapus.",
    "sudah": "Laporan itu sudah diproses (atau tidak ada). Tidak ada yang berubah.",
    "sudah_ada": (
        "Laporan disetujui. Teks yang sama dengan label yang sama sudah ada di data latih, "
        "jadi tidak ditambahkan lagi."
    ),
    "gagal": "Gagal menyimpan karena gangguan di server. Tidak ada yang berubah; coba lagi.",
}


@dataclass(frozen=True)
class Tebakan:
    nama_label: str
    persen: int


@dataclass
class BarisLaporan:
    id: int
    waktu: str
    teks: str  # teks tersamarkan yang tersimpan
    label_usulan: str
    nama_label_usulan: str
    tebakan: Tebakan | None
    # Isian form: label pilihan dan teks yang sedang disunting (beda dari `teks` saat galat).
    label_form: str
    teks_form: str
    galat: str | None = None


def _jalankan_model(model: Any, daftar: list[str]) -> list[Tebakan | None]:
    hasil: list[Tebakan | None] = []
    for teks in daftar:
        try:
            # Teks tersimpan memakai penanda ([tautan], [angka], ...); model mengenal tokennya.
            p = model.prediksi(ke_teks_model(teks))
            hasil.append(
                Tebakan(layanan.NAMA_LABEL_AKHIR.get(p.label, p.label), round(p.keyakinan * 100))
            )
        except Exception as galat:  # noqa: BLE001  # model rusak tidak boleh merusak antrean
            logger.warning("Tebakan model gagal (%s)", type(galat).__name__)
            hasil.append(None)
    return hasil


async def tebakan_model(request: Request, daftar: list[str]) -> list[Tebakan | None]:
    """Tebakan model aktif per teks; `None` jika model tidak ada atau gagal."""
    model = getattr(request.app.state, "model", None)
    if model is None or not daftar:
        return [None] * len(daftar)
    return await asyncio.to_thread(_jalankan_model, model, daftar)


def _baris(
    lap: Laporan, tebakan: Tebakan | None, *, label: str | None = None, teks: str | None = None
) -> BarisLaporan:
    return BarisLaporan(
        id=lap.id,
        waktu=waktu_indonesia(lap.waktu),
        teks=lap.teks_tersamarkan,
        label_usulan=lap.label_usulan,
        nama_label_usulan=layanan.NAMA_LABEL_USULAN.get(lap.label_usulan, lap.label_usulan),
        tebakan=tebakan,
        label_form=label if label in layanan.LABEL_SAH else lap.label_usulan,
        teks_form=lap.teks_tersamarkan if teks is None else teks,
    )


def _halaman_dari(request: Request, form: dict[str, str] | None = None) -> int:
    sumber = (form or {}).get("hal") or request.query_params.get("hal")
    return layanan.klem_halaman(sumber)


def _alihkan(halaman: int, hasil: str) -> Response:
    return RedirectResponse(f"/admin/moderasi?hal={halaman}&hasil={hasil}", status_code=303)


def _selesai(
    request: Request,
    laporan_id: int,
    kode: str,
    status_code: int = 200,
    jumlah: layanan.Jumlah | None = None,
) -> Response:
    """Pengganti baris. Dengan `jumlah`, respons memuat ringkasan baru (`hx-swap-oob`)."""
    return templates.TemplateResponse(
        request,
        "admin/_moderasi_selesai.html",
        {"laporan_id": laporan_id, "pesan": PESAN_HASIL[kode], "kode": kode, "jumlah": jumlah},
        status_code=status_code,
    )


async def _jumlah_terbaru(sesi: AsyncSession) -> layanan.Jumlah | None:
    """Angka ringkasan dibaca ulang dari DB setelah commit; gagal baca tidak menggagalkan aksi."""
    try:
        return await layanan.hitung(sesi)
    except SQLAlchemyError as galat:
        logger.warning("Baca ulang ringkasan gagal (%s)", type(galat).__name__)
        return None


def _gagal(request: Request, laporan_id: int, halaman: int) -> Response:
    """Galat DB: pesan ramah. HTMX mengganti baris dengan pemberitahuan; tanpa HTMX, redirect."""
    if adalah_htmx(request):
        return _selesai(request, laporan_id, "gagal", 503)
    return _alihkan(halaman, "gagal")


@router.get("/moderasi", response_class=HTMLResponse)
async def moderasi(request: Request, admin: AdminSaatIni, sesi: SesiDB) -> Response:
    halaman = _halaman_dari(request)
    jumlah = await layanan.hitung(sesi)
    antrean = await layanan.ambil_antrean(sesi, halaman)
    tebakan = await tebakan_model(request, [lap.teks_tersamarkan for lap in antrean])
    awal = (halaman - 1) * layanan.UKURAN_HALAMAN
    return templates.TemplateResponse(
        request,
        "admin/moderasi.html",
        konteks_admin(
            request,
            admin,
            baris=[_baris(lap, t) for lap, t in zip(antrean, tebakan, strict=True)],
            jumlah=jumlah,
            halaman=halaman,
            ada_sebelum=halaman > 1,
            ada_berikut=awal + layanan.UKURAN_HALAMAN < jumlah.menunggu,
            ukuran=layanan.UKURAN_HALAMAN,
            notif=PESAN_HASIL.get(request.query_params.get("hasil", "")),
            pilihan_label=layanan.NAMA_LABEL_AKHIR,
            model_ada=getattr(request.app.state, "model", None) is not None,
        ),
    )


@router.post("/moderasi/{laporan_id}/setujui", response_class=HTMLResponse)
async def setujui(
    laporan_id: IdLaporan, request: Request, admin: AdminSaatIni, sesi: SesiDB, form: FormAdmin
) -> Response:
    halaman = _halaman_dari(request, form)
    label = form.get("label", "")
    teks = form.get("teks", "")
    try:
        hasil = await layanan.setujui(sesi, laporan_id, admin.id, label, teks)
    except SQLAlchemyError as galat:
        # Hanya jenis galat: pesan SQLAlchemy bisa memuat parameter, yaitu teks laporan.
        logger.error("Setujui laporan %d gagal (%s)", laporan_id, type(galat).__name__)
        return _gagal(request, laporan_id, halaman)
    except layanan.LaporanTidakValid as galat:
        if not adalah_htmx(request):
            return respons_ditolak(request, 422, str(galat))
        try:
            lap = await sesi.get(Laporan, laporan_id)
        except SQLAlchemyError as g:
            logger.error("Baca laporan %d gagal (%s)", laporan_id, type(g).__name__)
            return _gagal(request, laporan_id, halaman)
        if lap is None or lap.status != "menunggu":
            return _selesai(request, laporan_id, "sudah", 409)
        (tebakan,) = await tebakan_model(request, [lap.teks_tersamarkan])
        baris = _baris(lap, tebakan, label=label, teks=teks)
        baris.galat = str(galat)
        return templates.TemplateResponse(
            request,
            "admin/_moderasi_baris.html",
            konteks_admin(
                request, admin, b=baris, halaman=halaman, pilihan_label=layanan.NAMA_LABEL_AKHIR
            ),
            status_code=422,
        )
    if hasil is layanan.HasilSetujui.SUDAH_DIPROSES:
        if adalah_htmx(request):
            return _selesai(request, laporan_id, "sudah", 409, await _jumlah_terbaru(sesi))
        return _alihkan(halaman, "sudah")
    kode = hasil.value  # "disetujui" atau "sudah_ada"
    logger.info(
        "Laporan %d disetujui admin_id=%d label=%s hasil=%s", laporan_id, admin.id, label, kode
    )
    if adalah_htmx(request):
        return _selesai(request, laporan_id, kode, jumlah=await _jumlah_terbaru(sesi))
    return _alihkan(halaman, kode)


@router.post("/moderasi/{laporan_id}/tolak", response_class=HTMLResponse)
async def tolak(
    laporan_id: IdLaporan, request: Request, admin: AdminSaatIni, sesi: SesiDB, form: FormAdmin
) -> Response:
    halaman = _halaman_dari(request, form)
    try:
        berhasil = await layanan.tolak(sesi, laporan_id, admin.id)
    except SQLAlchemyError as galat:
        logger.error("Tolak laporan %d gagal (%s)", laporan_id, type(galat).__name__)
        return _gagal(request, laporan_id, halaman)
    if not berhasil:
        if adalah_htmx(request):
            return _selesai(request, laporan_id, "sudah", 409, await _jumlah_terbaru(sesi))
        return _alihkan(halaman, "sudah")
    logger.info("Laporan %d ditolak admin_id=%d", laporan_id, admin.id)
    if adalah_htmx(request):
        return _selesai(request, laporan_id, "ditolak", jumlah=await _jumlah_terbaru(sesi))
    return _alihkan(halaman, "ditolak")
