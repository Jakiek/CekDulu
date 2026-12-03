"""Validasi unggahan gambar dan pembacaan QR (rancangan §6 "Keamanan unggahan" dan §8).

Alur: ``muat_gambar`` (validasi ketat, hasilnya grayscale) lalu ``baca_qr`` (OpenCV).
Route memakai ``periksa_gambar``, yang menjalankan keduanya di **proses anak** dengan tenggat
keras dan batas memori (``app.services.pekerja_qr``). ``muat_gambar`` dan ``baca_qr`` boleh
dipanggil langsung hanya untuk test: detektor OpenCV tidak bisa dibatalkan dan pada gambar
tertentu (kisi pola mirip penanda sudut QR, belasan KB) berjalan puluhan detik dengan memori
ratusan MB, jadi di proses server ia harus selalu lewat proses anak.

Jaminan:
- Format ditentukan dari isi berkas lewat Pillow (hanya PNG, JPEG, WebP), bukan dari nama
  berkas atau Content-Type. Berkas lain ditolak sebelum satu piksel pun didekode.
- Jumlah piksel diperiksa dari header, sebelum decode penuh (anti *decompression bomb*).
- Semua kegagalan Pillow menjadi ``GambarDitolak``; tidak ada yang lolos sebagai error 500.
- Semua di memori: tidak ada berkas sementara, cache, atau log isi gambar. Isi QR (teks dari
  penyerang) tidak pernah dicatat di modul ini. Proses anak dilarang menulis berkas.
- Antrean: paling banyak ``MAKS_DEKODE_BERSAMAAN`` gambar diproses bersamaan; antrean dan waktu
  tunggu dibatasi, selebihnya ``PemeriksaanGambarPenuh`` (route menjawab 503).
"""

from __future__ import annotations

import asyncio
import atexit
import json
import logging
import math
import os
import select
import struct
import subprocess
import sys
import threading
import time
import weakref
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from io import BytesIO

import cv2
import numpy as np
from PIL import (  # noqa: F401  # impor plugin = mendaftarkannya; `formats=` di bawah butuh itu
    Image,
    ImageOps,
    JpegImagePlugin,
    MpoImagePlugin,
    PngImagePlugin,
    WebPImagePlugin,
)

logger = logging.getLogger(__name__)

# --- Konstanta -------------------------------------------------------------------------------

# Sumber: rancangan §6 ("Batas ukuran 2 MB"). 2 MiB. Batas body HTTP (gambar + overhead
# multipart) ada di ``app.keamanan_http.BATAS_BODY_BYTE``.
BATAS_GAMBAR_BYTE = 2 * 1024 * 1024

# Sumber: brief (acuan foto HP 12-50 MP, berkas maksimal 2 MB). Dipilih 25 MP: di tengah acuan,
# cukup untuk foto HP 12-24 MP. Foto 50 MP asli berukuran 10 MB ke atas dan sudah ditolak oleh
# batas 2 MB; yang tersisa di atas 25 MP hanyalah gambar buatan (PNG hampir kosong) yang
# justru berbahaya. Alasan memori: VM web berukuran B1s (rancangan §3) dan RAM-nya
# [placeholder: 1 GiB, dari pengetahuan umum; verifikasi ke dokumentasi Azure]. Pengukuran
# kenaikan RSS pada 25 MP: PNG RGBA ~180 MB (terburuk), PNG RGB ~160 MB, JPEG ~90 MB; dengan
# MAKS_DEKODE_BERSAMAAN = 2 puncaknya ~360 MB. Pada 50 MP angkanya ganda: ~720 MB, cukup
# untuk mematikan proses di B1s. Pillow memberi peringatan di atas batas ini
# dan galat di atas 2x batas (``Image.MAX_IMAGE_PIXELS``); keduanya diperlakukan sebagai ditolak.
BATAS_PIKSEL = 25_000_000

