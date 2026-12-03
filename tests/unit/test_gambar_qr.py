"""Validasi gambar dan pembacaan QR (`app.services.gambar_qr`)."""

from __future__ import annotations

import builtins
import io
import os
import tempfile
import warnings

import cv2
import numpy as np
import pytest
from PIL import Image, ImageFile

from app.services import gambar_qr
from app.services.gambar_qr import (
    BATAS_GAMBAR_BYTE,
    BATAS_PIKSEL,
    GambarDitolak,
    baca_qr,
    muat_gambar,
    periksa_gambar,
)
from tests.keamanan.gambar_uji import (
    PANJANG_UJI,
    TEKS_UJI,
    URL_UJI,
    buat_qr,
    buat_qr_mode_byte,
    foto_sintetis,
    jpeg_bom,
    ke_bytes,
    png_bom,
    png_dengan_teks_bom,
    webp_bom,
)

ISI_UJI = [
    pytest.param(URL_UJI, id="url"),
    pytest.param(TEKS_UJI, id="teks"),
    pytest.param(PANJANG_UJI, id="panjang-200"),
]


def baca(data: bytes) -> list[str]:
    return baca_qr(muat_gambar(data))


# --- QR terbaca -------------------------------------------------------------------------------


@pytest.mark.parametrize("isi", ISI_UJI)
@pytest.mark.parametrize("format", ["PNG", "JPEG", "WEBP"])
def test_qr_polos_terbaca_di_semua_format(isi, format):
    assert baca(ke_bytes(buat_qr(isi), format)) == [isi]


def test_panjang_uji_memang_sekitar_200_karakter():
    assert 180 <= len(PANJANG_UJI) <= 220


def test_qr_di_foto_mpo_terbaca():
    """Foto HP dengan data tambahan dikenali Pillow sebagai MPO; tetap harus diterima."""
    qr = buat_qr(URL_UJI).convert("RGB")
    data = ke_bytes(qr, "MPO", save_all=True, append_images=[qr.resize((64, 64))])
    assert Image.open(io.BytesIO(data)).format == "MPO"
    assert baca(data) == [URL_UJI]


def test_qr_png_latar_transparan_terbaca():
    """Latar (0,0,0,0) akan menjadi hitam jika alpha dibuang begitu saja."""
    qr = buat_qr(URL_UJI)
    rgba = Image.merge(
        "RGBA", (Image.new("L", qr.size, 0),) * 3 + (Image.eval(qr, lambda v: 255 - v),)
    )
    assert baca(ke_bytes(rgba, "PNG")) == [URL_UJI]


def test_qr_png_16_bit_terbaca():
    kecil = np.asarray(buat_qr(URL_UJI)).astype(np.uint16) * 257
    data = ke_bytes(Image.fromarray(kecil), "PNG")
    assert Image.open(io.BytesIO(data)).mode.startswith("I")
    hasil = muat_gambar(data)
    assert np.asarray(hasil).mean() > 150  # putih tetap putih, tidak terpotong
    assert baca_qr(hasil) == [URL_UJI]


def test_qr_palet_dan_hitam_putih_1bit_terbaca():
    qr = buat_qr(URL_UJI)
    assert baca(ke_bytes(qr.convert("1"), "PNG")) == [URL_UJI]
    assert baca(ke_bytes(qr.convert("P"), "PNG")) == [URL_UJI]


def test_beberapa_qr_dalam_satu_gambar_unik_dan_berurutan():
    a, b = buat_qr("https://satu.example/a"), buat_qr("https://dua.example/b")
    kanvas = Image.new("L", (a.width + b.width + 60, a.height + 40), 255)
    kanvas.paste(a, (20, 20))
    kanvas.paste(b, (a.width + 40, 20))
    hasil = baca(ke_bytes(kanvas, "PNG"))
    assert sorted(hasil) == ["https://dua.example/b", "https://satu.example/a"]
    assert len(set(hasil)) == len(hasil)
    assert baca(ke_bytes(kanvas, "PNG")) == hasil  # urutan stabil


