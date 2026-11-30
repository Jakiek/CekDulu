"""Header keamanan, pembatas laju, dan penyamaran token di access log (rancangan §9, Fase 3).

Pembatas laju:
- In-memory per IP klien dengan jendela geser. Keputusan desain; per VM, sehingga dengan
  2 VM batas efektif ganda. Dicatat untuk Fase 4 (pindah ke penyimpanan bersama jika perlu).
- IP diambil dari ``request.client.host``. Di belakang Caddy (Fase 4), jalankan uvicorn dengan
  ``--proxy-headers --forwarded-allow-ips=<IP Caddy saja>`` dan buat Caddy menimpa
  ``X-Forwarded-For`` dengan IP klien sebenarnya. Jangan pernah memakai ``*``: klien mana pun
  bisa memalsukan header itu dan lolos dari batas. Sebelum itu, semua klien terlihat sama.
- ``GET`` dan ``HEAD`` ke ``/h/*`` sama-sama dihitung (HEAD tidak menaikkan ``jumlah_dibuka``).
- Dinonaktifkan dengan ``RATE_LIMIT_AKTIF=0`` atau ``app.state.pembatas = None`` (test).

Access log: ``/h/<token>`` memuat token rahasia, jadi filter ``SamarkanTokenLog`` menggantinya
dengan ``/h/[disembunyikan]`` sebelum record ditulis.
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
from starlette.middleware.base import BaseHTTPMiddleware

from app.routes import adalah_htmx, templates

# Sumber: brief Fase 3 (keputusan desain).
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
)
PERMISSIONS_POLICY = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
AWALAN_BERSAMA = "/h/"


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
    AturanLaju("bagikan", ("POST",), "/bagikan", False, maks=20, jendela_detik=3600),
    AturanLaju("buka_bersama", ("GET", "HEAD"), AWALAN_BERSAMA, True, maks=60, jendela_detik=60),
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
        h["Referrer-Policy"] = "no-referrer"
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


def pasang_keamanan(app: FastAPI, pembatas: PembatasLaju | None) -> None:
    app.state.pembatas = pembatas
    app.add_middleware(MiddlewareKeamanan)
    pasang_filter_log()
