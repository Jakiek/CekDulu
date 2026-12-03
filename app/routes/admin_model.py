"""Halaman Admin Model: daftar versi, perbandingan dengan versi aktif, dan aktivasi (§9, Fase 6).

Semua route di bawah `/admin` (sesi Admin + CSRF otomatis dari `buat_router_admin`). Aturan
"aktifkan hanya jika tidak lebih buruk" (rancangan §4) dijalankan di server oleh
`app.services.versi_model.aktifkan_versi`; tombol dan kotak centang di sini hanya tampilan.
"""

from __future__ import annotations

import logging
from datetime import datetime

from fastapi import Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse

from app.format_id import angka_id, nama_algoritma, waktu_indonesia
from app.routes import templates
from app.routes.admin import AdminSaatIni, FormAdmin, SesiDB, buat_router_admin, konteks_admin
from app.services.versi_model import (
    BerkasModelHilang,
    Perbandingan,
    PerluKonfirmasi,
    VersiTidakDitemukan,
    aktifkan_versi,
    data_halaman_model,
    dir_versi_bawaan,
)

logger = logging.getLogger(__name__)

router = buat_router_admin()

PATH_MODEL = "/admin/model"
NILAI_KONFIRMASI = "1"
# Pesan sukses lewat kode di query (PRG), bukan teks bebas, agar tidak ada teks yang dipantulkan.
PESAN_SUKSES = {
    "ok": "Versi model diaktifkan. Semua server mengikutinya dalam beberapa detik.",
    "sudah": "Versi itu sudah aktif; tidak ada yang berubah.",
}
PESAN_TIDAK_DITEMUKAN = "Versi model itu tidak ada."
PESAN_BERKAS_HILANG = "Berkas model versi itu tidak ada di server ini, jadi tidak diaktifkan."
PESAN_PERLU_KONFIRMASI = (
    "Versi ini lebih buruk di test set atau tidak bisa dibandingkan dengan versi aktif. "
    "Centang konfirmasi di baris versinya jika memang ingin mengaktifkannya."
)
PERINTAH_LATIH_ULANG = (
    "python -m ml.ekspor_laporan",
    "python -m ml.train --konfigurasi ml/data/konfigurasi.json",
    "python -m app.tugas.daftarkan_model --tandai-laporan ml/data/laporan_disetujui.csv "
    "--versi <nama versi baru>",
)


def _angka(nilai: float | None) -> str:
    return angka_id(nilai)


def _selisih(arah_nilai: float | None, arah: str | None) -> str | None:
    if arah_nilai is None or arah is None:
        return None
    return f"{angka_id(arah_nilai, tanda=True)}, {arah}"


def _tanggal(w: datetime | None) -> str:
    return waktu_indonesia(w)


def _baris(b, perbandingan: Perbandingan | None) -> dict[str, object]:
    banding = None
    if perbandingan is not None:
        banding = {
            "sebanding": perbandingan.sebanding,
            "alasan": perbandingan.alasan_tidak_sebanding,
            "f1": _selisih(perbandingan.f1_macro.selisih, perbandingan.f1_macro.arah),
            "recall": _selisih(
                perbandingan.recall_penipuan.selisih, perbandingan.recall_penipuan.arah
            ),
            "modus_baru": _selisih(
                perbandingan.recall_modus_baru.selisih, perbandingan.recall_modus_baru.arah
            ),
            "lebih_buruk": perbandingan.lebih_buruk,
            "perlu_konfirmasi": perbandingan.perlu_konfirmasi,
        }
    return {
        "nama": b.nama,
        "algoritma": nama_algoritma(b.algoritma),
        "tanggal": _tanggal(b.dilatih_pada),
        "f1": _angka(b.f1_macro),
        "recall": _angka(b.recall_penipuan),
        "modus_baru": _angka(b.recall_modus_baru),
        "jumlah_data": b.jumlah_data if b.jumlah_data is not None else "-",
        "evaluasi_test": b.jumlah_evaluasi_test if b.jumlah_evaluasi_test is not None else "-",
        "aktif": b.aktif,
        "berkas_ada": b.berkas_ada,
        "banding": banding,
    }


async def _halaman(
    request: Request,
    admin: AdminSaatIni,
    sesi: SesiDB,
    *,
    status: int = 200,
    sukses: str | None = None,
    galat: str | None = None,
    fokus: str | None = None,
) -> Response:
    data = await data_halaman_model(sesi, dir_versi_bawaan())
    return templates.TemplateResponse(
        request,
        "admin/model.html",
        konteks_admin(
            request,
            admin,
            versi=[_baris(b, b.perbandingan) for b in data.versi],
            aktif=data.aktif,
            belum_terdaftar=data.belum_terdaftar,
            data_tambahan=data.data_tambahan_belum_dipakai,
            perintah=PERINTAH_LATIH_ULANG,
            sukses=sukses,
            galat=galat,
            fokus=fokus,
            nilai_konfirmasi=NILAI_KONFIRMASI,
        ),
        status_code=status,
    )


async def _halaman_gagal(
    request: Request,
    admin: AdminSaatIni,
    sesi: SesiDB,
    *,
    status: int,
    galat: str,
    fokus: str | None = None,
) -> Response:
    """Halaman dengan pesan galat setelah layanan aktivasi gagal.

    Layanan memanggil `rollback`, yang mengedaluwarsakan semua objek di sesi, termasuk `admin`;
    membaca atributnya lagi di sesi async melempar `MissingGreenlet`. Muat ulang dulu, baru
    dioper ke `konteks_admin`.
    """
    await sesi.refresh(admin)
    return await _halaman(request, admin, sesi, status=status, galat=galat, fokus=fokus)


@router.get("/model", response_class=HTMLResponse)
async def halaman_model(
    request: Request, admin: AdminSaatIni, sesi: SesiDB, pesan: str | None = None
) -> Response:
    return await _halaman(request, admin, sesi, sukses=PESAN_SUKSES.get(pesan or ""))


@router.post("/model/aktifkan")
async def aktifkan(
    request: Request, admin: AdminSaatIni, sesi: SesiDB, form: FormAdmin
) -> Response:
    nama = form.get("versi", "")
    konfirmasi = form.get("konfirmasi") == NILAI_KONFIRMASI
    id_admin = admin.id  # nilai biasa untuk log; `admin` sendiri dimuat ulang saat gagal
    try:
        hasil = await aktifkan_versi(
            sesi, nama, konfirmasi=konfirmasi, oleh=id_admin, dasar=dir_versi_bawaan()
        )
    except VersiTidakDitemukan:
        return await _halaman_gagal(request, admin, sesi, status=404, galat=PESAN_TIDAK_DITEMUKAN)
    except BerkasModelHilang:
        return await _halaman_gagal(request, admin, sesi, status=409, galat=PESAN_BERKAS_HILANG)
    except PerluKonfirmasi:
        logger.warning("Aktivasi ditolak tanpa konfirmasi admin_id=%d versi=%s", id_admin, nama)
        return await _halaman_gagal(
            request, admin, sesi, status=400, galat=PESAN_PERLU_KONFIRMASI, fokus=nama
        )
    kode = "ok" if hasil.berubah else "sudah"
    return RedirectResponse(f"{PATH_MODEL}?pesan={kode}", status_code=303)
