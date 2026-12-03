"""Penyamaran data pribadi (rancangan §7). Tanpa DB."""

import random
import time

import pytest

from app.services.privasi import buang_tak_terlihat, saring_data_pribadi

# Sumber: brief perbaikan Fase 6 butir 1 (<0,2 detik untuk 5.000 karakter patologis).
BATAS_DETIK = 0.2


@pytest.mark.parametrize(
    ("masukan", "keluaran"),
    [
        ("Buka https://hadiah-bri.xyz/klaim sekarang", "Buka [tautan] sekarang"),
        ("Buka http://evil.zzzz/x.", "Buka [tautan]."),
        ("Buka www.evil.zzzz/x", "Buka [tautan]"),
        ("Buka bri-hadiah.id/login,", "Buka [tautan],"),
        ("Buka bit.ly/abc", "Buka [tautan]"),
        ("Unduh pesan.apk sekarang", "Unduh pesan.apk sekarang"),
        ("Buka http://192.168.1.5:8080/a", "Buka [tautan]"),
        ("Hubungi 0812-3456-7890", "Hubungi [nomor HP]"),
        ("Hubungi 0812 3456 7890", "Hubungi [nomor HP]"),
        ("Hubungi 0812.3456.7890", "Hubungi [nomor HP]"),
        ("Hubungi +62 812 3456 7890", "Hubungi [nomor HP]"),
        ("Rekening 1234567890.", "Rekening [angka]."),
        ("Rekening 12345678", "Rekening [angka]"),
        ("Rekening １２３４５６７８", "Rekening [angka]"),
        ("Kontak a.b+c@mail.co.id ya", "Kontak [email] ya"),
        ("Kontak user@evil.zzzz ya", "Kontak [email] ya"),
        # karakter tak terlihat tidak boleh dipakai menyelundupkan teks
        ("0812​3456​7890", "[nomor HP]"),
        ("http://evil​.com/x", "[tautan]"),
        ("hadiah-bri⁠.xyz", "[tautan]"),
        ("a‮b‬c", "abc"),
        # teks biasa tidak diubah
        ("Isi pesan mirip pola penipuan", "Isi pesan mirip pola penipuan"),
        ("Kode OTP 1234 jangan dibagikan", "Kode OTP 1234 jangan dibagikan"),
        ("Pesan menyebut file aplikasi (.apk)", "Pesan menyebut file aplikasi (.apk)"),
        ("satu\n\n  dua\x00tiga empat", "satu dua tiga empat"),
    ],
)
def test_saring_data_pribadi(masukan, keluaran):
    assert saring_data_pribadi(masukan) == keluaran


@pytest.mark.parametrize(
    ("masukan", "keluaran"),
    [
        # URL berskema yang tak terbaca urlsplit tetap harus disensor
        ("Buka http://a.com:99999/x ya", "Buka [tautan] ya"),
        ("Buka http://[bad/x ya", "Buka [tautan] ya"),
    ],
)
def test_saring_data_pribadi_url_tak_terbaca_tetap_disensor(masukan, keluaran):
    assert saring_data_pribadi(masukan) == keluaran


def test_buang_tak_terlihat():
    assert buang_tak_terlihat("a b\u200bc\u2060d") == "abcd"


# ------------------------------------------------------------------ format nomor (butir 1)

# Semua ini adalah nomor HP Indonesia dan harus menjadi "[nomor HP]" apa pun pemisahnya.
NOMOR_HP = [
    "0812 - 3456 - 7890",
    "0812/3456/7890",
    "0812_3456_7890",
    "0812\u20133456\u20137890",  # en-dash
    "0812\u20143456\u20147890",  # em-dash
    "0812\u2013 3456 \u2013 7890",
    "0812  3456  7890",  # spasi ganda
    "0812   3456   7890",  # tiga spasi (batas atas pemisah)
    "(0812) 3456 7890",
    "(0812)3456-7890",
    "+62 812-3456-7890",
    "+62812-3456-7890",
    "(+62) 812 3456 7890",
    "62 812 3456 7890",
    "081234567890",
    "6281234567890",
    "0812.3456.7890",
    "0812,3456,7890",
    "\u0660\u0668\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669\u0660",  # Arab-Indic
    "\u06f0\u06f8\u06f1\u06f2\u06f3\u06f4\u06f5\u06f6\u06f7\u06f8\u06f9\u06f0",  # Persia
    "\u0966\u096e\u0967\u0968\u0969\u096a\u096b\u096c\u096d\u096e\u096f\u0966",  # Devanagari
    "\uff10\uff18\uff11\uff12\uff13\uff14\uff15\uff16\uff17\uff18\uff19\uff10",  # fullwidth
]


