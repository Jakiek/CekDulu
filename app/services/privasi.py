"""Penyamaran data pribadi pada teks yang boleh tampil atau tersimpan (rancangan §7).

`saring_data_pribadi` mengganti URL/domain dengan "[tautan]", email dengan "[email]", nomor
HP Indonesia dengan "[nomor HP]", dan deretan >= 8 digit lain dengan "[angka]", serta membuang
karakter tak terlihat dan kontrol. Aturan penerimaan URL diambil dari `cari_url`
(`app.services.fitur_url`), jadi tidak ada salinan aturan di sini.

Penanda ini hanya untuk tampilan dan penyimpanan. Model mengenal `urltoken`, `phonetoken`,
`numtoken` (`app.ml.praproses`), jadi teks yang dikirim ke model (ekspor data latih, tebakan
model di halaman Moderasi) harus lewat `ke_teks_model` dulu.

Cakupan `_POLA_ANGKA`: satu rangkaian digit (digit Unicode apa pun, kategori Nd) yang berisi
>= 8 digit, antar-digit dipisah 0 sampai 3 karakter bukan huruf, bukan digit, dan bukan baris
baru (deretan spasi/tab dihitung satu karakter). Tanda `+` dan `(` di depan ikut tertangkap.
Akibat yang diterima: tanggal 8 digit (`12/03/2026`), tanggal di path URL
(`https://situs.example/2026/03/12/judul`, seluruh URL menjadi "[tautan]"), rentang jam
(`08.00-17.00`), dan nominal besar (`Rp 15.000.000`) ikut tersamarkan. Arahnya aman (lebih
banyak disamarkan, bukan lebih sedikit). Nomor yang dipecah oleh baris baru tidak digabung,
jadi tidak tersamarkan: batas ini disengaja agar daftar bernomor per baris tidak melebur
menjadi satu angka, dan Admin masih meninjau teksnya.
"""

from __future__ import annotations

import re
import unicodedata

from app.ml.praproses import TOKEN_ANGKA, TOKEN_TELEPON, TOKEN_URL
from app.services.fitur_url import cari_url

# Sumber: brief revisi (deretan >= 8 digit diganti "[angka]").
DIGIT_MIN_DISARING = 8
# Sumber: brief perbaikan Fase 6 butir 1 (pemisah antar-digit 1-3 karakter bukan huruf/digit).
PEMISAH_MAKS = 3

PENANDA_TAUTAN = "[tautan]"
PENANDA_EMAIL = "[email]"
PENANDA_HP = "[nomor HP]"
PENANDA_ANGKA = "[angka]"
PENANDA = (PENANDA_TAUTAN, PENANDA_EMAIL, PENANDA_HP, PENANDA_ANGKA)

# Stand-in email untuk model. `praproses` membiarkan email apa adanya (bukan URL, bukan angka),
# jadi tidak ada token tunggal untuknya; alamat generik ini terpecah menjadi kata biasa.
EMAIL_UNTUK_MODEL = "user@mail.com"

# Baris baru (\n, U+2028, U+2029) dipertahankan sampai akhir supaya `_POLA_ANGKA` tidak
# menggabungkan angka di baris berbeda; penutup `split()` meratakannya menjadi spasi.
_POLA_KONTROL = re.compile("[\x00-\x09\x0b-\x1f\x7f-\x9f]+")
# Deretan spasi/tab (bukan baris baru) dihitung satu pemisah, jadi "1234     5678" tidak lolos
# hanya karena spasinya lebih dari tiga.
_POLA_SPASI = re.compile(r"[^\S\n\u2028\u2029]+")
# Karakter format/tak terlihat (zero-width, bidi) yang bisa menyelundupkan teks.
_FORMAT = "\\u200b-\\u200f\\u202a-\\u202e\\u2060\\u2066-\\u2069\\ufeff"
_POLA_FORMAT = re.compile(f"[{_FORMAT}]+")
_POLA_TAK_TERLIHAT = re.compile(f"[\\s{_FORMAT}]+")
# Lookbehind: match hanya dimulai di awal deretan karakter local-part, bukan di tiap posisinya.
# Tanpa itu deretan panjang tanpa "@" dipindai ulang dari setiap posisi (kuadratik). Hasilnya
# sama, karena local-part selalu berbatasan langsung dengan "@" dan match dari tengah deretan
# juga cocok dari awal deretan.
_POLA_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Tanda baca di ujung tidak ikut, sama seperti `cari_url`: "www.x.top." menjadi "[tautan]."
_POLA_WWW = re.compile(r"(?<![\w@./-])www\.[^\s<>\"']*[^\s<>\"'.,;:!?)\]}]", re.IGNORECASE)
# Pemisah: bukan huruf/digit (garis bawah tetap pemisah) dan bukan baris baru. Pemisah dan digit
# saling lepas, jadi tiap iterasi deterministik: tidak ada backtracking eksponensial.
_PEMISAH = r"(?:_|[^\w\n\u2028\u2029])"
_POLA_ANGKA = re.compile(
    rf"(?<!\d)[+(]{{0,2}}\d(?:{_PEMISAH}{{0,{PEMISAH_MAKS}}}\d){{{DIGIT_MIN_DISARING - 1},}}"
)
# Nomor HP Indonesia pada digit ASCII; panjangnya sama dengan `_POLA_TELEPON` di `praproses`
# (`08` + 7..11 digit = 9..13 digit; `628` + 7..11 digit = 10..14 digit).
_POLA_HP = re.compile(r"(?:08|628)\d{7,11}")

