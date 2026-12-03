"""Isi artikel edukasi dari `app/data/edukasi.json`: `python -m app.tugas.isi_edukasi`.

Idempoten dan aman dijalankan bersamaan dari dua VM: satu pernyataan
`INSERT ... ON CONFLICT (modus) DO UPDATE`, dengan `modus` sebagai kunci unik. Yang diperbarui
hanya `judul` dan `isi`; `diterbitkan` hanya dipakai saat artikel pertama kali dibuat, supaya
artikel yang sengaja disembunyikan lewat DB tidak terbit lagi setiap aplikasi dimulai ulang.
`isi` disimpan sebagai JSON string berstruktur, bukan HTML.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import ambil_engine, pabrik_sesi
from app.models import ArtikelEdukasi

PATH_DATA = Path(__file__).resolve().parent.parent / "data" / "edukasi.json"
KUNCI_ISI = ("ringkasan", "ciri", "yang_harus_dilakukan", "sumber")


class DataEdukasiTidakValid(ValueError):  # noqa: N818
    """Isi `edukasi.json` tidak sesuai bentuk yang diharapkan."""


def _daftar_teks(nilai: object, nama: str) -> list[str]:
    if not isinstance(nilai, list) or not all(isinstance(x, str) and x.strip() for x in nilai):
        raise DataEdukasiTidakValid(f"`{nama}` harus berupa daftar teks")
    return list(nilai)


def validasi_artikel(a: object) -> dict[str, Any]:
    """Periksa satu artikel dan kembalikan dengan `isi` yang sudah dinormalkan."""
    if not isinstance(a, dict):
        raise DataEdukasiTidakValid("artikel harus berupa objek")
    for kunci in ("modus", "judul"):
        if not isinstance(a.get(kunci), str) or not a[kunci].strip():
            raise DataEdukasiTidakValid(f"`{kunci}` wajib berupa teks")
    isi = a.get("isi")
    if not isinstance(isi, dict) or set(isi) != set(KUNCI_ISI):
        raise DataEdukasiTidakValid(f"`isi` harus memuat tepat: {', '.join(KUNCI_ISI)}")
    if not isinstance(isi["ringkasan"], str) or not isi["ringkasan"].strip():
        raise DataEdukasiTidakValid("`ringkasan` wajib berupa teks")
    sumber = isi["sumber"]
    if not isinstance(sumber, list):
        raise DataEdukasiTidakValid("`sumber` harus berupa daftar")
    for s in sumber:
        if not (
            isinstance(s, dict)
            and set(s) == {"nama", "url"}
            and isinstance(s["nama"], str)
            and isinstance(s["url"], str)
            and s["url"].startswith("https://")
        ):
            raise DataEdukasiTidakValid("tiap sumber harus {nama, url} dengan url https")
    return {
        "modus": a["modus"].strip(),
        "judul": a["judul"].strip(),
        "diterbitkan": bool(a.get("diterbitkan", False)),
        "isi": {
            "ringkasan": isi["ringkasan"],
            "ciri": _daftar_teks(isi["ciri"], "ciri"),
            "yang_harus_dilakukan": _daftar_teks(
                isi["yang_harus_dilakukan"], "yang_harus_dilakukan"
            ),
            "sumber": sumber,
        },
    }


def muat_artikel(path: Path = PATH_DATA) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise DataEdukasiTidakValid("berkas harus berupa daftar artikel")
    artikel = [validasi_artikel(a) for a in data]
    modus = [a["modus"] for a in artikel]
    if len(set(modus)) != len(modus):
        raise DataEdukasiTidakValid("`modus` harus unik")
    return artikel


async def isi_artikel(sesi: AsyncSession, artikel: list[dict[str, Any]] | None = None) -> int:
    """Upsert semua artikel; kembalikan jumlah artikel yang diproses."""
    daftar = muat_artikel() if artikel is None else artikel
    for a in daftar:
        nilai = {
            "modus": a["modus"],
            "judul": a["judul"],
            "isi": json.dumps(a["isi"], ensure_ascii=False),
            "diterbitkan": a["diterbitkan"],
        }
        stmt = insert(ArtikelEdukasi).values(**nilai)
        stmt = stmt.on_conflict_do_update(
            index_elements=[ArtikelEdukasi.modus],
            set_={"judul": stmt.excluded.judul, "isi": stmt.excluded.isi},
        )
        await sesi.execute(stmt)
    await sesi.commit()
    return len(daftar)


async def jalankan() -> int:
    try:
        async with pabrik_sesi()() as sesi:
            return await isi_artikel(sesi)
    finally:
        await ambil_engine().dispose()


def main() -> None:
    jumlah = asyncio.run(jalankan())
    print(f"Artikel edukasi diproses: {jumlah}")


if __name__ == "__main__":
    main()
