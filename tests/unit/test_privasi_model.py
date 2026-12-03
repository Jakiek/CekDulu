"""`ke_teks_model`: penanda tampilan menjadi token yang dikenal model (rancangan §4 dan §7).

Sifat yang diuji: `praproses(ke_teks_model(saring_data_pribadi(x)))` sama dengan `praproses(x)`.

Pengecualian yang dijelaskan dan diterima (diuji eksplisit di bawah, bukan dilewati diam-diam):
1. Email: `praproses` membiarkan email apa adanya, jadi `[email]` tidak punya token tunggal.
   Email diganti `EMAIL_UNTUK_MODEL`; perbandingan memakai teks asli dengan email yang sudah
   diganti begitu juga.
2. Angka berpemisah: `praproses` memecah "1234 - 5678 - 90" atau "12/03/2026" menjadi beberapa
   `numtoken`, sedangkan `saring_data_pribadi` menyamarkannya menjadi satu penanda. Perbandingan
   menyatukan deretan `numtoken` yang hanya dipisah tanda baca atau spasi.
3. Nomor HP yang dipisah lebih dari satu karakter (`0812 - 3456 - 7890`): `praproses` hanya
   mengenal `phonetoken` untuk pemisah tunggal spasi atau strip, jadi aslinya tiga `numtoken`;
   di sini menjadi satu `phonetoken` (lebih informatif untuk model, dan arahnya aman).
4. Dua nomor yang hanya dipisah tanda baca ("081234567890, 6281234567890") dianggap satu
   rangkaian oleh `saring_data_pribadi` sehingga menjadi satu `[angka]`, bukan dua `phonetoken`.
5. Angka yang menempel pada huruf di depannya (`mp312345678`) dan digit non-ASCII: tidak
   dijamin sama.
`praproses` tidak diubah (hash test set terkunci bergantung pada `VERSI_PRAPROSES`).
"""

from __future__ import annotations

import csv
import re
from pathlib import Path

import pytest

from app.ml.praproses import TOKEN_ANGKA, TOKEN_TELEPON, TOKEN_URL, praproses
from app.services.privasi import (
    EMAIL_UNTUK_MODEL,
    PENANDA,
    ke_teks_model,
    saring_data_pribadi,
)

ROOT = Path(__file__).resolve().parents[2]
CSV_CONTOH = ROOT / "ml" / "data" / "contoh_tambahan.csv"

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_DERET_NUM = re.compile(rf"{TOKEN_ANGKA}(?:\s*[^\w\s]*\s*{TOKEN_ANGKA})*")


def lewat_privasi(teks: str) -> str:
    return praproses(ke_teks_model(saring_data_pribadi(teks)))


def asli_dengan_email_model(teks: str) -> str:
    return praproses(_EMAIL.sub(EMAIL_UNTUK_MODEL, teks))


def satukan_numtoken(teks: str) -> str:
    return " ".join(_DERET_NUM.sub(TOKEN_ANGKA, teks).split())


# Tanpa pengecualian: harus persis sama.
PERSIS = [
    "Buka https://hadiah-bri.xyz/klaim sekarang",
    "Buka https://hadiah-bri.xyz/klaim, lalu bit.ly/abc. Selesai",
    "Buka www.antar-kilat-resi.top. Lalu",
    "Hubungi 0812-3456-7890 sekarang",
    "Hubungi 0812 3456 7890 atau +62 812 3456 7890",
    "Hubungi +62812-3456-7890.",
    "Hubungi 081234567890 atau 6281234567890",
    "Pengirim: 0812-0000-3141",
    "Transfer ke rekening 1234567890 sekarang",
    "Transfer ke rek 1234567890.",
    "Bayar Rp 15.000.000 sekarang",
    "Bayar Rp15.000.000,00 sekarang",
    "Total Rp1.500.000.000 ya",
    "Bayar 12345678 juta ya",
    "Rekening 1234567890abc",
    "Kode OTP 1234 jangan dibagikan",
    "Diskon 50% sampai 24jam, pesan 2 paket",
    "Pesan tanpa data pribadi sama sekali",
    "Klik https://a.co/x lalu telepon 0812-3456-7890 dan transfer 1234567890 ke sini",
]


