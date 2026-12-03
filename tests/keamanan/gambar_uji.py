"""Pembuat gambar uji. Semua dibuat saat test berjalan; tidak ada berkas biner di repo."""

from __future__ import annotations

import io
import struct
import zlib

import numpy as np
import qrcode
from PIL import Image, ImageFilter

URL_UJI = "https://contoh.id/undangan-pernikahan?ref=abc123"
TEKS_UJI = "Halo, ini teks biasa di dalam QR."
# Mirip QRIS dinamis (~200 karakter): bukan QRIS sungguhan, hanya panjang dan susunannya.
PANJANG_UJI = (
    "00020101021226670016COM.CONTOH.WWW0118936005030000087914021412345678901234"
    "5204581253033605802ID5909TOKO UJI 6007JAKARTA61051234062070703A0163041D3F"
    "00020101021226670016COM.CONTOH.WWW01189360050300000879"
)


def buat_qr(teks: str | bytes, box: int = 10, border: int = 4) -> Image.Image:
    q = qrcode.QRCode(
        box_size=box, border=border, error_correction=qrcode.constants.ERROR_CORRECT_M
    )
    q.add_data(teks)
    q.make(fit=True)
    return q.make_image(fill_color="black", back_color="white").convert("L")


def buat_qr_mode_byte(teks: str, box: int = 6) -> Image.Image:
    """QR dengan seluruh isi dalam satu segmen mode byte (UTF-8), tanpa campuran mode."""
    q = qrcode.QRCode(box_size=box, border=4, error_correction=qrcode.constants.ERROR_CORRECT_M)
    q.add_data(qrcode.util.QRData(teks, mode=qrcode.util.MODE_8BIT_BYTE))
    q.make(fit=True)
    return q.make_image(fill_color="black", back_color="white").convert("L")


def ke_bytes(gambar: Image.Image, format: str, **opsi) -> bytes:
    buf = io.BytesIO()
    gambar.save(buf, format, **opsi)
    return buf.getvalue()


def foto_sintetis(
    qr: Image.Image,
    lebar: int = 4000,
    tinggi: int = 3000,
    rotasi: float = 0,
    blur: float = 0,
    kualitas_jpeg: int | None = None,
    seed: int = 7,
) -> Image.Image:
    """QR di tengah kanvas besar berlatar derau abu-abu, lalu diputar/diburamkan/dikompres."""
    if rotasi:
        qr = qr.rotate(rotasi, expand=True, fillcolor=255)
    # Latar mirip permukaan nyata: bercak halus berskala besar ditambah derau sensor tipis.
    # (Derau penuh tidak termampatkan, sehingga JPEG-nya jauh di atas batas 2 MB.)
    acak = np.random.default_rng(seed)
    bercak = Image.fromarray(acak.integers(110, 220, (tinggi // 100, lebar // 100), dtype=np.uint8))
    bercak = np.asarray(bercak.resize((lebar, tinggi), Image.Resampling.BICUBIC), dtype=np.int16)
    derau = acak.integers(-4, 5, (tinggi, lebar), dtype=np.int16)
    kanvas = Image.fromarray(np.clip(bercak + derau, 0, 255).astype(np.uint8))
    kanvas.paste(qr, ((lebar - qr.width) // 2, (tinggi - qr.height) // 2))
    if blur:
        kanvas = kanvas.filter(ImageFilter.GaussianBlur(blur))
    if kualitas_jpeg is not None:
        kanvas = Image.open(io.BytesIO(ke_bytes(kanvas, "JPEG", quality=kualitas_jpeg)))
        kanvas = kanvas.convert("L")
    return kanvas


def _chunk_png(tipe: bytes, isi: bytes) -> bytes:
    return struct.pack(">I", len(isi)) + tipe + isi + struct.pack(">I", zlib.crc32(tipe + isi))


def png_bom(lebar: int, tinggi: int) -> bytes:
    """PNG sah yang header-nya mengaku berukuran besar; datanya hanya beberapa byte."""
    ihdr = struct.pack(">IIBBBBB", lebar, tinggi, 1, 0, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk_png(b"IHDR", ihdr)
        + _chunk_png(b"IDAT", zlib.compress(b"\x00" * 16))
        + _chunk_png(b"IEND", b"")
    )


def png_dengan_teks_bom(ukuran_terurai: int) -> bytes:
    """PNG kecil dengan chunk zTXt yang terurai menjadi `ukuran_terurai` byte."""
    asli = ke_bytes(Image.new("L", (32, 32), 255), "PNG")
    ztxt = _chunk_png(b"zTXt", b"k\x00\x00" + zlib.compress(b"\x00" * ukuran_terurai, 9))
    sebelum_idat = asli.index(b"IDAT") - 4
    return asli[:sebelum_idat] + ztxt + asli[sebelum_idat:]


def jpeg_bom(lebar: int, tinggi: int) -> bytes:
    """JPEG kecil dengan SOF0 diubah supaya mengaku berukuran besar."""
    data = bytearray(ke_bytes(Image.new("L", (16, 16), 128), "JPEG"))
    i = data.index(b"\xff\xc0")  # SOF0: FFC0, panjang(2), presisi(1), tinggi(2), lebar(2)
    data[i + 5 : i + 7] = struct.pack(">H", tinggi)
    data[i + 7 : i + 9] = struct.pack(">H", lebar)
    return bytes(data)


def webp_bom(lebar: int, tinggi: int) -> bytes:
    """WebP lossy kecil dengan dimensi di header VP8 diubah (maks 14 bit per sisi)."""
    data = bytearray(ke_bytes(Image.new("RGB", (64, 64), "white"), "WEBP", lossless=False))
    i = data.index(b"VP8 ")
    data[i + 14 : i + 16] = struct.pack("<H", lebar)
    data[i + 16 : i + 18] = struct.pack("<H", tinggi)
    return bytes(data)


def png_kisi_penanda(jumlah: int = 30, skala: int = 3) -> bytes:
    """Kisi `jumlah x jumlah` pola 1:1:3:1:1 (mirip penanda sudut QR), belasan KB.

    Pembaca QR OpenCV tanpa pengaman menghabiskan puluhan detik dan memori ratusan MB di sini.
    """
    unit = np.zeros((7, 7), np.uint8)
    unit[1:6, 1:6] = 255
    unit[2:5, 2:5] = 0
    sel = np.pad(unit, ((0, 1), (0, 1)), constant_values=255).repeat(skala, 0).repeat(skala, 1)
    return ke_bytes(Image.fromarray(np.tile(sel, (jumlah, jumlah))), "PNG", optimize=True)
