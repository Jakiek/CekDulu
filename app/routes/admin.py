"""Route Admin: login, keluar, dan beranda (rancangan §9). Fondasi halaman Admin berikutnya.

Alur masuk (``/admin/masuk``):
1. GET: formulir + cookie pra-login ``cekdulu_admin_pra`` (nonce acak; Max-Age 15 menit di
   browser, tanpa kedaluwarsa di server: token sah selama nonce-nya ada). Token CSRF formulir =
   HMAC(nonce); penyerang tak bisa menghitungnya tanpa ``KUNCI_SESI_ADMIN``.
2. POST (dibatasi 5 per 15 menit per IP oleh ``MiddlewareKeamanan``): cek ``Origin``/``Referer``,
   cek token pra-login, lalu ``autentikasi`` (argon2id). Gagal selalu bernada sama.
3. Berhasil: cookie sesi ``cekdulu_admin`` (lihat ``app.services.admin``) + 303 ke ``/admin``.

Semua POST di bawah ``/admin`` selain login wajib lolos tiga lapis (dependensi router):
sesi sah, ``Origin``/``Referer`` bersumber sama, dan token CSRF (field ``csrf`` atau header
``X-CSRF-Token``). Cookie memakai ``SameSite=Strict`` sebagai lapis tambahan.

Keterbatasan yang diterima:
- "Keluar" hanya menghapus cookie di browser; cookie yang sudah dicuri tetap sah sampai
  kedaluwarsa (8 jam) atau sampai password diganti / admin dihapus / kunci diganti.
- Pembatas laju login menghitung POST sebelum cek ``Origin``, jadi POST lintas situs dari
  penyerang dapat menghabiskan jatah 5 per 15 menit sebuah IP dan mengunci login dari IP itu.

Fitur Admin mati (semua ``/admin/*`` menjawab 404) jika ``KUNCI_SESI_ADMIN`` kosong atau
kurang dari 32 byte; alasannya dicatat sekali di log. Tidak ada rahasia acak diam-diam
karena dua VM harus berbagi rahasia yang sama.

Menambah halaman Admin (default-tolak):
    from app.routes.admin import AdminSaatIni, FormAdmin, buat_router_admin, konteks_admin
    router = buat_router_admin()  # prefix /admin; sesi + CSRF otomatis di semua route

    @router.get("/moderasi", response_class=HTMLResponse)
    async def moderasi(request: Request, admin: AdminSaatIni):
        return templates.TemplateResponse(
            request, "admin/moderasi.html", konteks_admin(request, admin)
        )
Lalu ``app.include_router(router)`` di ``app/main.py``. Templat meng-extend
``admin/_dasar.html``; POST dari formulir menyertakan ``{% include "admin/_csrf.html" %}``,
sedangkan elemen HTMX otomatis membawa ``X-CSRF-Token`` (``hx-headers`` di ``_dasar.html``).
"""

from __future__ import annotations

import logging
import os
from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.routing import APIRoute
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import ambil_sesi
from app.models import Admin
from app.routes import adalah_htmx, templates
from app.routes.asal import asal_sama
from app.routes.halaman import BodyTerlaluBesar, _cookie_aman, baca_form
from app.services import admin as layanan

logger = logging.getLogger(__name__)

NAMA_COOKIE_SESI = "cekdulu_admin"
NAMA_COOKIE_PRA = "cekdulu_admin_pra"
PATH_ADMIN = "/admin"
PATH_MASUK = "/admin/masuk"
# Sumber: brief (satu pesan galat untuk user tidak ada maupun password salah).
PESAN_GAGAL = "Username atau password salah."
PESAN_FORM_KEDALUWARSA = "Formulir sudah kedaluwarsa. Coba masuk lagi."
METODE_AMAN = frozenset({"GET", "HEAD", "OPTIONS"})

_alasan_tercatat: set[str] = set()


# ------------------------------------------------------------------ pengecualian


class PerluMasuk(Exception):  # noqa: N818
    """Tidak ada sesi Admin yang sah; ``RuteAdmin`` menjawab 303 atau 401 (HTMX)."""


class PermintaanDitolak(Exception):  # noqa: N818
    def __init__(self, status: int = 403, pesan: str = "Permintaan ini ditolak.") -> None:
        super().__init__(pesan)
        self.status = status
        self.pesan = pesan


def _hapus_cookie_sesi(respons: Response, request: Request) -> None:
    respons.delete_cookie(
        NAMA_COOKIE_SESI,
        path=PATH_ADMIN,
        httponly=True,
        samesite="strict",
        secure=_cookie_aman(request),
    )


