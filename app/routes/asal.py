"""Cek asal request (`Origin`/`Referer`) untuk POST yang tidak bisa mengandalkan cookie saja.

Satu implementasi untuk semua jalur: `app.routes.riwayat` (hapus riwayat), `app.routes.laporan`
(kirim laporan), dan halaman Admin (`app.routes.admin`, yang menambah token CSRF di atasnya).

Aturan:
- Setiap header `Origin` dan `Referer` yang ada harus menunjuk host yang sah (header `Host` atau
  host `BASE_URL_PUBLIK`). Keduanya diperiksa, bukan hanya yang pertama: `Origin` sah dengan
  `Referer` asing tetap ditolak.
- Header yang ada tetapi tidak bisa diurai (mis. `http://[`), kosong, atau `null` ditolak.
- `BASE_URL_PUBLIK` yang cacat dianggap tidak ada (tidak menambah host sah), bukan galat.
- Kaitan dengan `Referrer-Policy`: `no-referrer` membuat peramban (Chromium) mengirim
  `Origin: null` pada POST formulir. `null` ditolak di sini dengan sengaja, jadi halaman yang
  memuat formulir POST (mis. `/admin*`) tidak boleh memakai `no-referrer`; pakai `same-origin`
  (lihat `app.keamanan_http.pasang_header`). Melonggarkan `null` bukan solusi: `null` juga
  dikirim dari iframe bersandbox dan halaman `data:` milik penyerang.
- Tanpa kedua header, request diterima; pertahanan tinggal `SameSite` cookie (dan token CSRF
  di Admin).
"""

from __future__ import annotations

import os
from urllib.parse import urlsplit

from fastapi import Request


def _netloc(url: str) -> str:
    """Host (dan port) huruf kecil dari `url`; string kosong jika tidak bisa diurai."""
    try:
        return urlsplit(url).netloc.lower()
    except ValueError:  # mis. "http://[" (kurung IPv6 tidak berpasangan)
        return ""


def asal_sama(request: Request) -> bool:
    """False jika `Origin` atau `Referer` ada dan bukan dari host ini (atau tak terbaca)."""
    host = _netloc("//" + request.headers.get("host", ""))
    sah = {host, _netloc(os.environ.get("BASE_URL_PUBLIK", ""))}
    sah.discard("")
    for nama in ("origin", "referer"):
        nilai = request.headers.get(nama)
        if nilai is not None and _netloc(nilai) not in sah:
            return False
    return True
