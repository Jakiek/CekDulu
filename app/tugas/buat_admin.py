"""Buat admin atau ganti password-nya: ``python -m app.tugas.buat_admin --username <u>``.

Password tidak pernah lewat argumen baris perintah (terlihat di ``ps`` dan riwayat shell).
Sumbernya: ``getpass`` interaktif dengan konfirmasi (dianjurkan), atau variabel lingkungan
``ADMIN_PASSWORD_BARU`` untuk otomatisasi. Jangan mengetik variabel itu inline
(``ADMIN_PASSWORD_BARU=... python -m ...``): nilainya masuk riwayat shell, dan bila dipasang
lewat ``docker run -e`` atau compose, terlihat di ``docker inspect``. Ambil dari secret store
atau berkas sementara yang segera dihapus. Argumen yang tidak dikenal (termasuk ``--password``)
ditolak dengan pesan tetap yang tidak mengulang isi argumen.

Minimal 12 karakter. Jika username sudah ada, password diganti, dan semua sesi lama admin
itu gugur (sidik password di cookie tak lagi cocok). Output hanya memuat username, tidak
pernah password atau hash.
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import sys

from app.db import ambil_engine, pabrik_sesi
from app.services.admin import DataAdminTidakValid, periksa_syarat, simpan_admin

NAMA_ENV_PASSWORD = "ADMIN_PASSWORD_BARU"  # noqa: S105 (nama variabel, bukan rahasia)


def baca_password() -> str:
    """Dari env jika ada (lalu dihapus dari lingkungan proses), selain itu tanya dua kali."""
    dari_env = os.environ.pop(NAMA_ENV_PASSWORD, None)
    if dari_env:
        return dari_env
    pertama = getpass.getpass("Password baru: ")
    kedua = getpass.getpass("Ulangi password: ")
    if pertama != kedua:
        raise DataAdminTidakValid("Kedua password tidak sama.")
    return pertama


async def jalankan(username: str, password: str) -> bool:
    """True jika admin baru dibuat, False jika password admin lama diganti."""
    try:
        async with pabrik_sesi()() as sesi:
            return await simpan_admin(sesi, username, password)
    finally:
        await ambil_engine().dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Buat admin CekDulu atau ganti password-nya.", allow_abbrev=False
    )
    parser.add_argument("--username", required=True)
    # parse_known_args: pesan galat bawaan argparse mengulang argumen tak dikenal, dan itu bisa
    # berupa password yang salah diketik sebagai `--password ...`.
    args, sisa = parser.parse_known_args(argv)
    if sisa:
        print(
            f"Gagal: ada {len(sisa)} argumen yang tidak dikenal. Hanya --username yang diterima; "
            f"password dibaca lewat getpass atau {NAMA_ENV_PASSWORD}, bukan argumen.",
            file=sys.stderr,
        )
        return 2
    try:
        password = baca_password()
        nama = periksa_syarat(args.username, password)  # gagal cepat, sebelum menyentuh DB
        baru = asyncio.run(jalankan(nama, password))
    except DataAdminTidakValid as galat:
        print(f"Gagal: {galat}", file=sys.stderr)
        return 2
    print(f"Admin '{nama}' {'dibuat' if baru else 'diperbarui (sesi lama tidak berlaku lagi)'}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
