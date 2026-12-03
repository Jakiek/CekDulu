"""Laporan pengguna (W4) dan moderasi Admin (rancangan §3, §4 "Siklus umpan balik", §8, §9).

Prinsip privasi:
- Teks pesan cek biasa tidak disimpan. Laporan hanya terjadi jika pengguna mengirim ulang teksnya
  dan mencentang persetujuan; yang tersimpan hanya hasil `saring_data_pribadi`, tidak pernah
  teks aslinya (teks asli tidak masuk DB, log, maupun pesan galat).
- Admin boleh menyunting teks sebelum menyetujui (mis. membuang nama orang). Teks hasil suntingan
  disaring ulang dan menggantikan `laporan.teks_tersamarkan`, supaya nama yang dibuang tidak
  tertinggal di salinan laporan.
- Laporan ditolak: `teks_tersamarkan` dikosongkan (teks yang ditolak tidak perlu disimpan).

Teks identik tidak masuk `data_latih_tambahan` dua kali: `setujui` mengunci per teks (kunci
advisory transaksi), lalu memeriksa baris yang sudah ada. Label sama: laporan tetap disetujui
tanpa baris baru. Label berbeda: persetujuan ditolak dan status laporan tidak berubah.

Modul ini murni logika dan SQL (tanpa FastAPI). Transaksi diselesaikan di sini (commit atau
rollback), jadi pemanggil tidak perlu memanggil `commit`.
"""

from __future__ import annotations

import enum
import re
from dataclasses import dataclass

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import DataLatihTambahan, Laporan
from app.services.pemeriksaan import PANJANG_TEKS_MAKS
from app.services.privasi import PENANDA, saring_data_pribadi

# Label sah = CHECK constraint `laporan.label_usulan` dan `data_latih_tambahan.label` (§8).
LABEL_SAH = ("penipuan", "promo", "normal")
LABEL_BAWAAN = "penipuan"
NAMA_LABEL_USULAN = {
    "penipuan": "Penipuan",
    "promo": "Promosi/iklan",
    "normal": "Bukan penipuan (hasil CekDulu keliru)",
}
NAMA_LABEL_AKHIR = {"penipuan": "Penipuan", "promo": "Promosi/iklan", "normal": "Normal"}
# Nilai kotak centang persetujuan; nilai lain (termasuk "on") dianggap tidak setuju.
NILAI_PERSETUJUAN = "ya"

# Sumber: brief (20 laporan per halaman antrean moderasi).
UKURAN_HALAMAN = 20
# Halaman diklem supaya OFFSET tidak melewati rentang bigint pada masukan ngawur.
HALAMAN_MAKS = 100_000

PESAN_TEKS_KOSONG = "Tempelkan isi pesan yang ingin kamu laporkan."
PESAN_TEKS_PANJANG = f"Teks terlalu panjang. Maksimal {PANJANG_TEKS_MAKS} karakter."
PESAN_LABEL = "Pilih salah satu jenis laporan."
PESAN_TANPA_ISI = (
    "Pesan ini hanya berisi tautan, angka, atau data pribadi yang kami samarkan, jadi tidak ada "
    "isi yang bisa dipelajari. Tempelkan pesan lengkapnya, bukan hanya tautan atau nomornya."
)
PESAN_BELUM_SETUJU = (
    "Centang persetujuan dulu supaya kami boleh menyimpan pesan ini. "
    "Tanpa persetujuan, pesanmu tidak kami simpan."
)


_POLA_PENANDA = re.compile("|".join(re.escape(p) for p in PENANDA))


class LaporanTidakValid(ValueError):
    """Masukan laporan salah. Pesannya aman ditampilkan ke pengguna (tanpa teks masukan)."""


class LabelBentrok(LaporanTidakValid):
    """Teks identik sudah ada di data latih dengan label lain; Admin harus memilih ulang."""


def periksa_label(label: str) -> str:
    if label not in LABEL_SAH:
        raise LaporanTidakValid(PESAN_LABEL)
    return label


