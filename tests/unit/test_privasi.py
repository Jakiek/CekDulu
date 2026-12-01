"""Penyamaran data pribadi (). Tanpa DB."""

import pytest

from app.services.privasi import buang_tak_terlihat, saring_data_pribadi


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
        ("Hubungi 0812-3456-7890", "Hubungi [angka]"),
        ("Hubungi 0812 3456 7890", "Hubungi [angka]"),
        ("Hubungi 0812.3456.7890", "Hubungi [angka]"),
        ("Hubungi +62 812 3456 7890", "Hubungi +[angka]"),
        ("Rekening 1234567890.", "Rekening [angka]."),
        ("Rekening 12345678", "Rekening [angka]"),
        ("Rekening １２３４５６７８", "Rekening [angka]"),
        ("Kontak a.b+c@mail.co.id ya", "Kontak [email] ya"),
        ("Kontak user@evil.zzzz ya", "Kontak [email] ya"),
        # karakter tak terlihat tidak boleh dipakai menyelundupkan teks
        ("0812​3456​7890", "[angka]"),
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