# Sumber: brief ("sisi maksimal ~1600 px") untuk skala utama pembacaan.
SISI_MAKS = 1600
# [placeholder: 2400 = 1,5 x SISI_MAKS; skala kedua untuk foto besar agar QR kecil yang padat
# (QRIS) masih terbaca. Semula 3200, diturunkan atas temuan tinjauan kode: kerja detektor naik
# cepat dengan jumlah piksel. Ditetapkan eksekutor, perlu dikonfirmasi dengan foto HP nyata.]
SISI_MAKS_ASLI = SISI_MAKS * 3 // 2
# [placeholder: 5 = sisi panjang paling banyak 5x sisi pendek. Acuan: tangkapan layar HP ~1:2,2,
# foto 3:4, panorama ~1:4. Gambar yang lebih tipis dari ini tidak masuk akal sebagai foto QR
# dan membuat hasil skala (sisi pendek dibulatkan ke 0) tidak bisa dihitung.]
RASIO_SISI_MAKS = 5
# QR versi 1 berukuran 21 modul; gambar yang lebih kecil dari ini pasti tidak memuat QR.
# Sumber: ISO/IEC 18004 (versi 1 = 21x21 modul).
SISI_MIN = 21

# Proses anak pembaca QR (lihat docstring modul dan ``pekerja_qr``).
# Sumber: arahan tinjauan kode (tenggat keras 4-5 detik). Dekode normal 4000x3000: <1 detik.
TENGGAT_DEKODE_DETIK = 5.0
# [placeholder: 15 detik; waktu menunggu anak selesai mengimpor OpenCV/Pillow. Ditetapkan
# eksekutor; impor di mesin pengembangan ~0,4 detik, VM B1s lebih lambat.]
TENGGAT_MULAI_DETIK = 15.0
# [placeholder: 512 MiB di atas ukuran memori virtual anak setelah impor (`RLIMIT_AS`).
# Pengukuran: decode PNG RGBA 25 MP menaikkan RSS ~180 MB; kisi penanda menaikkan 280 MB (9 s)
# sampai >1 GB (72 s) sebelum diberi batas. Ditetapkan eksekutor.]
BATAS_MEMORI_TAMBAHAN_BYTE = 512 * 1024 * 1024
# [placeholder: pekerja didaur ulang setelah 50 permintaan (bersihkan fragmentasi memori native);
# angka "misalnya 50" dari arahan tinjauan kode.]
DAUR_ULANG_PERMINTAAN = 50
# [placeholder: 2 pekerja bersamaan; membatasi memori dan CPU. Ditetapkan eksekutor.]
MAKS_DEKODE_BERSAMAAN = 2
# [placeholder: paling banyak 4 unggahan menunggu giliran (tiap unggahan di memori sampai 2 MB)
# dan menunggu paling lama 3 detik; selebihnya PemeriksaanGambarPenuh. Ditetapkan eksekutor.]
MAKS_ANTREAN = 4
TENGGAT_ANTRE_DETIK = 3.0
# Balasan anak hanya daftar isi QR; satu QR maksimal ~3 KB (ISO/IEC 18004, versi 40).
_MAKS_JAWABAN_BYTE = 1024 * 1024

# Pembaca yang boleh dicoba Pillow. Foto HP dengan data tambahan (MPO) dibuka oleh pembaca
# JPEG tetapi dilaporkan sebagai "MPO"; frame pertamanya JPEG biasa, jadi diterima juga.
_PEMBACA = ("PNG", "JPEG", "WEBP")
_FORMAT_DITERIMA = (*_PEMBACA, "MPO")
_TAG_ORIENTASI_EXIF = 0x0112

# Pillow memberi peringatan/galat bom di atas batas ini; selaras dengan BATAS_PIKSEL.
Image.MAX_IMAGE_PIXELS = BATAS_PIKSEL

