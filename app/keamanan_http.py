"""Header keamanan, pembatas laju, dan penyamaran token di access log (rancangan §9, Fase 3).

Pembatas laju:
- In-memory per IP klien dengan jendela geser. Keputusan desain; per VM, sehingga dengan
  2 VM batas efektif ganda. Dicatat untuk Fase 4 (pindah ke penyimpanan bersama jika perlu).
- IP diambil dari ``request.client.host``. Di belakang Caddy (Fase 4), jalankan uvicorn dengan
  ``--proxy-headers --forwarded-allow-ips=<IP Caddy saja>`` dan buat Caddy menimpa
  ``X-Forwarded-For`` dengan IP klien sebenarnya. Jangan pernah memakai ``*``: klien mana pun
  bisa memalsukan header itu dan lolos dari batas. Sebelum itu, semua klien terlihat sama.
- ``POST /admin/masuk`` dibatasi 5 per 15 menit per IP (login Admin, Fase 6).
- ``GET`` dan ``HEAD`` ke ``/h/*`` sama-sama dihitung (HEAD tidak menaikkan ``jumlah_dibuka``).
- Dinonaktifkan dengan ``RATE_LIMIT_AKTIF=0`` atau ``app.state.pembatas = None`` (test).

Referrer-Policy: `/admin*` memakai ``same-origin`` dan `/h/*` ``no-referrer``. Jangan samakan
`/admin*` dengan `no-referrer`: peramban lalu mengirim ``Origin: null`` pada POST formulir, yang
(benar) ditolak ``app.routes.asal.asal_sama``, sehingga login Admin mustahil. Lihat
``pasang_header``.

Access log: ``/h/<token>`` memuat token rahasia, jadi filter ``SamarkanTokenLog`` menggantinya
dengan ``/h/[disembunyikan]`` sebelum record ditulis.

Batas unggahan (rancangan §6, Fase 5): ``BatasUnggahan`` hanya untuk ``POST /cek-qr`` dan
bekerja di tingkat ASGI, sebelum multipart di-parse.
- ``Content-Length`` di atas batas langsung dijawab 413 tanpa membaca body.
- Byte yang benar-benar diterima dihitung dari ``receive`` (klien yang berbohong atau chunked).
  Begitu batas lewat: 413 dikirim saat itu juga, dan aplikasi diberi ``http.disconnect`` supaya
  berhenti membaca. Galat apa pun yang timbul sesudahnya (FastAPI mengubahnya menjadi 400)
  dibuang; klien hanya melihat 413.
- Starlette menyimpan berkas unggahan di atas ``MultiPartParser.spool_max_size`` (1 MB) ke
  disk. ``pasang_batas_unggahan`` menaikkannya ke ``BATAS_BODY_BYTE``: body yang lolos batas
  tidak pernah lebih besar dari itu, jadi unggahan sah tetap di memori. Alasan memilih ini
  dan bukan parse manual: route tetap memakai ``UploadFile`` biasa, dan hanya satu atribut
  kelas yang diubah. Dampaknya ke route lain nol: tidak ada route lain yang menerima berkas,
  dan satu berkas di memori tak bisa melebihi batas body route ini.
"""

from __future__ import annotations

import logging
import os
import re
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from fastapi import FastAPI, Request, Response
from starlette._utils import get_route_path
from starlette.formparsers import MultiPartParser
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.routes import adalah_htmx, templates
from app.services.gambar_qr import BATAS_GAMBAR_BYTE

# Sumber: brief Fase 3 (keputusan desain).
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
)
PERMISSIONS_POLICY = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
AWALAN_BERSAMA = "/h/"
PATH_ADMIN = "/admin"

