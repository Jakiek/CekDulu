"""Hapus hasil bersama yang kedaluwarsa (rancangan §8): `python -m app.tugas.bersihkan`.

Aman dijalankan dua kali atau dari dua VM sekaligus karena hanya DELETE berdasarkan tanggal.
Log hanya memuat jumlah baris, tanpa token atau hash.
"""

import asyncio

from app.db import ambil_engine, pabrik_sesi
from app.services.bersama import bersihkan_kedaluwarsa


async def jalankan() -> int:
    try:
        async with pabrik_sesi()() as sesi:
            return await bersihkan_kedaluwarsa(sesi)
    finally:
        await ambil_engine().dispose()


def main() -> None:
    jumlah = asyncio.run(jalankan())
    print(f"Hasil bersama kedaluwarsa dihapus: {jumlah}")


if __name__ == "__main__":
    main()