def siapkan_teks(teks: str) -> str:
    """Validasi panjang lalu samarkan; hasilnya satu-satunya bentuk teks yang boleh disimpan.

    Panjang diperiksa dua kali: sebelum disaring (batas yang sama dengan cek) dan sesudahnya,
    karena normalisasi NFKC bisa memanjangkan teks (satu karakter ligatur menjadi belasan).
    """
    mentah = teks.replace("\x00", "").strip()
    if not mentah:
        raise LaporanTidakValid(PESAN_TEKS_KOSONG)
    if len(mentah) > PANJANG_TEKS_MAKS:
        raise LaporanTidakValid(PESAN_TEKS_PANJANG)
    rapi = saring_data_pribadi(mentah)
    if not rapi:
        raise LaporanTidakValid(PESAN_TEKS_KOSONG)
    # Setelah penanda dibuang, harus tersisa huruf atau angka; tanpa itu tidak ada yang dipelajari.
    if not any(c.isalnum() for c in _POLA_PENANDA.sub("", rapi)):
        raise LaporanTidakValid(PESAN_TANPA_ISI)
    if len(rapi) > PANJANG_TEKS_MAKS:
        raise LaporanTidakValid(PESAN_TEKS_PANJANG)
    return rapi


# ------------------------------------------------------------------ laporan publik


async def _kunci_teks(sesi: AsyncSession, teks: str) -> None:
    """Kunci advisory transaksi per teks; dilepas otomatis saat commit/rollback.

    Dipakai `simpan_laporan` dan `setujui` dengan kunci yang sama, jadi cek-lalu-sisip untuk
    teks yang sama berjalan bergantian meski datang dari dua request atau dua VM.
    """
    await sesi.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(teks, 0))))


@dataclass(frozen=True)
class HasilSimpan:
    teks_tersimpan: str  # teks tersamarkan yang benar-benar ada di DB
    baru: bool  # False: sudah ada laporan identik yang menunggu


async def simpan_laporan(sesi: AsyncSession, teks: str, label_usulan: str) -> HasilSimpan:
    """Simpan laporan (setelah persetujuan diperiksa pemanggil). Duplikat `menunggu` diabaikan.

    Kunci advisory per teks membuat cek-lalu-sisip aman terhadap dua request bersamaan tanpa
    mengubah skema; kunci dilepas otomatis saat transaksi selesai.
    """
    periksa_label(label_usulan)
    tersamar = siapkan_teks(teks)
    try:
        await _kunci_teks(sesi, tersamar)
        ada = await sesi.scalar(
            select(Laporan.id)
            .where(Laporan.status == "menunggu", Laporan.teks_tersamarkan == tersamar)
            .limit(1)
        )
        if ada is not None:
            await sesi.rollback()
            return HasilSimpan(tersamar, baru=False)
        sesi.add(Laporan(teks_tersamarkan=tersamar, label_usulan=label_usulan, persetujuan=True))
        await sesi.commit()
    except Exception:
        await sesi.rollback()
        raise
    return HasilSimpan(tersamar, baru=True)


# ------------------------------------------------------------------ moderasi


@dataclass(frozen=True)
class Jumlah:
    menunggu: int
    disetujui: int
    ditolak: int
    data_latih_belum_dipakai: int


def klem_halaman(nilai: str | None) -> int:
    try:
        n = int(nilai or "1")
    except ValueError:
        return 1
    return min(max(n, 1), HALAMAN_MAKS)


async def hitung(sesi: AsyncSession) -> Jumlah:
    per_status = dict(
        (await sesi.execute(select(Laporan.status, func.count()).group_by(Laporan.status))).all()
    )
    belum = await sesi.scalar(
        select(func.count())
        .select_from(DataLatihTambahan)
        .where(DataLatihTambahan.dipakai_di_versi.is_(None))
    )
    return Jumlah(
        menunggu=per_status.get("menunggu", 0),
        disetujui=per_status.get("disetujui", 0),
        ditolak=per_status.get("ditolak", 0),
        data_latih_belum_dipakai=belum or 0,
    )