def respons_perlu_masuk(request: Request) -> Response:
    if adalah_htmx(request):
        respons: Response = templates.TemplateResponse(
            request, "admin/_perlu_masuk.html", {}, status_code=401
        )
    else:
        respons = RedirectResponse(PATH_MASUK, status_code=303)
    _hapus_cookie_sesi(respons, request)  # cookie basi/palsu tidak dikirim ulang
    return respons


def respons_ditolak(request: Request, status: int = 403, pesan: str | None = None) -> Response:
    templat = "_galat.html" if adalah_htmx(request) else "galat.html"
    return templates.TemplateResponse(
        request,
        templat,
        {"judul": "Permintaan ditolak", "pesan": pesan or "Permintaan ini ditolak."},
        status_code=status,
    )


class RuteAdmin(APIRoute):
    """Ubah ``PerluMasuk`` dan ``PermintaanDitolak`` dari dependensi menjadi respons."""

    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        asli = super().get_route_handler()

        async def penangan(request: Request) -> Response:
            try:
                return await asli(request)
            except PerluMasuk:
                return respons_perlu_masuk(request)
            except PermintaanDitolak as galat:
                return respons_ditolak(request, galat.status, galat.pesan)

        return penangan


# ------------------------------------------------------------------ dependensi


def kunci_admin() -> bytes:
    """Rahasia sesi, atau 404 jika fitur Admin mati (alasan dicatat sekali per proses)."""
    kunci = layanan.kunci_dari_env()
    if kunci is not None:
        return kunci
    ada = layanan.NAMA_ENV_KUNCI in os.environ and os.environ[layanan.NAMA_ENV_KUNCI] != ""
    alasan = "terlalu pendek" if ada else "belum diatur"
    if alasan not in _alasan_tercatat:
        _alasan_tercatat.add(alasan)
        logger.warning(
            "Fitur Admin mati: %s %s (butuh minimal %d byte)",
            layanan.NAMA_ENV_KUNCI,
            alasan,
            layanan.KUNCI_MIN_BYTE,
        )
    raise HTTPException(status_code=404)


KunciAdmin = Annotated[bytes, Depends(kunci_admin)]
SesiDB = Annotated[AsyncSession, Depends(ambil_sesi)]


async def wajib_admin(request: Request, sesi: SesiDB, kunci: KunciAdmin) -> Admin:
    """Admin yang sedang masuk. Tanpa sesi sah: ``PerluMasuk`` (303 ke login, 401 untuk HTMX)."""
    data = layanan.baca_cookie_sesi(kunci, request.cookies.get(NAMA_COOKIE_SESI))
    if data is None:
        raise PerluMasuk
    admin = await sesi.get(Admin, data.admin_id)
    if admin is None:
        raise PerluMasuk  # admin sudah dihapus
    if not layanan.sama(layanan.sidik_password(kunci, admin.password_hash), data.sidik):
        raise PerluMasuk  # password sudah diganti
    return admin


AdminSaatIni = Annotated[Admin, Depends(wajib_admin)]


async def form_admin(request: Request) -> dict[str, str]:
    """Isi form urlencoded (maks 64 KiB), dibaca sekali per request. GET dan sejenisnya: kosong."""
    if request.method in METODE_AMAN:
        return {}
    try:
        return await baca_form(request)
    except BodyTerlaluBesar:
        raise PermintaanDitolak(413, "Isi formulir terlalu besar.") from None


FormAdmin = Annotated[dict[str, str], Depends(form_admin)]


async def periksa_csrf(
    request: Request, admin: AdminSaatIni, kunci: KunciAdmin, form: FormAdmin
) -> None:
    """Metode tak aman: asal sama + token CSRF sesi (header ``X-CSRF-Token`` atau field)."""
    if request.method in METODE_AMAN:
        return
    if not asal_sama(request):
        logger.warning("POST admin ditolak: Origin/Referer asing (admin_id=%d)", admin.id)
        raise PermintaanDitolak
    token = request.headers.get("x-csrf-token") or form.get("csrf", "")
    harapan = layanan.token_csrf_sesi(kunci, request.cookies.get(NAMA_COOKIE_SESI, ""))
    if not token or not layanan.sama(harapan, token):
        logger.warning("POST admin ditolak: token CSRF salah (admin_id=%d)", admin.id)
        raise PermintaanDitolak


def konteks_admin(request: Request, admin: Admin, **tambahan: object) -> dict[str, object]:
    """Konteks dasar templat Admin: ``admin`` dan ``csrf`` (token untuk formulir dan hx-headers)."""
    kunci = layanan.kunci_dari_env()
    cookie = request.cookies.get(NAMA_COOKIE_SESI, "")
    token = layanan.token_csrf_sesi(kunci, cookie) if kunci else ""
    return {"admin": admin, "csrf": token, **tambahan}


