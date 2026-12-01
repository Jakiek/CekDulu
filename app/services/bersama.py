"""Bagikan ke keluarga (rancangan §7, tabel `hasil_bersama` di §8).

Token mentah hanya dikembalikan sekali ke pemanggil (untuk URL `/h/<token>`). Yang masuk
ke DB hanya hash SHA-256-nya, jadi bocornya DB tidak membuat tautan bisa dibuat ulang.

Ringkasan dibentuk dari objek `Putusan` (bukan teks bebas), jadi teks pesan tidak punya
jalur masuk. Sebagai lapis kedua, `alasan` dan `saran` tetap disaring (URL, deretan angka,
dan email diganti penanda), dan domain disamarkan agar tidak bisa diklik.

Kontrak transaksi: fungsi tulis (`buat_hasil_bersama`, `buka_hasil_bersama`,
`bersihkan_kedaluwarsa`) meng-`commit` sesi yang diberikan, termasuk pekerjaan lain yang
belum di-commit di sesi itu. Karena itu route memanggilnya di akhir unit kerjanya.
"""

from __future__ import annotations

import hashlib
import ipaddress
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import HasilBersama
from app.services.fitur_url import domain_terdaftar, domain_valid, pecah_url
from app.services.privasi import buang_tak_terlihat, saring_data_pribadi
from app.services.putusan import JUDUL, Putusan

# Sumber: rancangan §7 ("Kedaluwarsa 7 hari").
MASA_BERLAKU = timedelta(days=7)
# Sumber: rancangan §7 (`secrets.token_urlsafe(16)` = 128 bit).
BYTE_TOKEN = 16
# Panjang base64 urlsafe tanpa padding dari BYTE_TOKEN byte (22 untuk 16 byte).
PANJANG_TOKEN = (BYTE_TOKEN * 4 + 2) // 3
# Sumber: brief awal ("tabrakan hash -> coba ulang maks 3 kali").
PERCOBAAN_MAKS = 3
# Sumber: brief awal (contoh batas "alasan maks 300 karakter"); sama untuk judul dan saran.
PANJANG_ALASAN_MAKS = 300
PANJANG_SARAN_MAKS = 300
# Sumber: default `maks` pada `ekstrak_url` di `app.services.fitur_url` (5 URL per pesan).
DOMAIN_MAKS = 5
# Sumber: brief awal (dua huruf pertama label dipertahankan).
HURUF_TERLIHAT = 2

KUNCI_RINGKASAN = frozenset({"tingkat", "judul", "alasan", "saran", "domain_tersamar", "ada_apk"})

_POLA_TOKEN = re.compile(rf"[A-Za-z0-9_-]{{{PANJANG_TOKEN}}}")
_NAMA_UNIK_TOKEN = "uq_hasil_bersama_token_hash"  # noqa: S105 (nama constraint, bukan rahasia)

StatusBuka = Literal["ok", "kedaluwarsa", "tidak_ada"]


@dataclass(frozen=True)
class HasilBuka:
    status: StatusBuka
    ringkasan: dict[str, Any] | None = None


def buat_token() -> str:
    return secrets.token_urlsafe(BYTE_TOKEN)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _token_wajar(token: object) -> bool:
    return isinstance(token, str) and _POLA_TOKEN.fullmatch(token) is not None


def _waktu(sekarang: datetime | None) -> datetime:
    if sekarang is None:
        return datetime.now(UTC)
    if sekarang.tzinfo is None:
        raise ValueError("`sekarang` harus berzona waktu (timezone-aware).")
    return sekarang


def _ip_atau_none(teks: str):
    try:
        return ipaddress.ip_address(teks.strip("[]"))
    except ValueError:
        return None


def _samarkan_ip(ip) -> str:
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if ip.version == 4:
        return ".".join([*str(ip).split(".")[:3], "*"])
    return ":".join([*ip.exploded.split(":")[:7], "*"])


def _samarkan_label(label: str) -> str:
    terlihat = min(HURUF_TERLIHAT, len(label) - 1)
    return label[:terlihat] + "*" * (len(label) - terlihat)


def samarkan_domain(domain: str) -> str:
    """Samarkan label paling kiri dari domain terdaftar; akhiran (TLD) tetap utuh.

    `hadiah-bri.xyz` -> `ha********.xyz`, `bit.ly` -> `bi*.ly`. Label pendek tetap
    mendapat minimal satu `*`. Untuk IP (termasuk IPv4-mapped IPv6), oktet atau grup
    terakhir menjadi `*`. Jika akhiran tidak dikenal, label paling kiri dari seluruh host
    disamarkan dan label tengah menjadi `*` semua (`login.evil.zzzz` -> `lo***.****.zzzz`),
    sehingga domain sebenarnya tidak tampil utuh. Spasi dan karakter tak terlihat dibuang.
    Masukan boleh berupa domain polos atau URL; masukan tak terbaca menghasilkan "".
    """
    teks = buang_tak_terlihat(domain)
    if not teks:
        return ""
    ip = _ip_atau_none(teks)
    host = ""
    if ip is None:
        try:
            host = (pecah_url(teks).hostname or "").rstrip(".")
        except ValueError:
            return ""
        if not host:
            return ""
        ip = _ip_atau_none(host)
    if ip is not None:
        return _samarkan_ip(ip)
    if domain_valid(host):
        terdaftar = domain_terdaftar(host).lower().rstrip(".")
        label, titik, akhiran = terdaftar.partition(".")
        return _samarkan_label(label) + titik + akhiran
    label_host = host.split(".")
    if len(label_host) == 1:
        return _samarkan_label(label_host[0])
    kiri = [_samarkan_label(label_host[0]), *("*" * len(x) for x in label_host[1:-1])]
    return ".".join([*kiri, label_host[-1]])


