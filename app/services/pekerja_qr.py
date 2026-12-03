"""Proses anak pembaca QR: `python -m app.services.pekerja_qr [tambahan_memori_byte]`.

Dijalankan oleh `app.services.gambar_qr` (jangan dipanggil langsung). Alasan proses terpisah:
detektor QR OpenCV adalah kode native yang tidak bisa dibatalkan dari thread, dan satu gambar
berukuran belasan KB yang berisi banyak pola mirip penanda sudut QR bisa membuatnya berjalan
puluhan detik sambil memakan memori ratusan MB. Di proses anak, induk bisa membunuhnya kapan
saja (tenggat keras) dan memori anak dibatasi `RLIMIT_AS`.

Protokol lewat pipe (stdin/stdout), tanpa berkas:
- anak mengirim satu bingkai `R` setelah siap;
- induk mengirim bingkai berisi byte gambar mentah; anak membalas satu bingkai:
  `O` + JSON daftar isi QR, `T` + kode penolakan, atau `E` (galat; anak lalu keluar jika
  penyebabnya kehabisan memori);
- bingkai = 4 byte panjang (big-endian) + isi. EOF di stdin = anak keluar.

Anak tidak mewarisi rahasia induk (lingkungannya disaring oleh pemanggil), tidak bisa menulis
berkas biasa (`RLIMIT_FSIZE` 0) dan tidak membuat core dump (`RLIMIT_CORE` 0).
"""

from __future__ import annotations

import json
import os
import resource
import signal
import struct
import sys
from typing import BinaryIO

PR_SET_PDEATHSIG = 1  # linux/prctl.h
TAMBAHAN_MEMORI_BAWAAN = 512 * 1024 * 1024
MAKS_MASUK_BYTE = 4 * 1024 * 1024  # jauh di atas batas gambar; hanya sabuk pengaman protokol


def matikan_bersama_induk() -> None:
    """Linux: SIGKILL untuk anak saat induk mati (PR_SET_PDEATHSIG). Pelengkap EOF di stdin,
    yang tidak membantu bila anak sedang sibuk di kode native. Aman jika gagal (non-Linux).
    Catatan: "induk" di sini adalah thread yang membuat proses; kolam di induk memakai thread
    khusus yang hidup selama proses induk."""
    try:
        import ctypes

        libc = ctypes.CDLL(None, use_errno=True)
        libc.prctl(PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0)
    except (OSError, AttributeError):
        pass


def _ukuran_memori_virtual() -> int | None:
    try:
        with open("/proc/self/statm", encoding="ascii") as f:
            return int(f.read().split()[0]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError):
        return None  # bukan Linux: batas memori dilewati


def batasi_sumber_daya(tambahan_memori: int) -> None:
    """Batasi anak setelah semua impor selesai. `RLIMIT_AS` dikalibrasi dari ukuran memori
    virtual saat ini, karena angka mutlak sangat bergantung pada pustaka yang dimuat."""
    for jenis in (resource.RLIMIT_CORE, resource.RLIMIT_FSIZE):
        try:
            resource.setrlimit(jenis, (0, 0))
        except (ValueError, OSError):
            pass
    dasar = _ukuran_memori_virtual()
    if dasar is not None:
        batas = dasar + tambahan_memori
        try:
            resource.setrlimit(resource.RLIMIT_AS, (batas, batas))
        except (ValueError, OSError):
            pass


def _baca_tepat(f: BinaryIO, n: int) -> bytes | None:
    """n byte, atau None jika EOF tepat di awal; EOFError jika terputus di tengah."""
    buf = bytearray()
    while len(buf) < n:
        potong = f.read(n - len(buf))
        if not potong:
            if not buf:
                return None
            raise EOFError
        buf += potong
    return bytes(buf)


def _baca_bingkai(f: BinaryIO) -> bytes | None:
    kepala = _baca_tepat(f, 4)
    if kepala is None:
        return None
    (panjang,) = struct.unpack(">I", kepala)
    if panjang > MAKS_MASUK_BYTE:
        raise ValueError("bingkai terlalu besar")
    return _baca_tepat(f, panjang) if panjang else b""


def _kirim(f: BinaryIO, isi: bytes) -> None:
    f.write(struct.pack(">I", len(isi)) + isi)


def main(argv: list[str]) -> int:
    tambahan = int(argv[1]) if len(argv) > 1 else TAMBAHAN_MEMORI_BAWAAN
    matikan_bersama_induk()
    # Kanal protokol = salinan fd 1; fd 1 sendiri dialihkan ke stderr supaya cetakan liar dari
    # pustaka native tidak merusak bingkai.
    keluar = os.fdopen(os.dup(1), "wb", buffering=0)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    masuk = open(0, "rb", buffering=0, closefd=False)  # noqa: SIM115

    import cv2

    cv2.setNumThreads(1)
    from app.services.gambar_qr import GambarDitolak, baca_qr, muat_gambar

    batasi_sumber_daya(tambahan)
    _kirim(keluar, b"R")
    while True:
        try:
            data = _baca_bingkai(masuk)
        except (EOFError, ValueError):
            return 1
        if data is None:
            return 0
        try:
            isi = baca_qr(muat_gambar(data))
            _kirim(keluar, b"O" + json.dumps(isi).encode("ascii"))
        except GambarDitolak as galat:
            _kirim(keluar, b"T" + galat.kode.encode("ascii"))
        except MemoryError:
            _kirim(keluar, b"E")
            os._exit(1)  # keadaan setelah kehabisan memori tidak bisa dipercaya
        except Exception:  # noqa: BLE001  # apa pun: lapor galat, tetap hidup
            _kirim(keluar, b"E")


if __name__ == "__main__":
    sys.exit(main(sys.argv))
