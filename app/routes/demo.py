"""Tautan demo APK milik sendiri (rancangan §12, "Persiapan H-1"). Hanya aktif bila DEMO_MODE=1.

Dipakai untuk mendemokan analisis tautan sungguhan: pesan "undangan pernikahan" berisi
``/demo/undangan`` -> redirect 302 -> ``/demo/undangan.apk`` yang hanya mengirim header unduhan
APK. Aman karena:
- isi respons selalu kosong (``Content-Length: 0``); tidak ada byte APK dan tidak ada berkas
  yang dibaca dari disk;
- route tidak terdaftar sama sekali tanpa ``DEMO_MODE=1`` (lihat ``app.main.pasang_rute_demo``),
  jadi di luar demo kedua path menjawab 404;
- tidak ada pengecualian di pelindung SSRF: analisis tautan memeriksa host aplikasi sendiri
  lewat ``buat_klien`` seperti situs lain, dan lolos hanya karena host-nya resolve ke IP publik.

``GET`` dan ``HEAD`` sama-sama didukung (analisis tautan memakai HEAD dulu, lalu GET bila ditolak).
"""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import RedirectResponse, Response

from app.services.apk import MIME_APK

router = APIRouter(include_in_schema=False)

PATH_PENGALIHAN = "/demo/undangan"
PATH_APK = "/demo/undangan.apk"
NAMA_BERKAS = "undangan.apk"

# Sumber: brief tugas demo APK (keputusan pemilik). Cache-Control juga diatur di sini karena
# ``pasang_header`` hanya memberi no-store untuk /h/* dan /admin*.
_HEADER_DEMO = {
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex",
    "X-Content-Type-Options": "nosniff",
}


@router.api_route(PATH_PENGALIHAN, methods=["GET", "HEAD"])
async def pengalihan_undangan() -> Response:
    # Location relatif: tetap di host yang sama, apa pun nama host yang dipakai pemeriksa.
    return RedirectResponse(PATH_APK, status_code=302, headers=_HEADER_DEMO)


@router.api_route(PATH_APK, methods=["GET", "HEAD"])
async def undangan_apk() -> Response:
    # Isi sengaja kosong: bukan APK sungguhan, dan tidak ada berkas yang dibaca.
    return Response(
        content=b"",
        media_type=MIME_APK,
        headers={
            **_HEADER_DEMO,
            "Content-Disposition": f'attachment; filename="{NAMA_BERKAS}"',
        },
    )