# Batas unggahan. Sumber: BATAS_GAMBAR_BYTE (rancangan §6, 2 MB). Kelonggaran untuk overhead
# multipart (garis batas, header bagian, nama berkas): [placeholder: 16 KiB, "kelonggaran
# kecil" menurut brief; ditetapkan eksekutor]. Berkas yang melebihi 2 MB tetapi masih di bawah
# batas body ditolak oleh ``periksa_gambar`` (terlalu_besar).
# PENTING untuk Caddy (Fase 4): body multipart untuk berkas 2 MB sedikit lebih besar dari 2 MB,
# jadi `request_body max_size` harus disamakan dengan BATAS_BODY_BYTE (2.113.536 byte), bukan
# "2MB"; kalau lebih kecil, Caddy menolak unggahan sah mendekati 2 MB.
PATH_UNGGAHAN = "/cek-qr"
KELONGGARAN_MULTIPART_BYTE = 16 * 1024
BATAS_BODY_BYTE = BATAS_GAMBAR_BYTE + KELONGGARAN_MULTIPART_BYTE


@dataclass(frozen=True)
class AturanLaju:
    nama: str
    metode: tuple[str, ...]
    path: str
    awalan: bool
    maks: int
    jendela_detik: int

    def cocok(self, metode: str, path: str) -> bool:
        if metode not in self.metode:
            return False
        return path.startswith(self.path) if self.awalan else path == self.path


# Keputusan desain; per VM, sehingga dengan 2 VM batas efektif ganda: dicatat di Fase 4.
ATURAN_LAJU: tuple[AturanLaju, ...] = (
    AturanLaju("cek", ("POST",), "/cek", False, maks=10, jendela_detik=60),
    AturanLaju("cek_qr", ("POST",), "/cek-qr", False, maks=10, jendela_detik=60),
    AturanLaju("bagikan", ("POST",), "/bagikan", False, maks=20, jendela_detik=3600),
    AturanLaju("buka_bersama", ("GET", "HEAD"), AWALAN_BERSAMA, True, maks=60, jendela_detik=60),
    # Login Admin: 5 percobaan per 15 menit per IP (brief Fase 6). Dengan argon2id (64 MiB per
    # verifikasi) ini juga membatasi beban CPU/memori dari penebak password. Dihitung sebelum
    # password diperiksa, jadi percobaan berhasil pun memakai jatah. Batasan: per IP dan per VM
    # (lihat catatan di atas); penyerang terdistribusi tak terhenti di sini, pertahanannya ada
    # di password minimal 12 karakter dan argon2id.
    AturanLaju("masuk_admin", ("POST",), "/admin/masuk", False, maks=5, jendela_detik=15 * 60),
    # Laporan pengguna (W4, Fase 6): 5 per jam per IP. Pengguna biasa melaporkan satu-dua pesan
    # per kunjungan; batas ini menjaga antrean moderasi Admin (dibaca manusia) tidak dibanjiri
    # dan membatasi penyimpanan teks bebas. Dihitung sebelum isi diperiksa, jadi percobaan yang
    # ditolak (tanpa persetujuan, terlalu panjang) ikut memakai jatah. Per IP dan per VM
    # (lihat catatan di atas). Angka 5/jam: usulan brief Fase 6 ("misalnya").
    AturanLaju("laporan", ("POST",), "/laporan", False, maks=5, jendela_detik=3600),
)
# Seberapa sering kunci kedaluwarsa disapu dari memori (jumlah panggilan).
SAPU_SETIAP = 500