def test_qr_berisi_byte_bukan_utf8_tidak_menjatuhkan_pembaca():
    hasil = baca(ke_bytes(buat_qr(b"\xff\xfe\x00\x80biner"), "PNG"))
    assert isinstance(hasil, list)  # terbaca atau tidak, yang penting tidak melempar


def test_gambar_kecil_diperbesar_lalu_terbaca():
    kecil = buat_qr(URL_UJI, box=1, border=2)  # ~ 60 px: modul 1 px
    assert max(kecil.size) < 100
    assert baca(ke_bytes(kecil, "PNG")) == [URL_UJI]


# --- QR pada foto sintetis (hasil dilaporkan; yang sulit boleh gagal, tidak dipaksa lulus) -----

# (id, argumen foto_sintetis, argumen buat_qr, harus_terbaca)
FOTO = [
    ("kecil-di-tengah", {}, {"box": 6}, True),
    ("diputar-10", {"rotasi": 10}, {"box": 6}, True),
    ("diputar-10-blur-1", {"rotasi": 10, "blur": 1.0}, {"box": 6}, True),
    (
        "diputar-10-blur-1-jpeg-30",
        {"rotasi": 10, "blur": 1.0, "kualitas_jpeg": 30},
        {"box": 6},
        True,
    ),
    ("jpeg-20", {"kualitas_jpeg": 20}, {"box": 6}, True),
    ("qr-sangat-kecil-diputar", {"rotasi": 10}, {"box": 4}, True),
    ("blur-2", {"blur": 2.0}, {"box": 6}, True),
    ("blur-2-qr-sangat-kecil", {"blur": 2.0}, {"box": 4}, False),
    ("blur-3", {"blur": 3.0}, {"box": 6}, False),
]


@pytest.mark.parametrize("isi", ISI_UJI)
@pytest.mark.parametrize(
    ("argumen", "argumen_qr", "wajib"),
    [pytest.param(a, q, w, id=i) for i, a, q, w in FOTO],
)
def test_qr_pada_foto_sintetis(isi, argumen, argumen_qr, wajib):
    foto = foto_sintetis(buat_qr(isi, **argumen_qr), **argumen)
    data = ke_bytes(foto, "JPEG", quality=85)
    assert len(data) <= BATAS_GAMBAR_BYTE, "fixture harus lolos batas ukuran"
    hasil = baca(data)
    if wajib:
        assert hasil == [isi]
    elif hasil != [isi]:
        pytest.xfail("tidak terbaca (batas kemampuan pembaca; dilaporkan, bukan kegagalan)")
    # Bila terbaca padahal tidak diwajibkan: tidak masalah.


def test_jpeg_24_megapiksel_terbaca_dengan_draft():
    """Foto di bawah BATAS_PIKSEL: didekode berskala (draft), tidak penuh."""
    foto = foto_sintetis(buat_qr(URL_UJI, box=14), lebar=8000, tinggi=3000)
    assert foto.width * foto.height <= BATAS_PIKSEL
    data = ke_bytes(foto, "JPEG", quality=70)
    assert len(data) <= BATAS_GAMBAR_BYTE
    gambar = muat_gambar(data)
    assert max(gambar.size) < 8000  # didekode lebih kecil dari aslinya
    assert baca_qr(gambar) == [URL_UJI]


def test_orientasi_exif_diterapkan():
    exif = Image.Exif()
    exif[0x0112] = 6  # putar 90 derajat searah jarum jam saat ditampilkan
    data = ke_bytes(Image.new("L", (120, 60), 200), "JPEG", exif=exif)
    assert muat_gambar(data).size == (60, 120)


def test_hasil_muat_gambar_adalah_grayscale_frame_pertama():
    a, b = Image.new("RGB", (40, 40), "red"), Image.new("RGB", (40, 40), "blue")
    data = ke_bytes(a, "PNG", save_all=True, append_images=[b])  # APNG dua frame
    assert getattr(Image.open(io.BytesIO(data)), "n_frames", 1) == 2
    gambar = muat_gambar(data)
    assert gambar.mode == "L"
    assert gambar.getpixel((5, 5)) == Image.new("RGB", (1, 1), "red").convert("L").getpixel((0, 0))