_PESAN: dict[str, str] = {
    "terlalu_besar": (
        "Gambar terlalu besar, maksimal 2 MB. "
        "Coba tangkapan layar, atau foto dengan ukuran lebih kecil."
    ),
    "bukan_gambar": (
        "Berkas ini bukan gambar. Unggah foto atau tangkapan layar QR "
        "berformat PNG, JPEG, atau WebP."
    ),
    "format_tidak_didukung": "Format gambar ini belum didukung. Gunakan PNG, JPEG, atau WebP.",
    "piksel_terlalu_banyak": (
        "Resolusi gambar terlalu besar untuk diproses. Perkecil gambarnya, lalu coba lagi."
    ),
    "bentuk_tidak_wajar": (
        "Bentuk gambar terlalu panjang atau terlalu lebar. "
        "Potong bagian yang berisi QR, lalu coba lagi."
    ),
    "rusak": (
        "Gambar tidak bisa dibuka karena rusak atau terpotong. "
        "Coba foto ulang, atau unggah gambar lain."
    ),
}


class GambarDitolak(Exception):  # noqa: N818  # nama diminta brief
    """Gambar tidak lolos validasi. ``kode`` untuk program, ``pesan`` untuk pengguna awam."""

    def __init__(self, kode: str, pesan: str | None = None) -> None:
        self.kode = kode
        self.pesan = pesan or _PESAN.get(kode, _PESAN["rusak"])
        super().__init__(kode)


# --- Validasi gambar -------------------------------------------------------------------------


def _kenali_format_lain(data: bytes) -> bool:
    """True jika isinya format gambar yang dikenal tetapi tidak didukung (GIF, BMP, SVG, dst.)."""
    kepala = data[:1024]
    if kepala.startswith((b"GIF87a", b"GIF89a", b"II*\x00", b"MM\x00*", b"\x00\x00\x01\x00")):
        return True
    if kepala[:2] == b"BM" and len(kepala) >= 18:
        # Ukuran header DIB yang sah; menghindari teks biasa berawalan "BM".
        return int.from_bytes(kepala[14:18], "little") in (12, 40, 52, 56, 64, 108, 124)
    if kepala[4:8] == b"ftyp":  # HEIC/AVIF
        return True
    teks = kepala.lstrip().lower()
    return teks.startswith((b"<svg", b"<?xml")) or b"<svg" in teks


def _mirip_format_diterima(data: bytes) -> bool:
    kepala = data[:12]
    return kepala.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")) or (
        kepala[:4] == b"RIFF" and kepala[8:12] == b"WEBP"
    )


def _buka(data: bytes) -> Image.Image:
    """Buka dari memori, hanya dengan pembaca PNG/JPEG/WebP; periksa dimensi dari header."""
    try:
        gambar = Image.open(BytesIO(data), formats=list(_PEMBACA))
    except Image.UnidentifiedImageError:
        if _mirip_format_diterima(data):
            raise GambarDitolak("rusak") from None
        if _kenali_format_lain(data):
            raise GambarDitolak("format_tidak_didukung") from None
        raise GambarDitolak("bukan_gambar") from None
    if gambar.format not in _FORMAT_DITERIMA:
        raise GambarDitolak("format_tidak_didukung")
    lebar, tinggi = gambar.size
    if lebar <= 0 or tinggi <= 0:
        raise GambarDitolak("rusak")
    if lebar * tinggi > BATAS_PIKSEL:
        raise GambarDitolak("piksel_terlalu_banyak")
    if max(lebar, tinggi) > RASIO_SISI_MAKS * min(lebar, tinggi):
        raise GambarDitolak("bentuk_tidak_wajar")
    return gambar


def _ke_grayscale(gambar: Image.Image) -> Image.Image:
    mode = gambar.mode
    ada_alpha = mode in ("RGBA", "LA", "PA", "La", "RGBa") or (
        mode == "P" and "transparency" in gambar.info
    )
    if ada_alpha:
        # QR berlatar transparan: tanpa ini latar (0,0,0,0) menjadi hitam dan QR hilang.
        # Dikomposit di atas putih dalam satu kanal (hemat memori dibanding RGBA).
        if mode not in ("RGBA", "LA"):
            gambar = gambar.convert("RGBA")
        abu = gambar.convert("L")
        return Image.composite(abu, Image.new("L", abu.size, 255), gambar.getchannel("A"))
    if mode.startswith("I"):
        # PNG 16-bit: convert("L") langsung memotong nilai di atas 255 menjadi putih.
        return gambar.point(lambda v: v * (1 / 256)).convert("L")
    return gambar.convert("L")


