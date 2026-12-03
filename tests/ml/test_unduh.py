"""Test `ml/data/unduh.py` tanpa jaringan: respons dan pembuka URL diganti objek palsu."""

import hashlib
import http.client
import urllib.request

import pytest

from ml.data import unduh


class ResponsPalsu:
    """Pengganti respons urllib: konteks, `headers`, dan `read` bertahap."""

    def __init__(self, blok, headers=None, galat_setelah_blok=None):
        self._blok = list(blok)
        self.headers = headers or {}
        self._galat = galat_setelah_blok
        self._dibaca = 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, ukuran=-1):
        if self._galat is not None and self._dibaca >= 1:
            raise self._galat
        if not self._blok:
            return b""
        self._dibaca += 1
        return self._blok.pop(0)


def pembuka(respons):
    return lambda url: respons


URL = "https://contoh.example/data.zip"


@pytest.mark.parametrize("url", [URL, "http://contoh.example/a.zip"])
def test_url_valid(url):
    assert unduh.validasi_url(url) == url


@pytest.mark.parametrize(
    "url", ["file:///etc/passwd", "ftp://contoh.example/a", "contoh.example/a", "https://", ""]
)
def test_url_tidak_valid(url):
    with pytest.raises(ValueError, match="http atau https"):
        unduh.validasi_url(url)


def test_checksum(tmp_path):
    berkas = tmp_path / "a.bin"
    berkas.write_bytes(b"isi sintetis")
    benar = unduh.hitung_sha256(berkas)
    assert benar == hashlib.sha256(b"isi sintetis").hexdigest()
    unduh.pastikan_checksum(berkas, benar.upper())
    unduh.pastikan_checksum(berkas, None)
    with pytest.raises(ValueError, match="tidak cocok"):
        unduh.pastikan_checksum(berkas, "0" * 64)


def test_parser_mewajibkan_argumen():
    with pytest.raises(SystemExit):
        unduh.buat_parser().parse_args([])
    args = unduh.buat_parser().parse_args(["--url", URL, "--keluaran", "a.zip"])
    assert args.sha256 is None


def test_batas_ukuran_default_50_mb():
    assert unduh.MAKS_BYTE == 50 * 1024 * 1024


def test_unduh_berhasil_dan_mencetak_sha256(tmp_path, capsys):
    tujuan = tmp_path / "raw" / "data.zip"
    isi = b"abc" * 10
    kode = unduh.main(
        ["--url", URL, "--keluaran", str(tujuan)], buka=pembuka(ResponsPalsu([isi[:7], isi[7:]]))
    )
    assert kode == 0
    assert tujuan.read_bytes() == isi
    assert not tujuan.with_name("data.zip.part").exists()
    assert hashlib.sha256(isi).hexdigest() in capsys.readouterr().out


def test_melebihi_batas_dihentikan_dan_part_dihapus(tmp_path):
    tujuan = tmp_path / "data.zip"
    respons = ResponsPalsu([b"1234", b"5678", b"901"])
    with pytest.raises(ValueError, match="melebihi batas"):
        unduh.unduh(URL, tujuan, buka=pembuka(respons), maks_byte=10)
    assert not tujuan.exists() and not tujuan.with_name("data.zip.part").exists()


def test_content_length_melebihi_batas_ditolak_sebelum_menulis(tmp_path):
    tujuan = tmp_path / "data.zip"
    respons = ResponsPalsu([b"x"], headers={"Content-Length": "11"})
    with pytest.raises(ValueError, match="melebihi batas"):
        unduh.unduh(URL, tujuan, buka=pembuka(respons), maks_byte=10)
    assert not tujuan.with_name("data.zip.part").exists()


def test_checksum_salah_menghapus_part(tmp_path):
    tujuan = tmp_path / "data.zip"
    with pytest.raises(ValueError, match="tidak cocok"):
        unduh.unduh(URL, tujuan, "0" * 64, buka=pembuka(ResponsPalsu([b"isi"])))
    assert not tujuan.exists() and not tujuan.with_name("data.zip.part").exists()


def test_http_exception_di_tengah_unduhan_ditangkap(tmp_path, capsys):
    tujuan = tmp_path / "data.zip"
    respons = ResponsPalsu([b"aaa", b"bbb"], galat_setelah_blok=http.client.IncompleteRead(b"a"))
    kode = unduh.main(["--url", URL, "--keluaran", str(tujuan)], buka=pembuka(respons))
    assert kode == 2
    assert "GAGAL" in capsys.readouterr().err
    assert not tujuan.exists() and not tujuan.with_name("data.zip.part").exists()


def test_http_exception_saat_membuka_ditangkap(tmp_path):
    def buka(url):
        raise http.client.RemoteDisconnected("putus")

    assert unduh.main(["--url", URL, "--keluaran", str(tmp_path / "d.zip")], buka=buka) == 2


def test_url_tidak_valid_dan_berkas_sudah_ada_gagal(tmp_path):
    assert unduh.main(["--url", "file:///etc/passwd", "--keluaran", str(tmp_path / "a")]) == 2
    ada = tmp_path / "ada.zip"
    ada.write_bytes(b"lama")
    assert (
        unduh.main(["--url", URL, "--keluaran", str(ada)], buka=pembuka(ResponsPalsu([b"x"]))) == 2
    )
    assert ada.read_bytes() == b"lama"  # tidak ditimpa


@pytest.mark.parametrize(
    "tujuan", ["file:///etc/passwd", "ftp://contoh.example/a", "gopher://contoh.example/"]
)
def test_redirect_ke_skema_selain_http_ditolak(tujuan):
    pengalih = unduh.PengalihAman()
    permintaan = urllib.request.Request(URL)
    with pytest.raises(ValueError, match="http atau https"):
        pengalih.redirect_request(permintaan, None, 302, "Found", {}, tujuan)


def test_redirect_ke_https_diizinkan():
    pengalih = unduh.PengalihAman()
    baru = pengalih.redirect_request(
        urllib.request.Request(URL), None, 302, "Found", {}, "https://cdn.example/data.zip"
    )
    assert baru is not None and baru.full_url == "https://cdn.example/data.zip"