def test_webp_animasi_hanya_frame_pertama():
    a, b = Image.new("RGB", (40, 40), "red"), Image.new("RGB", (40, 40), "blue")
    data = ke_bytes(a, "WEBP", save_all=True, append_images=[b], duration=100)
    assert getattr(Image.open(io.BytesIO(data)), "n_frames", 1) == 2
    gambar = muat_gambar(data)
    assert gambar.size == (40, 40)
    assert gambar.getpixel((5, 5)) > 60  # merah (~76), bukan biru (~29)


# --- Tanpa QR ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "gambar",
    [
        pytest.param(Image.new("L", (800, 600), 255), id="putih"),
        pytest.param(
            Image.fromarray(np.random.default_rng(3).integers(0, 255, (600, 800), dtype=np.uint8)),
            id="derau",
        ),
        pytest.param(foto_sintetis(Image.new("L", (10, 10), 0), 1200, 900), id="foto-tanpa-qr"),
        pytest.param(Image.new("L", (20, 20), 0), id="lebih-kecil-dari-qr-terkecil"),
        pytest.param(Image.new("L", (1, 1), 0), id="satu-piksel"),
    ],
)
def test_gambar_tanpa_qr_menghasilkan_daftar_kosong(gambar):
    assert baca(ke_bytes(gambar, "PNG")) == []


def test_percobaan_baca_dibatasi_tetap():
    """Gambar besar tanpa QR: paling banyak 2 skala x 2 varian x 2 detektor pemanggilan OpenCV."""
    panggilan = []
    asli = gambar_qr._coba_baca
    gambar_qr._coba_baca = lambda d, c: (panggilan.append(c.shape), asli(d, c))[1]
    try:
        assert baca_qr(Image.new("L", (4000, 3000), 255)) == []
    finally:
        gambar_qr._coba_baca = asli
    assert 1 <= len(panggilan) <= 8
    assert max(max(s) for s in panggilan) <= gambar_qr.SISI_MAKS_ASLI


# --- Ditolak -----------------------------------------------------------------------------------


def tolak(data: bytes) -> GambarDitolak:
    with pytest.raises(GambarDitolak) as info:
        muat_gambar(data)
    assert info.value.pesan and info.value.pesan[0].isupper()
    return info.value


def test_terlalu_besar_ditolak_tanpa_membuka_gambar(monkeypatch):
    def jangan_dibuka(*a, **k):
        raise AssertionError("Image.open tidak boleh dipanggil")

    monkeypatch.setattr(Image, "open", jangan_dibuka)
    assert tolak(b"\x89PNG\r\n\x1a\n" + b"0" * BATAS_GAMBAR_BYTE).kode == "terlalu_besar"


def test_tepat_di_batas_ukuran_tidak_ditolak_karena_ukuran():
    data = ke_bytes(buat_qr(URL_UJI), "PNG")
    data += b"\x00" * (BATAS_GAMBAR_BYTE - len(data))  # data setelah IEND, ukuran persis batas
    assert len(data) == BATAS_GAMBAR_BYTE
    assert baca(data) == [URL_UJI]


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(b"", id="kosong"),
        pytest.param(b"ini hanya teks biasa, bukan gambar", id="teks"),
        pytest.param(b"<html><body>halo</body></html>", id="html"),
        pytest.param(b"%PDF-1.7\n1 0 obj\n", id="pdf"),
        pytest.param(b"PK\x03\x04" + b"\x00" * 64, id="zip"),
        pytest.param(b"\x00" * 4096, id="nol-semua"),
        pytest.param(os.urandom(2048), id="acak"),
        pytest.param(b"BM" + b"teks yang kebetulan berawalan BM", id="teks-berawalan-BM"),
    ],
)
def test_bukan_gambar_ditolak(data):
    assert tolak(data).kode == "bukan_gambar"