def _buka_dan_ratakan(data: bytes) -> Image.Image:
    # verify() hanya memeriksa struktur (nyata untuk PNG) dan membuat objek tak bisa dipakai,
    # jadi buka ulang. Truncated JPEG/WebP baru ketahuan saat decode di bawah.
    _buka(data).verify()
    gambar = _buka(data)
    gambar.seek(0)  # animasi (APNG/WebP animasi): hanya frame pertama
    if gambar.format in ("JPEG", "MPO"):
        # Dekode JPEG langsung dalam skala 1/2, 1/4, 1/8 bila gambar jauh lebih besar dari yang
        # dibutuhkan pembacaan: memori dan waktu turun drastis. Tidak wajib; abaikan jika gagal.
        lebar, tinggi = gambar.size
        faktor = SISI_MAKS_ASLI / max(lebar, tinggi)
        if faktor < 1:
            try:
                gambar.draft("L", (int(lebar * faktor) + 1, int(tinggi * faktor) + 1))
            except Exception:  # noqa: BLE001, S110  # hanya optimasi
                pass
    if gambar.getexif().get(_TAG_ORIENTASI_EXIF, 1) not in (0, 1):
        gambar = ImageOps.exif_transpose(gambar)
    hasil = _ke_grayscale(gambar)
    hasil.load()
    return hasil


def muat_gambar(data: bytes) -> Image.Image:
    """Validasi ``data`` dan kembalikan gambar grayscale (mode "L"), frame pertama saja.

    Raises:
        GambarDitolak: kode ``terlalu_besar``, ``bukan_gambar``, ``format_tidak_didukung``,
            ``piksel_terlalu_banyak``, atau ``rusak``.
    """
    if len(data) > BATAS_GAMBAR_BYTE:
        raise GambarDitolak("terlalu_besar")
    if not data:
        raise GambarDitolak("bukan_gambar")
    try:
        return _buka_dan_ratakan(bytes(data))
    except GambarDitolak:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise GambarDitolak("piksel_terlalu_banyak") from None
    except Exception as galat:  # noqa: BLE001  # apa pun dari Pillow: ditolak, bukan 500
        raise GambarDitolak("rusak") from galat


# --- Pembacaan QR ----------------------------------------------------------------------------


def _ubah_sisi_panjang(citra: np.ndarray, sisi_baru: int) -> np.ndarray | None:
    """Skala ke `sisi_baru` pada sisi terpanjang; None jika sisi pendeknya jadi < SISI_MIN
    (sebelumnya dibulatkan ke 0 dan membuat `cv2.resize` melempar galat)."""
    tinggi, lebar = citra.shape
    f = sisi_baru / max(tinggi, lebar)
    ukuran = (round(lebar * f), round(tinggi * f))
    if min(ukuran) < SISI_MIN:
        return None
    return cv2.resize(citra, ukuran, interpolation=cv2.INTER_AREA if f < 1 else cv2.INTER_CUBIC)


def _skala(citra: np.ndarray) -> Iterator[np.ndarray]:
    """Urutan skala yang dicoba (tetap, paling banyak 2), dibuat malas. Sisi terpanjang tidak
    pernah melewati SISI_MAKS_ASLI."""
    sisi = max(citra.shape)
    if sisi > SISI_MAKS:
        kedua = citra if sisi <= SISI_MAKS_ASLI else _ubah_sisi_panjang(citra, SISI_MAKS_ASLI)
        kandidat = [_ubah_sisi_panjang(citra, SISI_MAKS), kedua]
    else:
        # Gambar kecil: asli, lalu diperbesar sampai 2x (dibatasi SISI_MAKS_ASLI).
        kandidat = [citra, _ubah_sisi_panjang(citra, min(2 * sisi, SISI_MAKS_ASLI))]
    for k in kandidat:
        if k is not None:
            yield k