@pytest.mark.parametrize("nomor", NOMOR_HP)
def test_nomor_hp_berbagai_format_tersamarkan(nomor):
    assert saring_data_pribadi(f"Hubungi {nomor} sekarang") == "Hubungi [nomor HP] sekarang"
    assert saring_data_pribadi(nomor) == "[nomor HP]"


# Bukan nomor HP (telepon rumah, kartu, rekening, tanggal, IP) tetapi >= 8 digit: "[angka]".
ANGKA_LAIN = [
    "(021) 5551234",
    "021-5551234",
    "021 555 1234",
    "4111  1111  1111  1111",  # kartu dengan spasi ganda
    "4111 1111 1111 1111",
    "4111-1111-1111-1111",
    "12345678",
    "1234567890123456789012",
    "+1 555 123 4567",
    "\u0661\u0662\u0663\u0664\u0665\u0666\u0667\u0668\u0669\u0660",  # Arab-Indic
    "\u0967\u0968\u0969\u096a\u096b\u096c\u096d\u096e",  # Devanagari
    "\uff11\uff12\uff13\uff14\uff15\uff16\uff17\uff18",  # fullwidth
    "0812 3456",  # 8 digit: batas bawah
    "0812-3456-78901234567",  # terlalu panjang untuk HP: tetap disamarkan
    # Keputusan: tanggal 8 digit ikut tersamarkan (arahnya aman: lebih banyak disamarkan).
    "12/03/2026",
    "12-03-2026",
    "Rp 15.000.000",
]


@pytest.mark.parametrize("angka", ANGKA_LAIN)
def test_angka_panjang_lain_menjadi_penanda_angka(angka):
    hasil = saring_data_pribadi(f"Cek {angka} ya")
    if angka.startswith("Rp"):
        assert hasil == "Cek Rp [angka] ya"
    else:
        assert hasil == "Cek [angka] ya"


@pytest.mark.parametrize(
    "teks",
    [
        "Kode OTP 1234 jangan dibagikan",
        "1234567",  # 7 digit
        "123 456 7",
        "12/03/26",  # 6 digit
        "Pukul 09.30",
        "1234----5678",  # empat pemisah bukan spasi: di luar batas 1-3
        "1234 abc 5678",  # huruf memutus rangkaian
        "1234a5678",
        "tahun 2026 bulan 12",
        "3 + 4 = 7",
    ],
)
def test_angka_pendek_atau_terputus_tidak_diubah(teks):
    assert saring_data_pribadi(teks) == teks


def test_deretan_spasi_dihitung_satu_pemisah():
    assert saring_data_pribadi("Rek 1234        5678") == "Rek [angka]"
    assert saring_data_pribadi("Rek 1234 \t  - \t 5678") == "Rek [angka]"


def test_baris_baru_memutus_rangkaian_angka():
    # Keputusan: baris baru bukan pemisah, supaya daftar bernomor per baris tidak melebur.
    # Konsekuensinya, nomor yang dipecah antarbaris tidak tersamarkan; Admin meninjau teksnya.
    assert saring_data_pribadi("1\n2\n3\n4\n5\n6\n7\n8") == "1 2 3 4 5 6 7 8"
    assert saring_data_pribadi("0812\n3456\n7890") == "0812 3456 7890"
    assert saring_data_pribadi("Rek:\n1234567890\nterima kasih") == "Rek: [angka] terima kasih"
    assert saring_data_pribadi("a\u20281234\u20295678") == "a 1234 5678"


def test_kurung_pembuka_dan_plus_di_depan_ikut_tersamarkan():
    assert saring_data_pribadi("Telp (021) 5551234.") == "Telp [angka]."
    assert saring_data_pribadi("Telp +6281234567890") == "Telp [nomor HP]"
    assert saring_data_pribadi("x(0812)3456-7890") == "x[nomor HP]"


