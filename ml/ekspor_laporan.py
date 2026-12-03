"""Ekspor laporan yang disetujui ke CSV latih: `python -m ml.ekspor_laporan`.

Langkah pertama siklus umpan balik P3 (rancangan §4): baris `data_latih_tambahan` yang belum
dipakai (`dipakai_di_versi IS NULL`) ditulis ke `ml/data/laporan_disetujui.csv` dengan kolom
`teks,label,id`, lalu dilatihkan lewat `ml.train` (sumber opsional di `konfigurasi.json`).
Setelah model baru dilatih:
`python -m app.tugas.daftarkan_model --tandai-laporan <csv> --versi <v>`.

- Berkas itu berisi teks pengguna yang sudah disamarkan, tidak boleh di-commit (`.gitignore`),
  dan ditulis dengan izin 0600. Setiap teks disaring dengan `saring_data_pribadi` sebagai
  jaring pengaman kedua (rancangan §7 dan §8), lalu diubah dengan `ke_teks_model` supaya
  penanda tampilan ("[tautan]", "[nomor HP]", "[angka]", "[email]") menjadi bentuk yang dikenal
  model (`urltoken`, `phonetoken`, `numtoken`). Baris yang teksnya kosong setelah itu dilewati
  (pembaca CSV latih menolak teks kosong).
- Kumulatif: baris yang sudah ada di berkas (dari ekspor sebelumnya) dipertahankan dan baris
  baru ditambahkan, berdasarkan `id`. Tanpa ini, ekspor kedua hanya memuat laporan yang belum
  dipakai dan pelatihan berikutnya kehilangan data yang dipakai versi sebelumnya.
- Tetapi berkas lama tidak dipercaya apa adanya: setiap ekspor mencocokkan SEMUA baris dengan
  DB. Teks dan label diambil dari DB (sumber kebenaran), lalu disaring ulang dengan aturan
  penyamaran terbaru, jadi nomor yang lolos pada aturan lama ikut tersamarkan. Id yang sudah
  tidak ada di DB, atau yang teksnya kosong setelah disaring, dibuang dari berkas. Menyaring
  ulang aman karena `ke_teks_model(saring_data_pribadi(...))` idempoten.
  Hapus berkasnya secara sengaja untuk mulai dari nol.
- Koneksi lewat `DATABASE_URL`; yang dibaca hanya tabel `data_latih_tambahan`.
"""

from __future__ import annotations

import argparse
import csv
import io
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import create_engine, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import database_url
from app.ml.praproses import praproses
from app.models import DataLatihTambahan
from app.services.privasi import ke_teks_model, saring_data_pribadi
from ml.dataset import DIR_DATA, LABEL_VALID, ErrorData

PATH_KELUARAN_DEFAULT = DIR_DATA / "laporan_disetujui.csv"
KOLOM = ("teks", "label", "id")
IZIN_BERKAS = 0o600  # teks pengguna: hanya pemilik yang boleh membaca


@dataclass(frozen=True)
class HasilEkspor:
    baru: int  # baris yang ditambahkan pada pemanggilan ini
    dipertahankan: int  # baris dari ekspor sebelumnya yang masih sah (termasuk yang diperbarui)
    dilewati_kosong: int  # baris belum dipakai yang teksnya kosong setelah disaring
    dibuang: int = 0  # baris lama yang hilang dari DB atau kosong setelah disaring
    diperbarui: int = 0  # baris lama yang teks atau labelnya berubah mengikuti DB


def _baca_berkas_lama(path: Path) -> dict[int, tuple[str, str]]:
    """id -> (teks, label) dari ekspor sebelumnya; berkas tidak ada berarti kosong."""
    if not path.is_file():
        return {}
    hasil: dict[int, tuple[str, str]] = {}
    with open(path, newline="", encoding="utf-8") as berkas:
        pembaca = csv.DictReader(berkas)
        if pembaca.fieldnames is None or set(KOLOM) - set(pembaca.fieldnames):
            raise ErrorData(
                f"{path} tidak berkolom {','.join(KOLOM)}; periksa atau hapus berkasnya"
            )
        for baris in pembaca:
            try:
                id_ = int(baris["id"])
            except (TypeError, ValueError) as galat:
                raise ErrorData(f"{path} memuat id yang bukan angka: {baris['id']!r}") from galat
            if baris["label"] not in LABEL_VALID:
                raise ErrorData(f"{path} memuat label tidak dikenal: {baris['label']!r}")
            hasil[id_] = (baris["teks"], baris["label"])
    return hasil