def _varian(citra: np.ndarray) -> Iterator[np.ndarray]:
    yield citra
    yield cv2.threshold(citra, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)[1]


def _detektor() -> Iterator[cv2.QRCodeDetector]:
    # Aruco (OpenCV >= 4.8) lebih tahan untuk foto; yang klasik jadi cadangan.
    if hasattr(cv2, "QRCodeDetectorAruco"):
        yield cv2.QRCodeDetectorAruco()
    yield cv2.QRCodeDetector()


def _coba_baca(detektor: cv2.QRCodeDetector, citra: np.ndarray) -> list[str]:
    try:
        ok, isi, _, _ = detektor.detectAndDecodeMulti(citra)
    except cv2.error as galat:
        if galat.code == cv2.Error.StsNoMem:
            raise  # kehabisan memori: hentikan seluruh pembacaan, jangan coba percobaan lain
        return []
    except (UnicodeDecodeError, ValueError):
        # UnicodeDecodeError: QR berisi byte yang bukan UTF-8.
        return []
    return [s for s in isi if s] if ok else []


def baca_qr(gambar: Image.Image) -> list[str]:
    """Baca semua QR di ``gambar``; kembalikan isi unik yang tidak kosong, urutan deteksi.

    Percobaan tetap dan terbatas: paling banyak 2 skala x 2 varian (asli, Otsu) x 2 detektor
    = 8 pemanggilan OpenCV; berhenti pada percobaan pertama yang membaca sesuatu.
    """
    if gambar.mode != "L":
        gambar = gambar.convert("L")
    if min(gambar.size) < SISI_MIN:
        return []
    asli = np.ascontiguousarray(gambar)
    try:
        for skala in _skala(asli):
            for varian in _varian(skala):
                for detektor in _detektor():
                    hasil = _coba_baca(detektor, varian)
                    if hasil:
                        return list(dict.fromkeys(hasil))
    except cv2.error:  # jaring pengaman: galat OpenCV apa pun berarti "tidak terbaca"
        return []
    return []


# --- Proses anak: tenggat keras dan batas memori ---------------------------------------------


class PemeriksaanGambarPenuh(Exception):  # noqa: N818
    """Antrean pembacaan gambar penuh atau terlalu lama; route menjawab 503."""


class _GalatProtokol(Exception):
    pass


class _TulisGagal(Exception):
    """Pipa ke anak putus saat menulis permintaan: anak sudah mati sebelum dipakai."""


class _PekerjaMati(Exception):
    """Anak mati sebelum sempat memproses permintaan ini; aman diulang sekali dengan anak baru."""

    def __init__(self, saat_mulai: bool) -> None:
        super().__init__()
        self.saat_mulai = saat_mulai


def _perintah_pekerja() -> list[str]:
    return [
        sys.executable,
        "-B",
        "-m",
        "app.services.pekerja_qr",
        str(BATAS_MEMORI_TAMBAHAN_BYTE),
    ]


def _lingkungan_pekerja() -> dict[str, str]:
    """Lingkungan minimal: anak memproses data dari orang asing, jadi tidak mewarisi rahasia
    induk (DATABASE_URL dan sebagainya). Jalur impor disamakan dengan induk."""
    return {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "PYTHONPATH": os.pathsep.join(p or os.getcwd() for p in sys.path),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONHASHSEED": "0",
        "LANG": "C.UTF-8",
        # Jangan biarkan pustaka native membuat banyak thread/arena (menambah memori virtual).
        "MALLOC_ARENA_MAX": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "OMP_NUM_THREADS": "1",
    }


