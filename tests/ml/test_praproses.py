"""Test praproses: penggantian token, kasus tepi, dan idempotensi."""

import pytest

from app.ml.praproses import VERSI_PRAPROSES, praproses, tampilkan_token
from app.services.fitur_url import ekstrak_url
from tests.ml.conftest import NORMAL, PENIPUAN, PROMO


def test_huruf_kecil_dan_spasi_dirapikan():
    assert praproses("  Halo   DUNIA\t\nlagi  ") == "halo dunia lagi"


def test_unicode_dinormalisasi():
    assert praproses("ＨＡＬＯ dunia") == "halo dunia"


def test_non_str_ditolak():
    with pytest.raises(TypeError):
        praproses(None)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "teks",
    [
        "klik http://hadiah.example.com/klaim?id=12345 sekarang",
        "klik https://bit.ly/abc123 sekarang",
        "klik www.hadiah-cepat.com sekarang",
        "klik bit.ly/abc123 sekarang",
        "klik bank-verifikasi.com sekarang",
        "klik HTTPS://CONTOH.COM/Path sekarang",
    ],
)
def test_url_menjadi_token(teks):
    assert praproses(teks) == "klik urltoken sekarang"


def test_tanda_baca_akhir_url_tidak_ikut():
    # Token diberi spasi di sekelilingnya; tanda baca tetap di luar token.
    assert praproses("buka http://contoh.com/a.") == "buka urltoken ."
    assert praproses("(lihat www.contoh.com/a)") == "(lihat urltoken )"


def test_angka_di_dalam_url_tidak_menjadi_token_angka():
    assert praproses("http://a.example/12345/678") == "urltoken"


@pytest.mark.parametrize(
    "nomor",
    [
        "08123456789",
        "081234567890",
        "0812-3456-7890",
        "0812 3456 7890",
        "+62 812-3456-7890",
        "+6281234567890",
        "6281234567890",
        "08120000111",
    ],
)
def test_nomor_telepon_menjadi_token(nomor):
    assert praproses(f"hubungi {nomor} segera") == "hubungi phonetoken segera"


def test_nomor_pendek_atau_bukan_ponsel_menjadi_angka():
    assert praproses("kode 0812345") == "kode numtoken"  # 7 digit, kurang dari 9
    assert praproses("kode 08123456") == "kode numtoken"  # 8 digit
    assert praproses("telepon 02112345678") == "telepon numtoken"  # bukan ponsel (08)


@pytest.mark.parametrize(
    ("teks", "hasil"),
    [
        ("transfer Rp50.000 sekarang", "transfer numtoken sekarang"),
        ("transfer Rp 1.500.000,00 sekarang", "transfer numtoken sekarang"),
        ("transfer rp. 20000 sekarang", "transfer numtoken sekarang"),
        ("transfer 50rb sekarang", "transfer numtoken sekarang"),
        ("transfer 10 juta sekarang", "transfer numtoken sekarang"),
        ("transfer 2,5jt sekarang", "transfer numtoken sekarang"),
        ("buka 24jam setiap hari", "buka numtoken setiap hari"),
        ("diskon 50% hari ini", "diskon numtoken % hari ini"),
        ("rapat jam 9 pagi", "rapat jam numtoken pagi"),
    ],
)
def test_angka_dan_rupiah_menjadi_token(teks, hasil):
    assert praproses(teks) == hasil


def test_angka_menempel_huruf_di_depan_dibiarkan():
    assert praproses("lagu mp3 baru") == "lagu mp3 baru"


def test_urutan_url_telepon_angka():
    teks = "Klik https://x.example/1 atau telp 081200001111, bayar Rp50.000 maks 3 hari"
    assert praproses(teks) == (
        "klik urltoken atau telp phonetoken , bayar numtoken maks numtoken hari"
    )


def test_nomor_dalam_url_wa_me_dianggap_url():
    assert praproses("chat wa.me/6281200001111") == "chat urltoken"