def test_teks_berekstensi_png_ditolak_karena_isinya():
    """Nama berkas tidak pernah dilihat; hanya isinya. Teks tetap bukan gambar."""
    assert tolak(b"nama_berkas.png\n" + b"A" * 100).kode == "bukan_gambar"


@pytest.mark.parametrize(
    ("data", "id"),
    [
        (ke_bytes(buat_qr(URL_UJI), "GIF"), "gif"),
        (ke_bytes(buat_qr(URL_UJI), "BMP"), "bmp"),
        (ke_bytes(buat_qr(URL_UJI), "TIFF"), "tiff"),
        (ke_bytes(buat_qr(URL_UJI), "ICO"), "ico"),
        (b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg" width="9"/>', "svg-xml"),
        (b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"></svg>', "svg"),
        (b"\x00\x00\x00\x18ftypheic" + b"\x00" * 32, "heic"),
    ],
)
def test_format_lain_ditolak_walau_gambar_sah(data, id):
    assert tolak(data).kode == "format_tidak_didukung"


def test_gif_bernama_png_ditolak():
    gif = ke_bytes(buat_qr(URL_UJI), "GIF")
    assert tolak(gif).kode == "format_tidak_didukung"  # isinya GIF, apa pun namanya


@pytest.mark.parametrize("format", ["PNG", "JPEG", "WEBP"])
def test_gambar_terpotong_ditolak(format):
    utuh = ke_bytes(buat_qr(PANJANG_UJI, box=10), format)
    for potong in (len(utuh) // 2, len(utuh) - 40):
        assert tolak(utuh[:potong]).kode == "rusak"


def test_png_terpotong_di_tengah_header_ditolak():
    utuh = ke_bytes(buat_qr(URL_UJI), "PNG")
    assert tolak(utuh[:20]).kode == "rusak"


def test_png_dengan_crc_rusak_ditolak():
    data = bytearray(ke_bytes(buat_qr(URL_UJI), "PNG"))
    data[29] ^= 0xFF  # CRC IHDR
    assert tolak(bytes(data)).kode == "rusak"


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(b"\xff\xd8\xff\xe0" + os.urandom(512), id="jpeg-header-palsu-acak"),
        pytest.param(
            b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + b"\x00" * 200, id="jpeg-header-palsu-nol"
        ),
        pytest.param(b"\x89PNG\r\n\x1a\n" + os.urandom(256), id="png-header-palsu"),
        pytest.param(b"RIFF\x24\x00\x00\x00WEBP" + os.urandom(64), id="webp-header-palsu"),
    ],
)
def test_header_palsu_ditolak_bukan_error(data):
    assert tolak(data).kode in {"rusak", "bukan_gambar"}


@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
@pytest.mark.parametrize(
    ("data", "id"),
    [
        # Zona peringatan Pillow (1x-2x batas): bukan galat bawaan, harus tetap ditolak.
        (png_bom(6000, 6000), "png-36MP-zona-peringatan"),
        (jpeg_bom(6000, 5000), "jpeg-30MP-zona-peringatan"),
        (webp_bom(6000, 6000), "webp-36MP-zona-peringatan"),
        # Zona galat Pillow (di atas 2x batas).
        (png_bom(8000, 7000), "png-56MP-zona-galat"),
        (png_bom(60000, 60000), "png-3_6GP"),
        (jpeg_bom(9000, 7000), "jpeg-63MP"),
        (jpeg_bom(65500, 65500), "jpeg-4_2GP"),
        (webp_bom(9000, 9000), "webp-81MP"),
        (webp_bom(16383, 16383), "webp-268MP"),
    ],
)
def test_bom_dimensi_ditolak_sebelum_decode(data, id, monkeypatch):
    assert len(data) < 2000  # berkas kecil, dimensi raksasa
    didecode = []
    asli = ImageFile.ImageFile.load
    monkeypatch.setattr(
        ImageFile.ImageFile, "load", lambda self: (didecode.append(1), asli(self))[1]
    )
    assert tolak(data).kode == "piksel_terlalu_banyak"
    assert didecode == []


def test_bom_mengubah_peringatan_pillow_menjadi_penolakan():
    """Meski pengujian/produksi menjadikan peringatan sebagai galat, hasilnya tetap ditolak."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert tolak(png_bom(6000, 6000)).kode == "piksel_terlalu_banyak"


@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
def test_tepat_di_batas_piksel_tidak_ditolak_karena_piksel():
    """Sedikit di bawah batas: lolos pemeriksaan ukuran (gambar 1-bit hampir kosong, kecil)."""
    lebar = 5_000
    tinggi = BATAS_PIKSEL // lebar  # = tepat BATAS_PIKSEL
    data = ke_bytes(Image.new("1", (lebar, tinggi), 1), "PNG")
    assert len(data) < BATAS_GAMBAR_BYTE
    gambar = muat_gambar(data)  # tidak melempar
    assert gambar.size == (lebar, tinggi)
    assert tolak(png_bom(lebar, tinggi + 1)).kode == "piksel_terlalu_banyak"


def test_bom_teks_png_ditolak_atau_diabaikan_tanpa_memori_berlebih():
    """zTXt yang terurai menjadi 50 MB: dibatasi Pillow (MAX_TEXT_CHUNK), bukan didekompres."""
    data = png_dengan_teks_bom(50 * 1024 * 1024)
    assert len(data) < 200_000
    try:
        muat_gambar(data)
    except GambarDitolak as galat:
        assert galat.kode == "rusak"


# --- Polyglot dan sisa data --------------------------------------------------------------------


def test_png_dengan_data_setelah_iend_diterima():
    data = (
        ke_bytes(buat_qr(URL_UJI), "PNG") + b"PK\x03\x04<script>alert(1)</script>" + os.urandom(300)
    )
    assert baca(data) == [URL_UJI]


def test_jpeg_dengan_arsip_setelah_eoi_diterima():
    data = ke_bytes(buat_qr(URL_UJI), "JPEG", quality=95) + b"PK\x03\x04" + b"\x00" * 500
    assert baca(data) == [URL_UJI]


def test_polyglot_html_di_awal_png_ditolak_bersih():
    """Berkas yang diawali HTML lalu memuat PNG di dalamnya bukan PNG: ditolak, bukan error 500."""
    data = b"<html><body>x</body></html>\n" + ke_bytes(buat_qr(URL_UJI), "PNG")
    assert tolak(data).kode == "bukan_gambar"


@pytest.mark.filterwarnings("ignore:Corrupt EXIF data")
def test_exif_rusak_tidak_menjadi_error_tak_terduga():
    exif = b"Exif\x00\x00MM\x00*\xff\xff\xff\xff" + os.urandom(64)
    data = ke_bytes(buat_qr(URL_UJI), "JPEG", exif=exif)
    try:
        muat_gambar(data)
    except GambarDitolak as galat:
        assert galat.kode == "rusak"


def test_galat_pillow_tak_terduga_menjadi_rusak(monkeypatch):
    def meledak(self, *a, **k):
        raise RuntimeError("galat aneh dari dalam Pillow")

    monkeypatch.setattr(ImageFile.ImageFile, "load", meledak)
    assert tolak(ke_bytes(buat_qr(URL_UJI), "PNG")).kode == "rusak"


def test_memory_error_menjadi_rusak(monkeypatch):
    def habis(self, *a, **k):
        raise MemoryError

    monkeypatch.setattr(ImageFile.ImageFile, "load", habis)
    assert tolak(ke_bytes(buat_qr(URL_UJI), "PNG")).kode == "rusak"


def test_pesan_tidak_memuat_isi_masukan():
    penolakan = tolak(b"RAHASIA-123 bukan gambar")
    assert "RAHASIA" not in penolakan.pesan and "RAHASIA" not in str(penolakan)


# --- Async dan tidak ada penulisan ke disk -----------------------------------------------------


async def test_periksa_gambar_membaca_qr():
    assert await periksa_gambar(ke_bytes(buat_qr(URL_UJI), "PNG")) == [URL_UJI]


async def test_periksa_gambar_tanpa_qr_daftar_kosong():
    assert await periksa_gambar(ke_bytes(Image.new("L", (300, 300), 255), "PNG")) == []


async def test_periksa_gambar_meneruskan_penolakan():
    with pytest.raises(GambarDitolak) as info:
        await periksa_gambar(b"bukan gambar")
    assert info.value.kode == "bukan_gambar"


async def test_periksa_gambar_bersamaan_semuanya_selesai():
    import asyncio

    # 2 diproses + 4 menunggu = 6, tepat di dalam MAKS_DEKODE_BERSAMAAN + MAKS_ANTREAN.
    jumlah = gambar_qr.MAKS_DEKODE_BERSAMAAN + gambar_qr.MAKS_ANTREAN
    data = [ke_bytes(buat_qr(f"https://contoh.id/{i}"), "PNG") for i in range(jumlah)]
    hasil = await asyncio.gather(*(periksa_gambar(d) for d in data))
    assert hasil == [[f"https://contoh.id/{i}"] for i in range(jumlah)]


def _larang_tulis(monkeypatch, catatan: list[str]) -> None:
    def curiga(nama):
        def _(*a, **k):
            catatan.append(nama)
            raise AssertionError(f"{nama} dipanggil: tidak boleh menulis ke disk")

        return _

    for nama in (
        "TemporaryFile",
        "NamedTemporaryFile",
        "mkstemp",
        "mkdtemp",
        "SpooledTemporaryFile",
    ):
        monkeypatch.setattr(tempfile, nama, curiga(f"tempfile.{nama}"))

    buka_asli = builtins.open

    def buka_terjaga(berkas, mode="r", *a, **k):
        if any(c in str(mode) for c in "wax+"):
            catatan.append(f"open({berkas!r}, {mode!r})")
            raise AssertionError("open untuk menulis dipanggil")
        return buka_asli(berkas, mode, *a, **k)

    monkeypatch.setattr(builtins, "open", buka_terjaga)
    os_open_asli = os.open

    def os_open_terjaga(path, flags, *a, **k):
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC):
            catatan.append(f"os.open({path!r})")
            raise AssertionError("os.open untuk menulis dipanggil")
        return os_open_asli(path, flags, *a, **k)

    monkeypatch.setattr(os, "open", os_open_terjaga)


def test_tidak_ada_penulisan_ke_disk(monkeypatch, tmp_path):
    kasus = [
        ke_bytes(buat_qr(URL_UJI), "PNG"),
        ke_bytes(foto_sintetis(buat_qr(URL_UJI, box=6), 2000, 1500), "JPEG", quality=80),
        ke_bytes(buat_qr(URL_UJI), "WEBP"),
        png_bom(60000, 60000),
        b"bukan gambar",
        ke_bytes(buat_qr(URL_UJI), "PNG")[:100],
        ke_bytes(Image.new("L", (3000, 2000), 255), "PNG"),  # tanpa QR
    ]
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    catatan: list[str] = []
    _larang_tulis(monkeypatch, catatan)
    for data in kasus:
        try:
            baca(data)
        except GambarDitolak:
            pass
    assert catatan == []
    assert list(tmp_path.iterdir()) == []


def test_pengaman_tulis_disk_memang_bekerja(monkeypatch):
    """Kontrol negatif: pemantau di atas benar-benar menangkap penulisan."""
    catatan: list[str] = []
    _larang_tulis(monkeypatch, catatan)
    with pytest.raises(AssertionError):
        tempfile.TemporaryFile()
    assert catatan == ["tempfile.TemporaryFile"]


# --- Gambar tipis (temuan peninjau: dulu 500 karena cv2.resize membulatkan lebar ke 0) ---------


@pytest.mark.parametrize(
    ("lebar", "tinggi"),
    [(25, 400_000), (400_000, 25), (21, 1_190_000), (1_190_000, 21)],
    ids=["25x400000", "400000x25", "21x1190000", "1190000x21"],
)
def test_gambar_tipis_ditolak_karena_bentuk(lebar, tinggi):
    data = ke_bytes(Image.new("L", (lebar, tinggi), 255), "PNG")
    assert len(data) < BATAS_GAMBAR_BYTE and lebar * tinggi <= BATAS_PIKSEL
    assert tolak(data).kode == "bentuk_tidak_wajar"


def test_batas_rasio_sisi_tepat_diterima_dan_di_atasnya_ditolak():
    rasio = gambar_qr.RASIO_SISI_MAKS
    tepat = ke_bytes(Image.new("L", (rasio * 200, 200), 255), "PNG")
    assert muat_gambar(tepat).size == (rasio * 200, 200)
    assert tolak(ke_bytes(Image.new("L", (rasio * 200 + 1, 200), 255), "PNG")).kode == (
        "bentuk_tidak_wajar"
    )
    assert tolak(ke_bytes(Image.new("L", (200, rasio * 200 + 1), 255), "PNG")).kode == (
        "bentuk_tidak_wajar"
    )


def test_panorama_dan_tangkapan_layar_hp_diterima():
    for ukuran in [(4000, 1000), (1080, 2400), (3000, 4000)]:  # 1:4, ~1:2,2, 3:4
        assert muat_gambar(ke_bytes(Image.new("L", ukuran, 255), "PNG")).size == ukuran


@pytest.mark.parametrize("ukuran", [(25, 400_000), (400_000, 25), (21, 1_190_000), (21, 21)])
def test_baca_qr_gambar_tipis_langsung_tidak_melempar(ukuran):
    """Jaring pengaman: `baca_qr` dipanggil tanpa `muat_gambar` pun mengembalikan [] saja."""
    assert baca_qr(Image.new("L", ukuran, 255)) == []


@pytest.mark.parametrize("ukuran", [(40, 4000), (4000, 40), (30, 3000), (5000, 30), (2000, 2000)])
def test_skala_tidak_menghasilkan_sisi_pendek_di_bawah_minimum_atau_terlalu_besar(ukuran):
    citra = np.full((ukuran[1], ukuran[0]), 255, np.uint8)
    for hasil in gambar_qr._skala(citra):
        assert min(hasil.shape) >= gambar_qr.SISI_MIN
        assert max(hasil.shape) <= max(gambar_qr.SISI_MAKS_ASLI, max(citra.shape))


def test_galat_opencv_apa_pun_menjadi_tidak_terbaca(monkeypatch):
    def meledak(*a, **k):
        raise cv2.error("galat buatan")

    monkeypatch.setattr(cv2, "resize", meledak)
    assert baca_qr(Image.new("L", (3000, 3000), 255)) == []
    monkeypatch.undo()
    monkeypatch.setattr(gambar_qr, "_coba_baca", meledak)
    assert baca_qr(Image.new("L", (300, 300), 255)) == []


# --- QR berisi karakter non-ASCII (bidi, zero-width) -------------------------------------------

QRIS_UNIKODE = "000201010212" + "5909TOKO\u200bABC\u202e" * 12


def test_qr_unikode_pendek_campur_mode_terbaca():
    isi = "TOKO\u200b ABC \u202eXYZ \u200e Caf\u00e9"
    assert baca(ke_bytes(buat_qr(isi), "PNG")) == [isi]


def test_qr_unikode_panjang_mode_byte_terbaca():
    assert baca(ke_bytes(buat_qr_mode_byte(QRIS_UNIKODE), "PNG")) == [QRIS_UNIKODE]


def test_qr_unikode_panjang_campur_mode_keterbatasan_opencv():
    """Simbol sah (ZXing membacanya) yang mencampur segmen alfanumerik dan byte non-ASCII:
    dekoder OpenCV mengembalikan kosong. Dilaporkan sebagai keterbatasan, bukan kegagalan;
    QRIS sungguhan berisi ASCII (spesifikasi EMVCo)."""
    if baca(ke_bytes(buat_qr(QRIS_UNIKODE), "PNG")) != [QRIS_UNIKODE]:
        pytest.xfail("OpenCV gagal mendekode segmen campuran alfanumerik+byte non-ASCII")