class PembatasLaju:
    """Jendela geser per (aturan, IP). Tidak aman antar-proses; lihat docstring modul."""

    def __init__(
        self,
        aturan: tuple[AturanLaju, ...] = ATURAN_LAJU,
        jam: Callable[[], float] = time.monotonic,
    ) -> None:
        self.aturan = aturan
        self._jam = jam
        self._catatan: dict[tuple[str, str], deque[float]] = {}
        self._panggilan = 0

    def aturan_untuk(self, metode: str, path: str) -> AturanLaju | None:
        return next((a for a in self.aturan if a.cocok(metode, path)), None)

    def periksa(self, aturan: AturanLaju, ip: str) -> int:
        """0 jika boleh (dan dicatat); jika tidak, detik sampai boleh lagi (minimal 1)."""
        sekarang = self._jam()
        self._panggilan += 1
        if self._panggilan % SAPU_SETIAP == 0:
            self._sapu(sekarang)
        antrean = self._catatan.setdefault((aturan.nama, ip), deque())
        batas = sekarang - aturan.jendela_detik
        while antrean and antrean[0] <= batas:
            antrean.popleft()
        if len(antrean) >= aturan.maks:
            return max(1, int(antrean[0] + aturan.jendela_detik - sekarang) + 1)
        antrean.append(sekarang)
        return 0

    def _sapu(self, sekarang: float) -> None:
        jendela = {a.nama: a.jendela_detik for a in self.aturan}
        for kunci in list(self._catatan):
            antrean = self._catatan[kunci]
            if not antrean or antrean[-1] <= sekarang - jendela.get(kunci[0], 0):
                del self._catatan[kunci]


def pembatas_bawaan() -> PembatasLaju | None:
    return None if os.environ.get("RATE_LIMIT_AKTIF", "1") == "0" else PembatasLaju()


def _ip_klien(request: Request) -> str:
    return request.client.host if request.client else "tak-dikenal"


def _halaman_batas(request: Request, tunggu: int) -> Response:
    konteks = {
        "judul": "Terlalu banyak permintaan",
        "pesan": "Kamu terlalu sering mencoba. Tunggu sebentar, lalu coba lagi.",
        "tunggu": tunggu,
    }
    templat = "_galat.html" if adalah_htmx(request) else "galat.html"
    return templates.TemplateResponse(
        request, templat, konteks, status_code=429, headers={"Retry-After": str(tunggu)}
    )


def pasang_header(path: str, respons: Response) -> None:
    h = respons.headers
    h["Content-Security-Policy"] = CSP
    h["X-Content-Type-Options"] = "nosniff"
    h["X-Frame-Options"] = "DENY"
    h["Permissions-Policy"] = PERMISSIONS_POLICY
    if path.startswith(AWALAN_BERSAMA):
        # Token rahasia ada di URL dan halamannya tidak punya formulir POST: tak ada alasan
        # mengirim Referer ke mana pun.
        h["Referrer-Policy"] = "no-referrer"
        h["Cache-Control"] = "no-store"
        h["X-Robots-Tag"] = "noindex"
    elif path == PATH_ADMIN or path.startswith(PATH_ADMIN + "/"):
        # BUKAN no-referrer: dengan kebijakan itu Chromium mengirim `Origin: null` pada POST
        # formulir, dan ``asal_sama`` (app.routes.asal) menolak `null`, jadi login Admin dari
        # peramban selalu 403. `same-origin` tetap mengirim Origin/Referer ke host sendiri dan
        # tidak membocorkan apa pun ke situs lain.
        h["Referrer-Policy"] = "same-origin"
        h["Cache-Control"] = "no-store"
        h["X-Robots-Tag"] = "noindex"
    else:
        h["Referrer-Policy"] = "strict-origin-when-cross-origin"


class MiddlewareKeamanan(BaseHTTPMiddleware):
    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        path = request.url.path
        pembatas: PembatasLaju | None = getattr(request.app.state, "pembatas", None)
        if pembatas is not None:
            aturan = pembatas.aturan_untuk(request.method, path)
            if aturan is not None:
                tunggu = pembatas.periksa(aturan, _ip_klien(request))
                if tunggu:
                    respons = _halaman_batas(request, tunggu)
                    pasang_header(path, respons)
                    return respons
        respons = await call_next(request)
        pasang_header(path, respons)
        return respons


_POLA_TOKEN_LOG = re.compile(r"(/h/)[^\s/?#\"']+")
PENGGANTI_LOG = r"\1[disembunyikan]"