def test_saring_idempoten_pada_semua_format():
    for nomor in NOMOR_HP + ANGKA_LAIN:
        sekali = saring_data_pribadi(f"Hubungi {nomor} atau budi@x.co.id di https://a.co/x")
        assert saring_data_pribadi(sekali) == sekali


def _patologis() -> list[str]:
    acak = random.Random(20261203)  # noqa: S311 (seed tetap, bukan kriptografi)
    pemisah = " -_/.,\u2013\u2014()+"
    return [
        "1 " * 2500,
        "1-" * 2500,
        "1 - " * 1250,
        "1----" * 1000,  # pemisah 4 karakter: tak pernah cocok
        "(" * 5000,
        "+" * 5000,
        "0" * 5000,
        "a1 " * 1666,
        "1." * 2500,
        "1-" * 2499 + "@",
        "1234567 " * 625,  # 7 digit berulang: hampir cocok
        "1234567    " * 454,
        "".join(acak.choice("1234567" + pemisah) for _ in range(5000)),
        "".join(acak.choice("1a" + pemisah) for _ in range(5000)),
        "".join(acak.choice("\u0661\u0966\uff11 -_") for _ in range(5000)),
    ]


@pytest.mark.parametrize("masukan", _patologis())
def test_saring_cepat_pada_masukan_patologis(masukan):
    assert len(masukan) <= 5000
    mulai = time.perf_counter()
    saring_data_pribadi(masukan)
    assert time.perf_counter() - mulai < BATAS_DETIK


def test_www_tanda_baca_ujung_tidak_ikut_tertelan():
    assert saring_data_pribadi("Buka www.antar-kilat.top. Lalu") == "Buka [tautan]. Lalu"
    assert saring_data_pribadi("Buka (www.antar-kilat.top/x), ya") == "Buka ([tautan]), ya"


def _patologis_pasca_nfkc() -> list[str]:
    """Masukan yang melewati batas 5.000 karakter lalu membengkak (NFKC) menjadi >= 20.000."""
    return [
        "㍿" * 5000,  # NFKC: 4 karakter \w per karakter asli
        "㌀" * 5000,
        "㍿㌀" * 2500,
        "a" * 20000 + "@",
        "a" * 20000 + "@b",
        ("a" * 50 + "@") * 400,
        "a." * 10000 + "@",
        "www." * 5000,
        "www.a" * 4000,
        "a-" * 10000,
        "1.1." * 5000,
        "a@b" * 7000,
        "a@" + "b." * 10000,
        "x.com/" * 3333,
    ]


@pytest.mark.parametrize("masukan", _patologis_pasca_nfkc())
def test_saring_cepat_pada_masukan_yang_membengkak_setelah_nfkc(masukan):
    # Sumber: brief tindak lanjut P1 Fase 6 butir 1 (< 0,2 detik; batas 5.000 karakter diperiksa
    # sebelum penyaringan, sedangkan NFKC memperpanjang teks).
    mulai = time.perf_counter()
    saring_data_pribadi(masukan)
    assert time.perf_counter() - mulai < BATAS_DETIK


@pytest.mark.parametrize(
    ("masukan", "keluaran"),
    [
        ("Kirim ke budi.santoso+tag@contoh.co.id ya", "Kirim ke [email] ya"),
        ("(budi@contoh.id)", "([email])"),
        ("a@b.c a@b a@ @b.c", "[email] a@b a@ @b.c"),
        ("...x@y.zz", "[email]"),  # titik/plus/minus di depan local-part ikut tertelan
        ("-+a@b-c.d-e.fg.", "[email]."),
        ("budi＠contoh.id", "[email]"),  # "@" lebar penuh dinormalkan NFKC
        ("ａ＠ｂ.ｃｏ", "[email]"),
        ("a_b@c_d.e", "[email]"),
        ("x#a@b.cc", "x#[email]"),  # '#' bukan local-part: awal match setelah '#'
    ],
)
def test_email_tersamarkan_sama_seperti_sebelum_perbaikan_kecepatan(masukan, keluaran):
    assert saring_data_pribadi(masukan) == keluaran


def test_tanggal_di_path_url_ikut_tersamarkan():
    # Seluruh URL menjadi "[tautan]", termasuk bagian tanggal di path-nya.
    assert saring_data_pribadi("Baca https://berita.example/2026/03/12/judul") == "Baca [tautan]"