class _Pekerja:
    """Satu proses anak yang dipakai ulang. Semua metode sinkron (jalan di thread khusus)."""

    def __init__(self) -> None:
        self.proc = subprocess.Popen(  # noqa: S603  # perintah tetap, tanpa masukan pengguna
            _perintah_pekerja(),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env=_lingkungan_pekerja(),
            close_fds=True,
            bufsize=0,
            start_new_session=True,
        )
        assert self.proc.stdin is not None and self.proc.stdout is not None  # noqa: S101
        self._fd_tulis = self.proc.stdin.fileno()
        self._fd_baca = self.proc.stdout.fileno()
        os.set_blocking(self._fd_tulis, False)
        self.siap = False
        self.dipakai = 0
        self._kunci_io = threading.Lock()

    def hidup(self) -> bool:
        return self.proc.poll() is None

    @staticmethod
    def _tunggu(fd: int, peristiwa: int, sisa: float) -> bool:
        """True jika `fd` siap. `poll`, bukan `select`: `select` melempar ValueError untuk fd
        >= 1024, yang mudah tercapai saat banyak koneksi terbuka."""
        pemilih = select.poll()
        pemilih.register(fd, peristiwa)
        return bool(pemilih.poll(max(0, math.ceil(sisa * 1000))))

    def ada_data_masuk(self) -> bool:
        """Ada byte (atau pipa ditutup) di pipa balasan tanpa kita meminta: balasan basi."""
        return self._tunggu(self._fd_baca, select.POLLIN | select.POLLHUP, 0)

    def _baca(self, n: int, batas_waktu: float) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            sisa = batas_waktu - time.monotonic()
            if sisa <= 0 or not self._tunggu(self._fd_baca, select.POLLIN, sisa):
                raise TimeoutError
            potong = os.read(self._fd_baca, n - len(buf))
            if not potong:
                raise EOFError
            buf += potong
        return bytes(buf)

    def _tulis(self, isi: bytes, batas_waktu: float) -> None:
        tampilan = memoryview(isi)
        while tampilan:
            sisa = batas_waktu - time.monotonic()
            if sisa <= 0 or not self._tunggu(self._fd_tulis, select.POLLOUT, sisa):
                raise TimeoutError
            try:
                n = os.write(self._fd_tulis, tampilan[:65536])
            except BlockingIOError:
                continue
            tampilan = tampilan[n:]

    def _bingkai(self, batas_waktu: float) -> bytes:
        (panjang,) = struct.unpack(">I", self._baca(4, batas_waktu))
        if not 1 <= panjang <= _MAKS_JAWABAN_BYTE:
            raise _GalatProtokol
        return self._baca(panjang, batas_waktu)

    def tunggu_siap(self, tenggat: float) -> None:
        with self._kunci_io:
            if self.siap:
                return
            if self._bingkai(time.monotonic() + tenggat) != b"R":
                raise _GalatProtokol
            self.siap = True

    def kerjakan(self, data: bytes, tenggat: float) -> tuple[bytes, bytes]:
        with self._kunci_io:
            batas_waktu = time.monotonic() + tenggat
            try:
                self._tulis(struct.pack(">I", len(data)) + data, batas_waktu)
            except TimeoutError:
                raise
            except OSError as galat:  # BrokenPipeError dan sejenisnya
                raise _TulisGagal from galat
            jawaban = self._bingkai(batas_waktu)
            if self.ada_data_masuk():  # bingkai lebih dari satu: protokol kacau
                raise _GalatProtokol
            self.dipakai += 1
            return jawaban[:1], jawaban[1:]

    def bunuh(self) -> None:
        """Matikan dulu, tunggu thread yang masih memakai pipa selesai (anak mati membuat
        pipanya EOF sehingga ia segera keluar), baru tutup pipa; menutup fd yang sedang
        dipakai thread lain berisiko mengenai fd baru yang kebetulan bernomor sama."""
        try:
            self.proc.kill()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:  # pragma: no cover  # SIGKILL tidak bisa ditolak
            logger.error("Proses pembaca QR tidak mau berhenti")
        if self._kunci_io.acquire(timeout=5):
            try:
                for pipa in (self.proc.stdin, self.proc.stdout):
                    try:
                        if pipa:
                            pipa.close()
                    except OSError:
                        pass
            finally:
                self._kunci_io.release()


