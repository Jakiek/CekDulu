"""Penyamaran data pribadi pada teks yang boleh tampil atau tersimpan (rancangan §7).

`saring_data_pribadi` mengganti URL/domain dengan "[tautan]", email dengan "[email]", dan
deretan >= 8 digit dengan "[angka]", serta membuang karakter tak terlihat dan kontrol.
Aturan penerimaan URL diambil dari `cari_url` (`app.services.fitur_url`), jadi tidak ada
salinan aturan di sini.
"""

from __future__ import annotations

import re
import unicodedata

from app.services.fitur_url import cari_url

# Sumber: brief revisi (deretan >= 8 digit diganti "[angka]").
DIGIT_MIN_DISARING = 8

_POLA_KONTROL = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029]+")
# Karakter format/tak terlihat (zero-width, bidi) yang bisa menyelundupkan teks.
_FORMAT = "\\u200b-\\u200f\\u202a-\\u202e\\u2060\\u2066-\\u2069\\ufeff"
_POLA_FORMAT = re.compile(f"[{_FORMAT}]+")
_POLA_TAK_TERLIHAT = re.compile(f"[\\s{_FORMAT}]+")
_POLA_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_POLA_WWW = re.compile(r"(?<![\w@./-])www\.[^\s<>\"']+", re.IGNORECASE)
_POLA_ANGKA = re.compile(rf"(?<![0-9])[0-9](?:[ .\-]?[0-9]){{{DIGIT_MIN_DISARING - 1},}}(?![0-9])")


def buang_tak_terlihat(teks: str) -> str:
    """Buang spasi dan karakter format/tak terlihat (zero-width, bidi)."""
    return _POLA_TAK_TERLIHAT.sub("", teks)


def _ganti_url(teks: str) -> str:
    # Ganti dari belakang supaya posisi sebelumnya tidak bergeser.
    for awal, akhir, _ in reversed(cari_url(teks, termasuk_tak_terbaca=True)):
        teks = teks[:awal] + "[tautan]" + teks[akhir:]
    return teks


def saring_data_pribadi(teks: str) -> str:
    """Ganti URL/domain dengan "[tautan]", deretan >= 8 digit dengan "[angka]", dan email
    dengan "[email]"; buang karakter tak terlihat dan kontrol; rapikan spasi."""
    rapi = unicodedata.normalize("NFKC", teks)
    rapi = _POLA_FORMAT.sub("", rapi)
    rapi = _POLA_KONTROL.sub(" ", rapi)
    rapi = _POLA_EMAIL.sub("[email]", rapi)
    rapi = _POLA_WWW.sub("[tautan]", rapi)
    rapi = _ganti_url(rapi)
    rapi = _POLA_ANGKA.sub("[angka]", rapi)
    return " ".join(rapi.split())