def test_email_tidak_dianggap_url():
    assert praproses("kirim ke budi@mail.example.com") == "kirim ke budi@mail.example.com"


def test_teks_kosong():
    assert praproses("") == ""
    assert praproses("   ") == ""


CONTOH_IDEMPOTEN = [
    "Klik http://a.example/1 atau 081200001111, Rp50.000!!",
    "62 8 1234567 12 numtoken urltoken phonetoken",
    "+62 abc rp. 50 ribu",
    "bit.ly/x ... www.y.com. 08-12 3",
    "numtoken.com urltoken.id",
    "A1B2 mp3 24jam 10 juta 3x",
    "buka evil.com:8080/x?id=1 lalu evil\u200b.com/y, rapat 08 12 2024 \u202ehalo",
    "ver\u200bifikasi \u00adsekarang 0 8123456789",
    "",
    *NORMAL,
    *PENIPUAN,
    *PROMO,
]


@pytest.mark.parametrize("teks", CONTOH_IDEMPOTEN)
def test_idempoten(teks):
    sekali = praproses(teks)
    assert praproses(sekali) == sekali


def test_tampilkan_token():
    assert tampilkan_token("urltoken") == "tautan"
    assert tampilkan_token("numtoken") == "angka"
    assert tampilkan_token("phonetoken") == "nomor telepon"
    assert tampilkan_token("klik urltoken") == "klik tautan"
    assert tampilkan_token("hadiah") == "hadiah"


def test_versi_praproses_adalah_bilangan_bulat_positif():
    assert isinstance(VERSI_PRAPROSES, int) and VERSI_PRAPROSES >= 1


@pytest.mark.parametrize(
    "teks",
    [
        "buka evil.com:8080/x?id=1 sekarang",
        "buka http://evil.com:8080/x?id=1 sekarang",
        "buka EVIL.com:8080 sekarang",
        "buka evil.com?id=1 sekarang",
        "buka evil.com#bagian sekarang",
    ],
)
def test_url_dengan_port_dan_query_menjadi_satu_token(teks):
    assert praproses(teks) == "buka urltoken sekarang"


@pytest.mark.parametrize(
    "teks",
    [
        "buka evil.com:8080/x?id=1 sekarang",
        "kirim ke budi@mail.example.com",
        "versi 2.0 tersedia, pukul 10.30 pagi",
        "tolong cek bit.ly/abc123 dan wa.me/628123456789",
        "buka WWW.BCA.CO.ID/login atau http://1.2.3.4/x",
        "file resi.apk dan contoh.example bukan URL",
        "lihat http://a.example/x, lalu https://b.example/y.",
        "tidak ada tautan sama sekali di sini",
        "bank-verifikasi.com/login?u=1 (cek) sekarang!",
    ],
)
def test_pencocok_url_konsisten_dengan_ekstrak_url(teks):
    """Satu sumber kebenaran: praproses menandai URL persis seperti `ekstrak_url`."""
    assert praproses(teks).split().count("urltoken") == len(ekstrak_url(teks, maks=100))


def test_karakter_format_unicode_dibuang():
    assert praproses("ver\u200bifikasi\u200d akun\u202e") == "verifikasi akun"
    assert praproses("evil\u200b.com/x") == "urltoken"
    assert praproses("sof\u00adt") == "soft"


@pytest.mark.parametrize(
    "teks",
    [
        "rapat 08 12 2024",
        "rapat 08/12/2024 jam 10",
        "0 8123456789",
        "08 123456789",
        "tanggal 08-12-2024",
    ],
)
def test_tanggal_dan_angka_dengan_spasi_bukan_telepon(teks):
    assert "phonetoken" not in praproses(teks)


def test_telepon_dengan_separator_setelah_awalan_internasional():
    assert praproses("+62 812-3456-7890") == "phonetoken"
    assert praproses("62-8123456789") == "phonetoken"
    assert praproses("0812-3456-7890") == "phonetoken"