def _buat_pekerja() -> _Pekerja:
    return _Pekerja()


class _Kolam:
    """Kumpulan proses anak yang aman antar-thread dan tidak terikat event loop."""

    def __init__(self) -> None:
        self._kunci = threading.Lock()
        self._menganggur: list[_Pekerja] = []
        self._semua: set[_Pekerja] = set()

    def ambil(self) -> _Pekerja:
        with self._kunci:
            while self._menganggur:
                pekerja = self._menganggur.pop()
                if pekerja.hidup():
                    return pekerja
                self._semua.discard(pekerja)
            pekerja = _buat_pekerja()
            self._semua.add(pekerja)
            return pekerja

    def kembalikan(self, pekerja: _Pekerja) -> None:
        if pekerja.dipakai >= DAUR_ULANG_PERMINTAAN:
            self.buang(pekerja)  # daur ulang berkala
            return
        with self._kunci:
            self._menganggur.append(pekerja)

    def buang(self, pekerja: _Pekerja) -> None:
        pekerja.bunuh()
        with self._kunci:
            self._semua.discard(pekerja)

    def tutup(self) -> None:
        with self._kunci:
            semua, self._semua, self._menganggur = list(self._semua), set(), []
        for pekerja in semua:
            pekerja.bunuh()


_KOLAM = _Kolam()
atexit.register(_KOLAM.tutup)


def tutup_pekerja() -> None:
    """Hentikan semua proses anak (dipanggil saat aplikasi berhenti dan oleh test)."""
    _KOLAM.tutup()


def _jalankan(pekerja: _Pekerja, data: bytes) -> tuple[str, object]:
    """Satu permintaan ke satu anak. Mengembalikan ("ok", daftar), ("tolak", kode) atau
    ("buang", None) (hasilnya `[]` dan anak harus diganti). Tidak menyentuh kolam."""
    try:
        pekerja.tunggu_siap(TENGGAT_MULAI_DETIK)
    except TimeoutError:
        raise RuntimeError("Pembaca QR tidak bisa dijalankan") from None
    except (EOFError, OSError, _GalatProtokol) as galat:
        raise _PekerjaMati(saat_mulai=True) from galat
    if not pekerja.hidup() or pekerja.ada_data_masuk():
        raise _PekerjaMati(saat_mulai=False)  # mati atau berisi balasan basi sebelum dipakai
    try:
        tag, isi = pekerja.kerjakan(data, TENGGAT_DEKODE_DETIK)
    except TimeoutError:
        logger.warning("Pembaca QR dihentikan: melewati %s detik", TENGGAT_DEKODE_DETIK)
        return "buang", None
    except _TulisGagal as galat:
        raise _PekerjaMati(saat_mulai=False) from galat
    except (EOFError, OSError, _GalatProtokol):
        logger.warning("Pembaca QR berhenti mendadak (memori habis, macet, atau protokol kacau)")
        return "buang", None
    if tag == b"O":
        try:
            hasil = json.loads(isi)
        except ValueError:
            return "buang", None
        if isinstance(hasil, list) and all(isinstance(x, str) for x in hasil):
            return "ok", hasil
    elif tag == b"T":
        kode = isi.decode("ascii", "replace")
        return "tolak", kode if kode in _PESAN else "rusak"
    elif tag == b"E":
        logger.warning("Pembaca QR melaporkan galat")
    return "buang", None  # balasan tak dikenal atau galat: mulai dari proses baru