async def ambil_antrean(sesi: AsyncSession, halaman: int) -> list[Laporan]:
    """Laporan `menunggu`, terlama di atas (id sebagai pemutus seri), satu halaman."""
    hasil = await sesi.scalars(
        select(Laporan)
        .where(Laporan.status == "menunggu")
        .order_by(Laporan.waktu, Laporan.id)
        .limit(UKURAN_HALAMAN)
        .offset((halaman - 1) * UKURAN_HALAMAN)
    )
    return list(hasil.all())


class HasilSetujui(enum.Enum):
    DISETUJUI = "disetujui"  # baris data latih baru dibuat
    SUDAH_ADA = "sudah_ada"  # disetujui, tetapi teks dan label identik sudah ada: tanpa baris baru
    SUDAH_DIPROSES = "sudah"  # laporan sudah diproses atau tidak ada: tidak ada yang berubah


async def setujui(
    sesi: AsyncSession, laporan_id: int, admin_id: int, label: str, teks: str
) -> HasilSetujui:
    """Setujui satu laporan dan catat hasilnya sebagai data latih (tanpa duplikat).

    - `SUDAH_DIPROSES`: laporan sudah disetujui/ditolak atau tidak ada; tidak ada yang berubah.
    - `LabelBentrok` (dilempar): teks identik sudah ada dengan label lain; transaksi dibatalkan
      sehingga status laporan tetap `menunggu`.
    - `SUDAH_ADA`: teks dan label identik sudah ada; laporan ditandai disetujui, baris tidak
      ditambah.
    - `DISETUJUI`: baris data latih baru.

    Dua pengaman: `UPDATE ... WHERE status='menunggu'` lalu cek rowcount (dua admin atau klik
    ganda pada laporan yang sama), dan kunci advisory per teks sebelum memeriksa duplikat (dua
    laporan berbeda yang menjadi teks sama setelah disunting). Semuanya satu transaksi.
    """
    periksa_label(label)
    akhir = siapkan_teks(teks)  # disaring ulang; galat sebelum menyentuh DB
    try:
        await _kunci_teks(sesi, akhir)
        hasil = await sesi.execute(
            update(Laporan)
            .where(Laporan.id == laporan_id, Laporan.status == "menunggu")
            .values(status="disetujui", dimoderasi_oleh=admin_id, teks_tersamarkan=akhir)
        )
        if hasil.rowcount == 0:  # type: ignore[attr-defined]
            await sesi.rollback()
            return HasilSetujui.SUDAH_DIPROSES
        sama = select(DataLatihTambahan.label).where(DataLatihTambahan.teks == akhir)
        label_ada = set(await sesi.scalars(sama))
        if label_ada and label not in label_ada:
            await sesi.rollback()  # status laporan kembali ke `menunggu`
            nama = ", ".join(NAMA_LABEL_AKHIR.get(x, x) for x in sorted(label_ada))
            raise LabelBentrok(
                f"Teks yang sama sudah ada di data latih dengan label: {nama}. "
                "Pilih label yang sama atau sunting teksnya. Laporan ini tetap menunggu."
            )
        if label in label_ada:
            hasil_akhir = HasilSetujui.SUDAH_ADA
        else:
            sesi.add(DataLatihTambahan(laporan_id=laporan_id, teks=akhir, label=label))
            hasil_akhir = HasilSetujui.DISETUJUI
        await sesi.commit()
    except Exception:
        await sesi.rollback()
        raise
    return hasil_akhir


async def tolak(sesi: AsyncSession, laporan_id: int, admin_id: int) -> bool:
    """Tolak satu laporan dan kosongkan teksnya. False jika sudah diproses (atau tidak ada)."""
    try:
        hasil = await sesi.execute(
            update(Laporan)
            .where(Laporan.id == laporan_id, Laporan.status == "menunggu")
            .values(status="ditolak", dimoderasi_oleh=admin_id, teks_tersamarkan="")
        )
        if hasil.rowcount == 0:  # type: ignore[attr-defined]
            await sesi.rollback()
            return False
        await sesi.commit()
    except Exception:
        await sesi.rollback()
        raise
    return True