# Cermin tata bahasa angka di `praproses._POLA_ANGKA` (awalan Rp, akhiran huruf, satuan) untuk
# penanda "[angka]", supaya `ke_teks_model` menghasilkan satu `numtoken` seperti angka aslinya.
_POLA_ANGKA_MODEL = re.compile(
    r"(?<![a-z\d])(?:rp\.?\s*)?\[angka\][a-z]*(?:\s(?:ribu|juta|miliar|triliun)\b)?",
    re.IGNORECASE,
)


def buang_tak_terlihat(teks: str) -> str:
    """Buang spasi dan karakter format/tak terlihat (zero-width, bidi)."""
    return _POLA_TAK_TERLIHAT.sub("", teks)


def _ganti_url(teks: str) -> str:
    # Ganti dari belakang supaya posisi sebelumnya tidak bergeser.
    for awal, akhir, _ in reversed(cari_url(teks, termasuk_tak_terbaca=True)):
        teks = teks[:awal] + "[tautan]" + teks[akhir:]
    return teks


def _ganti_angka(cocok: re.Match[str]) -> str:
    """ "[nomor HP]" jika digitnya nomor HP Indonesia, selain itu "[angka]"."""
    digit = "".join(
        str(unicodedata.decimal(c)) for c in cocok.group() if unicodedata.category(c) == "Nd"
    )
    return PENANDA_HP if _POLA_HP.fullmatch(digit) else PENANDA_ANGKA


def saring_data_pribadi(teks: str) -> str:
    """Ganti URL/domain dengan "[tautan]", nomor HP Indonesia dengan "[nomor HP]", deretan
    >= 8 digit lain dengan "[angka]", dan email dengan "[email]"; buang karakter tak terlihat
    dan kontrol; rapikan spasi."""
    rapi = unicodedata.normalize("NFKC", teks)
    rapi = _POLA_FORMAT.sub("", rapi)
    rapi = _POLA_KONTROL.sub(" ", rapi)
    rapi = _POLA_SPASI.sub(" ", rapi)
    if "@" in rapi:  # pola email dilewati jika tak mungkin cocok
        rapi = _POLA_EMAIL.sub(PENANDA_EMAIL, rapi)
    rapi = _POLA_WWW.sub(PENANDA_TAUTAN, rapi)
    rapi = _ganti_url(rapi)
    rapi = _POLA_ANGKA.sub(_ganti_angka, rapi)
    return " ".join(rapi.split())


def ke_teks_model(teks: str) -> str:
    """Ubah penanda hasil `saring_data_pribadi` menjadi bentuk yang dikenal model.

    `[tautan]` menjadi `urltoken`, `[nomor HP]` menjadi `phonetoken`, `[angka]` menjadi
    `numtoken` (termasuk awalan "Rp", akhiran huruf, dan satuan "juta", sama seperti angka
    asli di `praproses`), dan `[email]` menjadi `EMAIL_UNTUK_MODEL`. Dengan begitu
    `praproses(ke_teks_model(saring_data_pribadi(x)))` sama dengan `praproses(x)` kecuali pada
    pengecualian yang tercatat di tests/unit/test_privasi_model.py (angka berpemisah yang
    `praproses` pecah menjadi beberapa `numtoken`, email, dan URL yang tak terbaca).
    """
    hasil = _POLA_ANGKA_MODEL.sub(f" {TOKEN_ANGKA} ", teks)
    for penanda, pengganti in (
        (PENANDA_ANGKA, TOKEN_ANGKA),  # sisa: menempel pada huruf di depannya
        (PENANDA_TAUTAN, TOKEN_URL),
        (PENANDA_HP, TOKEN_TELEPON),
        (PENANDA_EMAIL, EMAIL_UNTUK_MODEL),
    ):
        hasil = hasil.replace(penanda, f" {pengganti} ")
    return " ".join(hasil.split())