def buat_router_admin() -> APIRouter:
    """Router ``/admin`` default-tolak: sesi Admin dan CSRF berlaku di semua route-nya."""
    return APIRouter(
        prefix=PATH_ADMIN,
        route_class=RuteAdmin,
        dependencies=[Depends(wajib_admin), Depends(periksa_csrf)],
    )


# ------------------------------------------------------------------ cookie


def _pasang_cookie(
    respons: Response, request: Request, nama: str, nilai: str, umur_detik: int
) -> None:
    respons.set_cookie(
        nama,
        nilai,
        max_age=umur_detik,
        path=PATH_ADMIN,
        httponly=True,
        samesite="strict",
        secure=_cookie_aman(request),
    )


# ------------------------------------------------------------------ login (tanpa sesi)

router_masuk = APIRouter(
    prefix=PATH_ADMIN, route_class=RuteAdmin, dependencies=[Depends(kunci_admin)]
)


def _halaman_masuk(
    request: Request, kunci: bytes, *, status: int = 200, galat: str | None = None, nama: str = ""
) -> Response:
    nonce = request.cookies.get(NAMA_COOKIE_PRA)
    if not layanan.nonce_wajar(nonce):
        nonce = layanan.buat_nonce()
    respons = templates.TemplateResponse(
        request,
        "admin/masuk.html",
        {"csrf": layanan.token_csrf_pra(kunci, nonce), "galat": galat, "username": nama},
        status_code=status,
    )
    _pasang_cookie(respons, request, NAMA_COOKIE_PRA, nonce, layanan.MASA_FORM_MASUK_DETIK)
    return respons


def _ip(request: Request) -> str:
    return request.client.host if request.client else "tak-dikenal"


@router_masuk.get("/masuk", response_class=HTMLResponse)
async def formulir_masuk(request: Request, kunci: KunciAdmin) -> Response:
    return _halaman_masuk(request, kunci)


@router_masuk.post("/masuk")
async def masuk(request: Request, sesi: SesiDB, kunci: KunciAdmin) -> Response:
    if not asal_sama(request):
        logger.warning("Login admin ditolak: Origin/Referer asing ip=%s", _ip(request))
        return respons_ditolak(request)
    try:
        form = await baca_form(request)
    except BodyTerlaluBesar:
        return respons_ditolak(request, 413, "Isi formulir terlalu besar.")
    nonce = request.cookies.get(NAMA_COOKIE_PRA)
    token = form.get("csrf", "")
    if not layanan.nonce_wajar(nonce) or not layanan.sama(
        layanan.token_csrf_pra(kunci, nonce or ""), token
    ):
        logger.warning("Login admin ditolak: token formulir tidak sah ip=%s", _ip(request))
        return _halaman_masuk(request, kunci, status=403, galat=PESAN_FORM_KEDALUWARSA)

    nama_masukan = form.get("username", "")
    admin = await layanan.autentikasi(sesi, nama_masukan, form.get("password", ""))
    if admin is None:
        # Password dan isian username tidak pernah dicatat: pola username cocok dengan banyak
        # password sungguhan yang salah diketik di kolom itu. Hanya jejak HMAC 8 heks untuk
        # korelasi. Isian juga tidak diisi ulang ke formulir, dengan alasan yang sama.
        jejak = layanan.jejak_username(kunci, nama_masukan)
        logger.warning("Login admin gagal ip=%s jejak=%s", _ip(request), jejak)
        return _halaman_masuk(request, kunci, status=401, galat=PESAN_GAGAL)

    logger.info("Login admin berhasil admin_id=%d ip=%s", admin.id, _ip(request))
    respons = RedirectResponse(PATH_ADMIN, status_code=303)
    cookie = layanan.buat_cookie_sesi(kunci, admin.id, admin.password_hash)
    _pasang_cookie(respons, request, NAMA_COOKIE_SESI, cookie, layanan.MASA_SESI_DETIK)
    respons.delete_cookie(
        NAMA_COOKIE_PRA,
        path=PATH_ADMIN,
        httponly=True,
        samesite="strict",
        secure=_cookie_aman(request),
    )
    return respons


# ------------------------------------------------------------------ halaman terlindungi

router_admin = buat_router_admin()


@router_admin.get("", response_class=HTMLResponse)
async def beranda(request: Request, admin: AdminSaatIni) -> Response:
    return templates.TemplateResponse(request, "admin/beranda.html", konteks_admin(request, admin))


@router_admin.post("/keluar")
async def keluar(request: Request, admin: AdminSaatIni) -> Response:
    logger.info("Admin keluar admin_id=%d", admin.id)
    respons = RedirectResponse(PATH_MASUK, status_code=303)
    _hapus_cookie_sesi(respons, request)
    return respons


router = APIRouter()
router.include_router(router_masuk)
router.include_router(router_admin)