def samarkan_token(teks: str) -> str:
    return _POLA_TOKEN_LOG.sub(PENGGANTI_LOG, teks)


class SamarkanTokenLog(logging.Filter):
    """Ganti `/h/<token>` di record (pesan dan argumen) menjadi `/h/[disembunyikan]`."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = samarkan_token(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(samarkan_token(a) if isinstance(a, str) else a for a in record.args)
        elif isinstance(record.args, dict):
            record.args = {
                k: samarkan_token(v) if isinstance(v, str) else v for k, v in record.args.items()
            }
        return True


def pasang_filter_log() -> None:
    """Pasang filter ke logger `uvicorn.access` (idempoten)."""
    log = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, SamarkanTokenLog) for f in log.filters):
        log.addFilter(SamarkanTokenLog())


class BatasUnggahan:
    """Middleware ASGI murni (bukan BaseHTTPMiddleware): menghitung byte body mentah."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        path: str = PATH_UNGGAHAN,
        metode: str = "POST",
        batas: int = BATAS_BODY_BYTE,
    ) -> None:
        self.app = app
        self.path = path
        self.metode = metode
        self.batas = batas

    def _berlaku(self, scope: Scope) -> bool:
        return (
            scope["type"] == "http"
            and scope["method"] == self.metode
            and get_route_path(scope).rstrip("/") == self.path  # memperhitungkan root_path
        )

    @staticmethod
    def _content_length(scope: Scope) -> int | None:
        for nama, nilai in scope["headers"]:
            if nama == b"content-length":
                try:
                    return int(nilai)
                except ValueError:
                    return None  # tak valid: lanjut, byte tetap dihitung
        return None

    async def _tolak(self, scope: Scope, send: Send) -> None:
        async def tak_dipakai() -> Message:
            return {"type": "http.disconnect"}

        request = Request(scope)
        templat = "_galat.html" if adalah_htmx(request) else "galat.html"
        megabita = BATAS_GAMBAR_BYTE // (1024 * 1024)
        respons = templates.TemplateResponse(
            request,
            templat,
            {
                "judul": "Gambar terlalu besar",
                "pesan": f"Gambar terlalu besar, maksimal {megabita} MB. "
                "Coba tangkapan layar, atau foto dengan ukuran lebih kecil.",
            },
            status_code=413,
        )
        pasang_header(scope["path"], respons)
        await respons(scope, tak_dipakai, send)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not self._berlaku(scope):
            await self.app(scope, receive, send)
            return
        panjang = self._content_length(scope)
        if panjang is not None and panjang > self.batas:
            await self._tolak(scope, send)
            return

        diterima = 0
        ditolak = False

        async def terima() -> Message:
            nonlocal diterima, ditolak
            if ditolak:
                return {"type": "http.disconnect"}
            pesan = await receive()
            if pesan["type"] == "http.request":
                diterima += len(pesan.get("body", b""))
                if diterima > self.batas:
                    ditolak = True
                    await self._tolak(scope, send)
                    return {"type": "http.disconnect"}
            return pesan

        async def kirim(pesan: Message) -> None:
            if not ditolak:  # setelah 413, balasan aplikasi (mis. 400 dari FastAPI) dibuang
                await send(pesan)

        try:
            await self.app(scope, terima, kirim)
        except Exception:
            if not ditolak:
                raise


def pasang_batas_unggahan(app: FastAPI) -> None:
    """Pasang ``BatasUnggahan``; panggil setelah ``pasang_keamanan`` agar paling luar."""
    MultiPartParser.spool_max_size = max(MultiPartParser.spool_max_size, BATAS_BODY_BYTE)
    app.add_middleware(BatasUnggahan)


def pasang_keamanan(app: FastAPI, pembatas: PembatasLaju | None) -> None:
    app.state.pembatas = pembatas
    app.add_middleware(MiddlewareKeamanan)
    pasang_filter_log()