@pytest.mark.parametrize("teks", PERSIS)
def test_praproses_sama_persis(teks):
    assert lewat_privasi(teks) == praproses(teks)


def test_penanda_dipetakan_ke_token_model():
    assert ke_teks_model("a [tautan] b") == f"a {TOKEN_URL} b"
    assert ke_teks_model("a [nomor HP] b") == f"a {TOKEN_TELEPON} b"
    assert ke_teks_model("a [angka] b") == f"a {TOKEN_ANGKA} b"
    assert ke_teks_model("a [email] b") == f"a {EMAIL_UNTUK_MODEL} b"
    assert ke_teks_model("Rp [angka] juta") == TOKEN_ANGKA
    assert ke_teks_model("tanpa penanda") == "tanpa penanda"
    assert ke_teks_model("") == ""


def test_hasil_ke_teks_model_tidak_memuat_penanda_dan_stabil_di_praproses():
    teks = "[tautan] [nomor HP] [angka] [email] Rp [angka] [angka]rb"
    hasil = ke_teks_model(teks)
    assert not any(p in hasil for p in PENANDA)
    assert praproses(hasil) == praproses(praproses(hasil))


def test_ke_teks_model_idempoten():
    teks = saring_data_pribadi("Klik https://a.co/x, telp 0812-3456-7890, rek 1234567890, a@b.co")
    sekali = ke_teks_model(teks)
    assert ke_teks_model(sekali) == sekali


def test_pengecualian_email():
    teks = "Kirim cv ke hrd@perusahaan.example sebelum Desember"
    assert lewat_privasi(teks) == asli_dengan_email_model(teks)
    assert lewat_privasi(teks) != praproses(teks)  # email asli memang hilang dari teks model


def test_pengecualian_angka_berpemisah_menjadi_satu_numtoken():
    teks = "Bayar ke rek 1234 - 5678 - 9012 ya"
    assert praproses(teks).count(TOKEN_ANGKA) == 3
    assert lewat_privasi(teks).count(TOKEN_ANGKA) == 1
    assert satukan_numtoken(lewat_privasi(teks)) == satukan_numtoken(praproses(teks))
    tanggal = "Acara tanggal 12/03/2026 ya"
    assert satukan_numtoken(lewat_privasi(tanggal)) == satukan_numtoken(praproses(tanggal))


def test_pengecualian_nomor_hp_dengan_pemisah_lebar_menjadi_phonetoken():
    teks = "Hubungi 0812 - 3456 - 7890"
    assert TOKEN_TELEPON not in praproses(teks)
    assert lewat_privasi(teks) == f"hubungi {TOKEN_TELEPON}"


def test_pengecualian_dua_nomor_berdampingan_menjadi_satu_angka():
    teks = "Hubungi 081234567890, 6281234567890"
    assert saring_data_pribadi(teks) == "Hubungi [angka]"
    assert lewat_privasi(teks) == f"hubungi {TOKEN_ANGKA}"
    assert praproses(teks).count(TOKEN_TELEPON) == 2


def _baris_csv() -> list[str]:
    with open(CSV_CONTOH, newline="", encoding="utf-8") as berkas:
        return [r["teks"] for r in csv.DictReader(berkas) if r.get("teks")]


def test_contoh_tambahan_selaras_kecuali_pengecualian_yang_dijelaskan():
    baris = _baris_csv()
    assert len(baris) > 100  # pastikan berkasnya benar-benar terbaca
    selisih = []
    for teks in baris:
        sebelum = satukan_numtoken(asli_dengan_email_model(teks))
        sesudah = satukan_numtoken(lewat_privasi(teks))
        if sebelum != sesudah:
            selisih.append((teks, sebelum, sesudah))
    assert selisih == []


def test_contoh_tambahan_tanpa_pengecualian_tetap_persis_untuk_url_dan_hp():
    # Baris tanpa email dan tanpa angka berpemisah: kesamaan harus persis, tanpa normalisasi.
    persis = 0
    for teks in _baris_csv():
        if _EMAIL.search(teks) or re.search(r"\d[^\w\n]{1,3}\d", teks):
            continue
        assert lewat_privasi(teks) == praproses(teks), teks
        persis += 1
    assert persis > 100