def _periksa_di_pekerja(data: bytes) -> list[str]:
    galat_mati: _PekerjaMati | None = None
    for _ in range(2):  # anak yang mati sebelum dipakai diganti sekali; timeout tidak diulang
        pekerja = _KOLAM.ambil()
        try:
            status, nilai = _jalankan(pekerja, data)
        except _PekerjaMati as galat:
            galat_mati = galat
            _KOLAM.buang(pekerja)
            continue
        except BaseException:
            _KOLAM.buang(pekerja)  # galat apa pun: jangan tinggalkan anak yatim
            raise
        if status == "ok":
            _KOLAM.kembalikan(pekerja)
            return nilai  # type: ignore[return-value]
        if status == "tolak":
            _KOLAM.kembalikan(pekerja)
            raise GambarDitolak(str(nilai))
        _KOLAM.buang(pekerja)
        return []
    assert galat_mati is not None  # noqa: S101
    if galat_mati.saat_mulai:
        raise RuntimeError("Pembaca QR tidak bisa dijalankan") from galat_mati
    logger.warning("Pembaca QR mati dua kali berturut-turut sebelum dipakai")
    return []


@dataclass
class _Antrean:
    semafor: asyncio.Semaphore
    menunggu: int = 0


_antrean_per_loop: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, _Antrean] = (
    weakref.WeakKeyDictionary()
)
_pelaksana: ThreadPoolExecutor | None = None
_kunci_pelaksana = threading.Lock()


def _ambil_pelaksana() -> ThreadPoolExecutor:
    # Thread khusus untuk I/O pipa; kumpulan thread bawaan (dipakai inferensi /cek) tidak ikut.
    global _pelaksana  # noqa: PLW0603
    with _kunci_pelaksana:
        if _pelaksana is None:
            _pelaksana = ThreadPoolExecutor(
                max_workers=MAKS_DEKODE_BERSAMAAN, thread_name_prefix="pembaca-qr"
            )
        return _pelaksana


def _ambil_antrean() -> _Antrean:
    loop = asyncio.get_running_loop()
    antrean = _antrean_per_loop.get(loop)
    if antrean is None:
        antrean = _antrean_per_loop[loop] = _Antrean(asyncio.Semaphore(MAKS_DEKODE_BERSAMAAN))
    return antrean


async def periksa_gambar(data: bytes) -> list[str]:
    """Validasi dan baca QR di proses anak. Daftar kosong = tidak ada QR terbaca (termasuk
    bila pembacaan melewati tenggat atau kehabisan memori; anak dibunuh dan diganti).

    Menunggu giliran di event loop (bukan di thread): paling banyak MAKS_ANTREAN unggahan
    menunggu paling lama TENGGAT_ANTRE_DETIK.

    Raises:
        GambarDitolak: lihat ``muat_gambar``.
        PemeriksaanGambarPenuh: antrean penuh atau terlalu lama; coba lagi sebentar lagi.
        RuntimeError: proses anak tidak bisa dijalankan (galat server, bukan masukan).
    """
    if len(data) > BATAS_GAMBAR_BYTE:
        raise GambarDitolak("terlalu_besar")
    if not data:
        raise GambarDitolak("bukan_gambar")
    antrean = _ambil_antrean()
    if antrean.semafor.locked() and antrean.menunggu >= MAKS_ANTREAN:
        raise PemeriksaanGambarPenuh
    antrean.menunggu += 1
    try:
        await asyncio.wait_for(antrean.semafor.acquire(), TENGGAT_ANTRE_DETIK)
    except TimeoutError:
        raise PemeriksaanGambarPenuh from None
    finally:
        antrean.menunggu -= 1

    loop = asyncio.get_running_loop()
    kerja = loop.run_in_executor(_ambil_pelaksana(), _periksa_di_pekerja, bytes(data))

    def selesai(f: asyncio.Future[list[str]]) -> None:
        antrean.semafor.release()  # giliran baru dilepas setelah thread benar-benar selesai
        if not f.cancelled():
            f.exception()  # tandai terambil: pemanggil mungkin sudah dibatalkan

    kerja.add_done_callback(selesai)
    return await asyncio.shield(kerja)
