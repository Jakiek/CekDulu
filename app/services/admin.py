"""Login Admin: hash password, cookie sesi bertanda tangan, dan token CSRF (rancangan §8, §9).

Tanpa tabel sesi. Semua keadaan ada di cookie yang ditandatangani HMAC-SHA256 dengan rahasia
``KUNCI_SESI_ADMIN`` (harus sama di semua VM). Modul ini murni logika (tanpa FastAPI); route
dan dependensinya ada di ``app.routes.admin``.

Cookie sesi (``v1.<admin_id>.<terbit>.<sidik>.<tanda>``):
- ``terbit``: detik epoch saat login. Kedaluwarsa mutlak ``MASA_SESI_DETIK``.
- ``sidik``: 64 bit pertama HMAC (berkunci) dari ``password_hash`` saat login. Mengganti
  password (atau rehash otomatis) mengubah sidik, jadi semua sesi lama gugur.
- ``tanda``: HMAC-SHA256 atas empat bagian pertama dengan subkunci khusus sesi.
- Penghapusan admin gugurkan sesi karena route memuat baris admin dari DB di setiap request.
- Batasan yang disengaja: sesi tak bisa dicabut satu per satu dari server (stateless).
  Pencabutan lewat ganti password, hapus admin, atau ganti ``KUNCI_SESI_ADMIN`` (semua sesi).

Satu rahasia, subkunci terpisah per tujuan (``sesi``, ``csrf``, ``sidik``) lewat HMAC, supaya
tanda tangan satu tujuan tidak bisa dipakai untuk tujuan lain.

Token CSRF = HMAC(subkunci csrf, cookie sesi). Terikat ke sesi; berganti tiap login.
Untuk formulir login (belum ada sesi) dipakai nonce acak di cookie pra-login singkat.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import re
import secrets
import time
from dataclasses import dataclass

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Admin

logger = logging.getLogger(__name__)

NAMA_ENV_KUNCI = "KUNCI_SESI_ADMIN"
# Sumber: brief ("minimal 32 byte").
KUNCI_MIN_BYTE = 32
# Sumber: brief ("kedaluwarsa absolut 8 jam").
MASA_SESI_DETIK = 8 * 60 * 60
# [placeholder: 60 detik; toleransi selisih jam antar-VM untuk ``terbit`` yang tampak di masa
# depan. Keputusan eksekutor, belum ada sumber.]
TOLERANSI_JAM_DETIK = 60
# [placeholder: 15 menit; umur cookie pra-login (nonce CSRF formulir masuk). Brief hanya
# menyebut "singkat"; sama dengan jendela laju login.]
MASA_FORM_MASUK_DETIK = 15 * 60
# Sumber: brief ("minimal 12 karakter").
PASSWORD_MIN = 12
# [placeholder: 256 karakter; batas atas agar input raksasa tidak dihash. Keputusan eksekutor.]
PASSWORD_MAKS = 256
# [placeholder: 3-32 karakter ASCII huruf kecil, angka, titik, garis bawah, strip. Keputusan
# eksekutor: mencegah username bermakna ganda. Non-ASCII ditolak SEBELUM ``lower()`` karena
# ``lower()`` memetakan sebagian karakter Unicode ke ASCII (Kelvin sign U+212A menjadi "k",
# sehingga "Kevin" dengan U+212A lolos sebagai "kevin").]
POLA_USERNAME = re.compile(r"[a-z0-9][a-z0-9._-]{2,31}")
# [placeholder: 16 heks = 64 bit; panjang sidik password di cookie. Sidik tak berdiri sendiri
# (selalu di bawah tanda tangan 256 bit), jadi cukup untuk mendeteksi ganti password.]
PANJANG_SIDIK = 16

_VERSI = "v1"
_POLA_COOKIE = re.compile(
    rf"{_VERSI}\.([0-9]{{1,10}})\.([0-9]{{1,12}})\.([0-9a-f]{{{PANJANG_SIDIK}}})\.([A-Za-z0-9_-]{{43}})"
)
_POLA_NONCE = re.compile(r"[A-Za-z0-9_-]{22}")
BYTE_NONCE = 16  # 128 bit, sama dengan token Bagikan (rancangan §7).

# Parameter bawaan argon2-cffi = profil RFC 9106 "low memory" (argon2id, t=3, m=64 MiB, p=4).
# Sumber: dokumentasi argon2-cffi (``argon2.profiles.RFC_9106_LOW_MEMORY``).
HASHER = PasswordHasher()
# Hash tiruan untuk menyamakan waktu saat username tidak ada (dihitung sekali saat impor,
# supaya permintaan pertama pun tidak lebih cepat dari yang lain).
_HASH_TIRUAN = HASHER.hash(secrets.token_urlsafe(24))


def sekarang() -> int:
    """Detik epoch (jam dinding, bukan monotonic: nilainya dibandingkan lintas proses/VM)."""
    return int(time.time())


# ------------------------------------------------------------------ kunci


def kunci_dari_env() -> bytes | None:
    """Rahasia sesi dari env; ``None`` (fitur Admin mati) jika kosong atau kurang dari 32 byte."""
    nilai = os.environ.get(NAMA_ENV_KUNCI, "").encode("utf-8")
    return nilai if len(nilai) >= KUNCI_MIN_BYTE else None


def _turunkan(kunci: bytes, tujuan: bytes) -> bytes:
    return hmac.new(kunci, b"cekdulu-admin|" + tujuan, hashlib.sha256).digest()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _tanda(subkunci: bytes, data: bytes) -> str:
    return _b64(hmac.new(subkunci, data, hashlib.sha256).digest())


def sama(a: str, b: str) -> bool:
    """Perbandingan waktu-konstan; aman untuk str non-ASCII (dibandingkan sebagai byte)."""
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


# ------------------------------------------------------------------ cookie sesi


@dataclass(frozen=True)
class DataSesi:
    admin_id: int
    terbit: int
    sidik: str


def sidik_password(kunci: bytes, password_hash: str) -> str:
    mac = hmac.new(_turunkan(kunci, b"sidik"), password_hash.encode("utf-8"), hashlib.sha256)
    return mac.hexdigest()[:PANJANG_SIDIK]


def buat_cookie_sesi(
    kunci: bytes, admin_id: int, password_hash: str, waktu: int | None = None
) -> str:
    terbit = sekarang() if waktu is None else waktu
    isi = f"{_VERSI}.{admin_id}.{terbit}.{sidik_password(kunci, password_hash)}"
    return f"{isi}.{_tanda(_turunkan(kunci, b'sesi'), isi.encode('ascii'))}"


def baca_cookie_sesi(kunci: bytes, cookie: str | None, waktu: int | None = None) -> DataSesi | None:
    """Data sesi jika bentuk, tanda tangan, dan umur sah; selain itu ``None`` (tanpa alasan)."""
    if cookie is None:
        return None
    cocok = _POLA_COOKIE.fullmatch(cookie)
    if cocok is None:
        return None
    isi, _, tanda = cookie.rpartition(".")
    harapan = _tanda(_turunkan(kunci, b"sesi"), isi.encode("ascii"))
    if not sama(harapan, tanda):
        return None
    data = DataSesi(int(cocok.group(1)), int(cocok.group(2)), cocok.group(3))
    umur = (sekarang() if waktu is None else waktu) - data.terbit
    if umur < -TOLERANSI_JAM_DETIK or umur >= MASA_SESI_DETIK:
        return None
    return data


# ------------------------------------------------------------------ CSRF


def token_csrf_sesi(kunci: bytes, cookie_sesi: str) -> str:
    return _tanda(_turunkan(kunci, b"csrf"), b"sesi|" + cookie_sesi.encode("utf-8"))


def buat_nonce() -> str:
    return secrets.token_urlsafe(BYTE_NONCE)


def nonce_wajar(nonce: str | None) -> bool:
    return nonce is not None and _POLA_NONCE.fullmatch(nonce) is not None


def token_csrf_pra(kunci: bytes, nonce: str) -> str:
    return _tanda(_turunkan(kunci, b"csrf"), b"pra|" + nonce.encode("utf-8"))


# ------------------------------------------------------------------ akun


class DataAdminTidakValid(ValueError):
    """Username atau password tidak memenuhi syarat; pesannya aman ditampilkan."""


def normalisasi_username(username: str) -> str | None:
    nama = username.strip()
    if not nama.isascii():
        return None
    nama = nama.lower()
    return nama if POLA_USERNAME.fullmatch(nama) else None


def jejak_username(kunci: bytes, username: str) -> str:
    """8 heks HMAC (berkunci) dari isian username, untuk mengorelasikan baris log gagal-login.

    Isian username tidak pernah masuk log: orang kerap salah mengetik password di kolom itu.
    HMAC berkunci (bukan SHA-256 polos) agar jejaknya tak bisa dipakai menebak isian secara luring.
    """
    isian = username.strip().lower().encode("utf-8", "replace")
    return hmac.new(_turunkan(kunci, b"log"), isian, hashlib.sha256).hexdigest()[:8]


def periksa_syarat(username: str, password: str) -> str:
    """Username ternormalisasi, atau ``DataAdminTidakValid``."""
    nama = normalisasi_username(username)
    if nama is None:
        raise DataAdminTidakValid(
            "Username 3-32 karakter: huruf kecil, angka, titik, garis bawah, atau strip."
        )
    if len(password) < PASSWORD_MIN:
        raise DataAdminTidakValid(f"Password minimal {PASSWORD_MIN} karakter.")
    if len(password) > PASSWORD_MAKS:
        raise DataAdminTidakValid(f"Password maksimal {PASSWORD_MAKS} karakter.")
    return nama


def _verifikasi(password_hash: str, password: str) -> bool:
    try:
        return bool(HASHER.verify(password_hash, password))
    except VerificationError:
        return False
    except InvalidHashError:
        logger.error("Hash password admin rusak; login ditolak")
        return False


async def cari_admin(sesi: AsyncSession, nama: str) -> Admin | None:
    return await sesi.scalar(select(Admin).where(Admin.username == nama))


async def autentikasi(sesi: AsyncSession, username: str, password: str) -> Admin | None:
    """Admin jika username dan password cocok. Satu verifikasi argon2 selalu dijalankan.

    Username tak ada (atau bentuknya tak valid) diverifikasi terhadap hash tiruan, sehingga
    waktu respons tidak membedakan "user tidak ada" dari "password salah".
    """
    nama = normalisasi_username(username)
    admin = await cari_admin(sesi, nama) if nama else None
    panjang_ok = len(password) <= PASSWORD_MAKS
    cocok = _verifikasi(
        admin.password_hash if admin else _HASH_TIRUAN,
        password if panjang_ok else "",
    )
    if admin is None or not cocok or not panjang_ok:
        return None
    if HASHER.check_needs_rehash(admin.password_hash):
        admin.password_hash = HASHER.hash(password)  # sidik berubah: sesi lain gugur
        await sesi.commit()
    return admin


async def simpan_admin(sesi: AsyncSession, username: str, password: str) -> bool:
    """Buat admin, atau perbarui password jika sudah ada. True jika baru dibuat.

    Memperbarui password mengubah ``password_hash`` sehingga sidik di cookie lama tak cocok.
    """
    nama = periksa_syarat(username, password)
    hash_baru = HASHER.hash(password)
    admin = await cari_admin(sesi, nama)
    if admin is None:
        sesi.add(Admin(username=nama, password_hash=hash_baru))
    else:
        admin.password_hash = hash_baru
    await sesi.commit()
    return admin is None