def _potong(teks: str, maks: int) -> str:
    if len(teks) <= maks:
        return teks
    return teks[: maks - 1].rstrip() + "…"


def susun_ringkasan(putusan: Putusan) -> dict[str, Any]:
    """Susun ringkasan yang aman dibagikan dari `Putusan`. Fungsi murni.

    Hanya `tingkat`, `judul`, `alasan_utama`, `saran`, `ada_apk`, dan `domain` yang dipakai.
    Teks pesan tidak punya jalur masuk; `alasan_utama` dan `saran` tetap disaring.
    """
    if putusan.tingkat not in JUDUL:
        raise ValueError(f"Tingkat putusan tidak dikenal: {putusan.tingkat!r}")
    tersamar: list[str] = []
    for item in putusan.domain:
        hasil = samarkan_domain(item)
        if hasil and hasil not in tersamar:
            tersamar.append(hasil)
        if len(tersamar) >= DOMAIN_MAKS:
            break
    return {
        "tingkat": putusan.tingkat,
        "judul": _potong(saring_data_pribadi(putusan.judul), PANJANG_ALASAN_MAKS),
        "alasan": _potong(saring_data_pribadi(putusan.alasan_utama), PANJANG_ALASAN_MAKS),
        "saran": _potong(saring_data_pribadi(putusan.saran), PANJANG_SARAN_MAKS),
        "domain_tersamar": tersamar,
        "ada_apk": bool(putusan.ada_apk),
    }


def _tabrakan_token(galat: IntegrityError) -> bool:
    diag = getattr(galat.orig, "diag", None)
    return getattr(diag, "constraint_name", None) == _NAMA_UNIK_TOKEN


async def buat_hasil_bersama(
    sesi: AsyncSession,
    pemeriksaan_id,
    ringkasan: dict[str, Any],
    sekarang: datetime | None = None,
) -> str:
    """Simpan hasil bersama dan kembalikan token mentah (hanya hash-nya yang disimpan)."""
    if set(ringkasan) != KUNCI_RINGKASAN:
        raise ValueError("Ringkasan harus berasal dari `susun_ringkasan`.")
    kini = _waktu(sekarang)
    for _ in range(PERCOBAAN_MAKS):
        token = buat_token()
        try:
            async with sesi.begin_nested():
                sesi.add(
                    HasilBersama(
                        token_hash=hash_token(token),
                        pemeriksaan_id=pemeriksaan_id,
                        ringkasan=ringkasan,
                        dibuat_pada=kini,
                        kedaluwarsa_pada=kini + MASA_BERLAKU,
                    )
                )
        except IntegrityError as galat:
            if not _tabrakan_token(galat):
                raise
            continue
        await sesi.commit()
        return token
    raise RuntimeError("Gagal membuat token unik setelah beberapa percobaan.")


async def buka_hasil_bersama(
    sesi: AsyncSession, token: str, sekarang: datetime | None = None
) -> HasilBuka:
    """Buka hasil bersama; `jumlah_dibuka` dinaikkan atomik di DB hanya jika masih berlaku."""
    if not _token_wajar(token):
        return HasilBuka("tidak_ada")
    kini = _waktu(sekarang)
    kunci = hash_token(token)
    naik = (
        update(HasilBersama)
        .where(HasilBersama.token_hash == kunci, HasilBersama.kedaluwarsa_pada >= kini)
        .values(jumlah_dibuka=HasilBersama.jumlah_dibuka + 1)
        .returning(HasilBersama.ringkasan)
        .execution_options(synchronize_session=False)
    )
    ringkasan = (await sesi.execute(naik)).scalar_one_or_none()
    if ringkasan is not None:
        await sesi.commit()
        return HasilBuka("ok", ringkasan)
    ada = await sesi.scalar(select(HasilBersama.id).where(HasilBersama.token_hash == kunci))
    return HasilBuka("kedaluwarsa" if ada is not None else "tidak_ada")


async def bersihkan_kedaluwarsa(sesi: AsyncSession, sekarang: datetime | None = None) -> int:
    """Hapus hasil bersama yang lewat masa berlaku; idempoten. Mengembalikan jumlah baris."""
    kini = _waktu(sekarang)
    hasil = await sesi.execute(delete(HasilBersama).where(HasilBersama.kedaluwarsa_pada < kini))
    await sesi.commit()
    return hasil.rowcount or 0
