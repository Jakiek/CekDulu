"""Praproses teks pesan untuk model klasifikasi (rancangan §4 "Model", butir 1).

Fungsi `praproses` adalah satu-satunya pintu normalisasi teks. Fungsi yang sama dipakai
saat melatih dan saat inferensi, supaya model tidak melihat teks yang bentuknya berbeda.
Pipeline scikit-learn memanggilnya lewat parameter `preprocessor` pada TF-IDF, jadi model
yang tersimpan menerima teks mentah.

Langkah, berurutan:
1. Normalisasi Unicode NFKC (huruf lebar penuh dan spasi tak terputus menjadi biasa), lalu
   buang karakter kategori Unicode `Cf` (lebar-nol, kontrol bidi, soft hyphen) yang bisa
   dipakai menyamarkan kata atau URL, lalu huruf kecil.
2. URL menjadi `urltoken`. Pencocok dan aturan penerimaannya sama dengan `ekstrak_url`
   (`app.services.fitur_url`): berskema, domain telanjang dengan akhiran publik yang valid,
   lengkap dengan port, path, dan query (`evil.com:8080/x?id=1` menjadi satu token).
   Tanda baca di akhir URL tidak ikut.
3. Nomor telepon Indonesia menjadi `phonetoken`: `08` yang langsung diikuti digit, atau
   `+62`/`62` lalu `8`; minimal 9 digit; setelah itu boleh dipisah spasi atau strip.
   `08 12 2024` bukan nomor telepon.
4. Angka lain menjadi `numtoken`, termasuk `Rp50.000`, `50rb`, `10 juta`, dan `24jam`. Angka
   yang menempel pada huruf di depannya (misalnya `mp3`) dibiarkan.
5. Spasi dirapikan menjadi satu spasi. Tanpa stemming.

Penyimpangan dari rancangan §4: rancangan menulis `<URL>`, `<NUM>`, `<PHONE>`. Di sini dipakai
`urltoken`, `numtoken`, `phonetoken` tanpa kurung sudut, supaya tokenizer kata tidak
memecahnya dan tetap satu fitur.

Sifat yang dijamin dan diuji: `praproses(praproses(x)) == praproses(x)`.

`VERSI_PRAPROSES` harus dinaikkan setiap kali keluaran `praproses` untuk suatu masukan
berubah. Versi ini disimpan di `pembagian.json` dan di bundle model; jika berbeda dari kode
yang sedang berjalan, pembagian dan model ditolak dengan pesan "versi praproses berubah",
karena hash test set dan fitur model tidak lagi sesuai.
"""

import re
import unicodedata

from app.services.fitur_url import (
    _POLA_KANDIDAT,
    _TANDA_UJUNG,
    _domain_valid,
    _host_kandidat,
    _url_terbaca,
)

VERSI_PRAPROSES = 1

TOKEN_URL = "urltoken"  # noqa: S105
TOKEN_TELEPON = "phonetoken"  # noqa: S105
TOKEN_ANGKA = "numtoken"  # noqa: S105

# Nama yang ditampilkan kepada pengguna untuk token pengganti (dipakai `jelaskan`).
NAMA_TAMPIL = {
    TOKEN_URL: "tautan",
    TOKEN_ANGKA: "angka",
    TOKEN_TELEPON: "nomor telepon",
}

_POLA_SKEMA = re.compile(r"https?://", re.IGNORECASE)
# `08` harus langsung diikuti digit (tanpa spasi di dua digit awal); `+62`/`62` lalu `8`.
_POLA_TELEPON = re.compile(r"(?<![\w+])(?:\+?62[ -]?8|08)\d(?:[ -]?\d){6,10}(?!\d)")
_POLA_ANGKA = re.compile(
    r"(?<![a-z\d])(?:rp\.?\s*)?\d+(?:[.,]\d+)*[a-z]*(?:\s(?:ribu|juta|miliar|triliun)\b)?"
)


def _ganti_url(cocok: re.Match[str]) -> str:
    """Aturan penerimaan yang sama dengan `ekstrak_url`; yang ditolak dibiarkan apa adanya."""
    mentah = cocok.group(0)
    kandidat = mentah.rstrip(_TANDA_UJUNG)
    sisa = mentah[len(kandidat) :]
    if not _POLA_SKEMA.match(kandidat):
        if not _domain_valid(_host_kandidat(kandidat)):
            return mentah
        kandidat = "http://" + kandidat
    if not _url_terbaca(kandidat):
        return mentah
    return f" {TOKEN_URL} {sisa}"


def praproses(teks: str) -> str:
    """Normalisasi satu pesan. Lihat docstring modul untuk langkahnya."""
    if not isinstance(teks, str):
        raise TypeError(f"teks harus str, bukan {type(teks).__name__}")
    teks = unicodedata.normalize("NFKC", teks)
    teks = "".join(c for c in teks if unicodedata.category(c) != "Cf").lower()
    teks = _POLA_KANDIDAT.sub(_ganti_url, teks)
    teks = _POLA_TELEPON.sub(f" {TOKEN_TELEPON} ", teks)
    teks = _POLA_ANGKA.sub(f" {TOKEN_ANGKA} ", teks)
    return " ".join(teks.split())


def tampilkan_token(token: str) -> str:
    """Ganti token pengganti dalam `token` (satu kata atau bigram) dengan nama tampilannya."""
    return " ".join(NAMA_TAMPIL.get(kata, kata) for kata in token.split())
