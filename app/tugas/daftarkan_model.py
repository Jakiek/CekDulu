"""Daftarkan versi model ke DB: `python -m app.tugas.daftarkan_model`.

Tanpa argumen (dipanggil `docker/entrypoint.sh` setelah migrasi): memindai
`ml/model/versi/*/metrics.json` dan meng-upsert tiap versi ke `versi_model` berdasarkan `nama`
(`INSERT ... ON CONFLICT`). Idempoten dan aman dijalankan bersamaan dari dua VM. Jika belum ada
versi aktif, versi dengan `dilatih_pada` terbaru diaktifkan (sekali; sesudahnya hanya Admin
yang mengganti lewat halaman Admin Model).

Siklus umpan balik P3 (rancangan §4), sesudah `ml.train` menghasilkan versi baru:
    python -m app.tugas.daftarkan_model --tandai-laporan ml/data/laporan_disetujui.csv --versi <v>
mendaftarkan versi itu **tanpa mengaktifkannya**, lalu mengisi `dipakai_di_versi` hanya untuk
laporan di CSV yang teksnya benar-benar dilatihkan versi itu. Tiap teks CSV (kolom `teks`)
di-hash dengan fungsi yang sama dengan `hash_latih` di `ml.train`, lalu dicocokkan dengan
`hash_latih` di bundle `model.joblib` versi itu; kolom hash di CSV tidak dipercaya. Id yang tidak
cocok (dibuang karena konflik label atau karena teksnya sudah di test set, atau versi itu dilatih
sebelum laporan diekspor) dilaporkan sebagai "tidak dipakai" dan tidak ditandai. Untuk versi
yang tidak pernah melihat laporan, hasilnya 0 baris.

`DIR_VERSI_MODEL` (env) atau `--dir` mengganti folder yang dipindai.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import sys
from pathlib import Path

from app.db import ambil_engine, pabrik_sesi
from app.ml.model import ModelTidakDitemukan, ModelTidakValid
from app.services.versi_model import (
    BarisLaporan,
    VersiTidakDitemukan,
    daftarkan_dari_disk,
    dir_versi_bawaan,
    tandai_laporan,
)

BATAS_UKURAN_CSV_BYTE = 32 * 1024 * 1024  # [placeholder: 32 MiB; pagar waras, ditetapkan eksekutor]


class CsvTidakValid(ValueError):  # noqa: N818
    """CSV laporan tidak punya kolom `id` (bilangan bulat positif) dan `teks`."""


def baca_laporan_csv(path: Path) -> list[BarisLaporan]:
    """Kolom `id` dan `teks` dari CSV hasil `ml.ekspor_laporan`; baris tanpa `id` sah menggagalkan.

    Id yang berulang dengan teks sama digabung; dengan teks berbeda: `CsvTidakValid`.
    """
    if not path.is_file():
        raise CsvTidakValid(f"berkas tidak ditemukan: {path}")
    if path.stat().st_size > BATAS_UKURAN_CSV_BYTE:
        raise CsvTidakValid(f"berkas terlalu besar: {path}")
    with open(path, newline="", encoding="utf-8-sig") as berkas:
        pembaca = csv.DictReader(berkas)
        for kolom in ("id", "teks"):
            if pembaca.fieldnames is None or kolom not in pembaca.fieldnames:
                raise CsvTidakValid(f"{path} tidak punya kolom {kolom!r}")
        hasil: dict[int, BarisLaporan] = {}
        for baris in pembaca:
            try:
                nilai = int(baris["id"])
            except (TypeError, ValueError) as galat:
                raise CsvTidakValid(f"id bukan bilangan bulat: {baris['id']!r}") from galat
            if nilai < 1:
                raise CsvTidakValid(f"id harus positif: {nilai}")
            teks = baris["teks"] or ""
            if hasil.setdefault(nilai, BarisLaporan(nilai, teks)).teks != teks:
                raise CsvTidakValid(f"id {nilai} muncul dengan teks berbeda")
    return list(hasil.values())


async def jalankan(
    dasar: Path, *, tandai_csv: Path | None = None, versi: str | None = None
) -> list[str]:
    """Daftarkan, lalu (jika diminta) tandai laporan. Mengembalikan baris laporan untuk dicetak."""
    keluaran: list[str] = []
    laporan = baca_laporan_csv(tandai_csv) if tandai_csv is not None else None  # gagal cepat
    try:
        async with pabrik_sesi()() as sesi:
            if laporan is None:
                hasil = await daftarkan_dari_disk(sesi, dasar)
                keluaran.append(f"Versi model terdaftar: {len(hasil.terdaftar)}")
                keluaran += [f"  dilewati {n}: {a}" for n, a in hasil.dilewati]
                if hasil.diaktifkan:
                    keluaran.append(f"Belum ada versi aktif; diaktifkan: {hasil.diaktifkan}")
            else:
                hasil = await daftarkan_dari_disk(
                    sesi, dasar, hanya=versi, aktifkan_jika_kosong=False
                )
                assert versi is not None  # noqa: S101  (dijamin parser argumen)
                hasil_tandai = await tandai_laporan(sesi, laporan, versi, dasar=dasar)
                keluaran.append(f"Versi {versi} terdaftar (tidak diaktifkan).")
                keluaran.append(
                    f"Laporan ditandai dipakai di {versi}: {hasil_tandai.ditandai} dari "
                    f"{hasil_tandai.unik} id di CSV"
                )
                keluaran.append(
                    f"  tidak dipakai versi ini (konflik label, di test set, atau belum ada): "
                    f"{hasil_tandai.tidak_dipakai}"
                )
                if hasil_tandai.sudah_ditandai:
                    keluaran.append(f"  sudah ditandai sebelumnya: {hasil_tandai.sudah_ditandai}")
                if hasil_tandai.tidak_ada_di_db:
                    keluaran.append(f"  tidak ada di database: {hasil_tandai.tidak_ada_di_db}")
    finally:
        await ambil_engine().dispose()
    return keluaran


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Daftarkan versi model CekDulu ke DB.")
    parser.add_argument(
        "--dir", type=Path, default=None, help="folder versi (bawaan: ml/model/versi)"
    )
    parser.add_argument("--tandai-laporan", type=Path, default=None, metavar="CSV")
    parser.add_argument("--versi", default=None, help="dengan --tandai-laporan: versi yang melatih")
    args = parser.parse_args(argv)
    if (args.tandai_laporan is None) != (args.versi is None):
        parser.error("--tandai-laporan dan --versi harus dipakai bersama")
    try:
        baris = asyncio.run(
            jalankan(
                args.dir or dir_versi_bawaan(), tandai_csv=args.tandai_laporan, versi=args.versi
            )
        )
    except (
        VersiTidakDitemukan,
        CsvTidakValid,
        ModelTidakDitemukan,
        ModelTidakValid,
    ) as galat:
        print(f"Gagal: {galat}", file=sys.stderr)
        return 2
    print("\n".join(baris))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