def _tulis_atomik(path: Path, isi: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    sementara = path.with_name(path.name + ".tmp")
    fd = os.open(sementara, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, IZIN_BERKAS)
    with os.fdopen(fd, "w", encoding="utf-8", newline="") as berkas:
        berkas.write(isi)
    os.chmod(sementara, IZIN_BERKAS)
    os.replace(sementara, path)


def _bentuk_model(teks: str) -> str:
    return ke_teks_model(saring_data_pribadi(teks))


def ekspor(sesi: Session, keluaran: Path = PATH_KELUARAN_DEFAULT) -> HasilEkspor:
    """Sinkronkan `keluaran` dengan DB: baris lama dicocokkan ulang, baris baru ditambahkan."""
    ada = _baca_berkas_lama(keluaran)
    syarat = DataLatihTambahan.dipakai_di_versi.is_(None)
    if ada:
        syarat = or_(syarat, DataLatihTambahan.id.in_(list(ada)))
    baris_db = sesi.execute(
        select(DataLatihTambahan.id, DataLatihTambahan.teks, DataLatihTambahan.label)
        .where(syarat)
        .order_by(DataLatihTambahan.id)
    ).all()
    semua: dict[int, tuple[str, str]] = {}
    baru = dipertahankan = diperbarui = kosong = 0
    for id_, teks, label in baris_db:
        rapi = _bentuk_model(teks)
        if not praproses(rapi):
            if id_ not in ada:
                kosong += 1  # baris lama yang kosong dihitung sebagai dibuang
            continue
        semua[id_] = (rapi, label)
        if id_ in ada:
            dipertahankan += 1
            diperbarui += int(ada[id_] != (rapi, label))
        else:
            baru += 1
    dibuang = len(set(ada) - set(semua))

    keluar = io.StringIO()
    penulis = csv.writer(keluar, lineterminator="\n")
    penulis.writerow(KOLOM)
    for id_ in sorted(semua):
        teks, label = semua[id_]
        penulis.writerow((teks, label, id_))
    _tulis_atomik(keluaran, keluar.getvalue())
    return HasilEkspor(
        baru=baru,
        dipertahankan=dipertahankan,
        dilewati_kosong=kosong,
        dibuang=dibuang,
        diperbarui=diperbarui,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ekspor laporan yang disetujui ke CSV latih.")
    parser.add_argument("--keluaran", type=Path, default=PATH_KELUARAN_DEFAULT)
    args = parser.parse_args(argv)
    try:
        mesin = create_engine(database_url(), hide_parameters=True)
        try:
            with Session(mesin) as sesi:
                hasil = ekspor(sesi, args.keluaran)
        finally:
            mesin.dispose()
    except SQLAlchemyError as galat:
        # Hanya jenis galat: tanpa traceback panjang dan tanpa isi pesan DB.
        print(
            f"GAGAL: database tidak bisa dipakai ({type(galat).__name__}). "
            "Periksa DATABASE_URL dan pastikan database menyala.",
            file=sys.stderr,
        )
        return 2
    except (ErrorData, OSError, RuntimeError) as galat:
        print(f"GAGAL: {galat}", file=sys.stderr)
        return 2
    print(
        f"{args.keluaran}: {hasil.baru} baris baru, {hasil.dipertahankan} dipertahankan "
        f"({hasil.diperbarui} diperbarui dari DB), {hasil.dibuang} dibuang (hilang dari DB atau "
        f"kosong), {hasil.dilewati_kosong} dilewati (teks kosong setelah disaring)."
    )
    print("Berkas ini berisi teks pengguna dan tidak boleh di-commit.")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
