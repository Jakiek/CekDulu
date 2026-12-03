"""Registri versi model, aktivasi, dan pemuat model aktif (rancangan §4 P3, §8, §9; Fase 6).

Artefak tiap versi ada di `ml/model/versi/<nama>/{model.joblib,metrics.json}` (di dalam image).
Tabel `versi_model` adalah daftar versi dan penanda **satu** versi aktif (indeks unik parsial
`uq_versi_model_aktif`); artefaknya tetap dibaca dari berkas. Tiga bagian:

1. Registri (`daftarkan_dari_disk`, `tandai_laporan`): upsert idempoten berdasarkan `nama`
   (`ON CONFLICT`), aman dijalankan bersamaan dari dua VM. Seluruh operasi tulis registri
   memegang kunci advisory transaksi yang sama, sehingga pemilihan versi aktif pertama tidak
   berebut; indeks unik parsial tetap menjadi jaring terakhir.
2. Aktivasi (`aktifkan_versi`): satu transaksi. Versi yang lebih buruk di test set (F1 macro
   atau recall penipuan) atau yang tidak sebanding dengan versi aktif hanya boleh diaktifkan
   dengan konfirmasi sadar; aturan ini diperiksa di sini (server), bukan hanya di tampilan.
3. `PenyediaModel`: model yang dipakai aplikasi mengikuti baris aktif di DB, dengan cache per
   proses (`{nama: ModelKlasifikasi}`, dimuat malas) dan pengecekan baris aktif paling sering
   sekali per `TTL_CEK_AKTIF_DETIK`, tanpa query di setiap request. DB tidak terbaca, belum ada
   versi aktif, atau berkasnya rusak: aplikasi tidak jatuh; ia memakai model terakhir yang
   baik, atau cadangan (`MODEL_PATH`, lalu versi terbaru di folder), dengan peringatan di log.

Keamanan: `model.joblib` adalah pickle. Nama versi selalu lewat `dir_versi` (pola ketat dan
path dipastikan tetap di dalam folder versi) dan berkasnya lewat `path_berkas_versi` (symlink
`model.joblib` yang menunjuk keluar folder ditolak) sebelum dipakai membentuk path.
"""

from __future__ import annotations

import asyncio
import logging
import math
import os
import time
from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import Request
from sqlalchemy import exists, func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ml.model import (
    NAMA_BERKAS_METRICS,
    NAMA_BERKAS_MODEL,
    ModelKlasifikasi,
    ModelTidakValid,
    NamaVersiTidakValid,
    daftar_versi_disk,
    hash_teks_model,
    muat_bundle,
    muat_metrics_versi,
    muat_model,
    nama_versi_valid,
    path_berkas_versi,
)
from app.models import DataLatihTambahan, Pemeriksaan, VersiModel

logger = logging.getLogger(__name__)

# Sumber: brief Fase 6 butir 3 ("periksa versi aktif paling lama setiap ~15 detik").
TTL_CEK_AKTIF_DETIK = 15.0
# [placeholder: 3 detik; batas satu pembacaan baris aktif ke DB agar DB yang macet tidak menahan
# request pengguna. Ditetapkan eksekutor, belum diukur di Azure.]
BATAS_WAKTU_DB_DETIK = 3.0
# [placeholder: 10 detik; batas pemuatan model saat aplikasi mulai. Ditetapkan eksekutor.]
BATAS_MUAT_AWAL_DETIK = 10.0
# Kunci advisory untuk semua operasi tulis registri. Nilai sembarang yang konstan; tidak ada
# sumber lain di proyek yang memakai kunci advisory.
KUNCI_ADVISORY_REGISTRI = 7_203_061
# Sumber: sama dengan `TOLERANSI_MUTLAK` di `ml/evaluate.py` (perbandingan metrik float).
TOLERANSI_METRIK = 1e-9
# Batas jumlah id per pernyataan UPDATE saat menandai laporan (bind parameter psycopg <= 65535).
UKURAN_BATCH_ID = 5000

NAMA_ENV_DIR_VERSI = "DIR_VERSI_MODEL"
NAMA_ENV_MODEL_PATH = "MODEL_PATH"
KUNCI_CADANGAN = "@cadangan"

_DASAR_BAWAAN = Path(__file__).resolve().parents[2] / "ml" / "model" / "versi"


def dir_versi_bawaan() -> Path:
    """Folder versi model: `DIR_VERSI_MODEL` jika diatur, selain itu `ml/model/versi` di repo."""
    return Path(os.environ.get(NAMA_ENV_DIR_VERSI) or _DASAR_BAWAAN)


# ------------------------------------------------------------------ metrik dari metrics.json


def _angka(nilai: object) -> float | None:
    """Float terhingga, atau None (bool, teks, NaN, dan tak hingga ditolak)."""
    if isinstance(nilai, bool) or not isinstance(nilai, int | float):
        return None
    return float(nilai) if math.isfinite(nilai) else None


def _dict(nilai: object) -> dict[str, Any]:
    return nilai if isinstance(nilai, dict) else {}


def _waktu(nilai: object) -> datetime | None:
    if not isinstance(nilai, str):
        return None
    try:
        w = datetime.fromisoformat(nilai)
    except ValueError:
        return None
    return w if w.tzinfo else w.replace(tzinfo=UTC)


@dataclass(frozen=True)
class RingkasanMetrics:
    """Bagian `metrics.json` yang dipakai registri dan halaman Admin."""

    versi: str | None
    algoritma: str | None
    dilatih_pada: datetime | None
    f1_macro: float | None
    recall_penipuan: float | None
    jumlah_data: int | None
    hash_test_set: str | None
    # Berapa kali test set terkunci sudah dievaluasi saat versi ini dilatih (`metrics.json`).
    jumlah_evaluasi_test: int | None
    # nama set uji terpisah -> (recall penipuan, sha256 berkas set)
    uji_terpisah: dict[str, tuple[float | None, str | None]] = field(default_factory=dict)


def ringkas_metrics(m: dict[str, Any]) -> RingkasanMetrics:
    test = _dict(m.get("test"))
    penipuan = _dict(_dict(test.get("per_kelas")).get("penipuan"))
    total = _dict(_dict(m.get("jumlah_data")).get("latih")).get("total")
    terpisah: dict[str, tuple[float | None, str | None]] = {}
    for nama, isi in _dict(m.get("uji_terpisah")).items():
        sha = _dict(isi).get("sha256_berkas")
        terpisah[str(nama)] = (
            _angka(_dict(isi).get("recall_penipuan")),
            sha if isinstance(sha, str) else None,
        )
    hash_uji = m.get("hash_test_set")
    evaluasi = m.get("jumlah_evaluasi_test")
    versi, algoritma = m.get("versi"), m.get("algoritma")
    return RingkasanMetrics(
        versi=versi if isinstance(versi, str) else None,
        algoritma=algoritma if isinstance(algoritma, str) and algoritma else None,
        dilatih_pada=_waktu(m.get("tanggal")),
        f1_macro=_angka(test.get("f1_macro")),
        recall_penipuan=_angka(penipuan.get("recall")),
        jumlah_data=total if isinstance(total, int) and not isinstance(total, bool) else None,
        hash_test_set=hash_uji if isinstance(hash_uji, str) and hash_uji else None,
        jumlah_evaluasi_test=(
            evaluasi if isinstance(evaluasi, int) and not isinstance(evaluasi, bool) else None
        ),
        uji_terpisah=terpisah,
    )


# ------------------------------------------------------------------ perbandingan antarversi

ARAH_LEBIH_BAIK = "lebih baik"
ARAH_LEBIH_BURUK = "lebih buruk"
ARAH_SAMA = "sama"


@dataclass(frozen=True)
class SelisihMetrik:
    """Selisih satu metrik (kandidat dikurangi versi aktif). `arah` None jika tak bisa dihitung."""

    kandidat: float | None
    aktif: float | None
    selisih: float | None
    arah: str | None


@dataclass(frozen=True)
class Perbandingan:
    """Kandidat dibandingkan dengan versi aktif pada test set utama.

    Hanya sebanding jika `hash_test_set` keduanya ada dan sama (test set terkunci yang sama).
    Tidak sebanding: selisih tidak dihitung dan `lebih_buruk` False, tetapi `perlu_konfirmasi`
    tetap True karena tidak ada bukti bahwa versi itu tidak lebih buruk.
    """

    sebanding: bool
    alasan_tidak_sebanding: str | None
    f1_macro: SelisihMetrik
    recall_penipuan: SelisihMetrik
    recall_modus_baru: SelisihMetrik  # sebanding hanya jika berkas set ujinya sama (SHA-256)
    lebih_buruk: bool  # F1 macro ATAU recall penipuan lebih rendah dari versi aktif

    @property
    def perlu_konfirmasi(self) -> bool:
        return self.lebih_buruk or not self.sebanding


def _selisih(kandidat: float | None, aktif: float | None) -> SelisihMetrik:
    if kandidat is None or aktif is None:
        return SelisihMetrik(kandidat, aktif, None, None)
    beda = kandidat - aktif
    if abs(beda) <= TOLERANSI_METRIK:
        arah = ARAH_SAMA
    else:
        arah = ARAH_LEBIH_BAIK if beda > 0 else ARAH_LEBIH_BURUK
    return SelisihMetrik(kandidat, aktif, beda, arah)


def _tanpa_selisih(kandidat: float | None, aktif: float | None) -> SelisihMetrik:
    return SelisihMetrik(kandidat, aktif, None, None)


def bandingkan(kandidat: RingkasanMetrics | None, aktif: RingkasanMetrics | None) -> Perbandingan:
    """Bandingkan `kandidat` dengan versi `aktif`. Argumen None: metrics.json tidak terbaca."""
    k_f1 = kandidat.f1_macro if kandidat else None
    a_f1 = aktif.f1_macro if aktif else None
    k_rc = kandidat.recall_penipuan if kandidat else None
    a_rc = aktif.recall_penipuan if aktif else None
    k_mb = kandidat.uji_terpisah.get("modus_baru", (None, None)) if kandidat else (None, None)
    a_mb = aktif.uji_terpisah.get("modus_baru", (None, None)) if aktif else (None, None)

    alasan: str | None = None
    if kandidat is None or aktif is None:
        alasan = "metrics.json salah satu versi tidak terbaca"
    elif not kandidat.hash_test_set or not aktif.hash_test_set:
        alasan = "metrics.json tidak mencatat hash test set"
    elif kandidat.hash_test_set != aktif.hash_test_set:
        alasan = "test set kedua versi berbeda"
    elif k_f1 is None or a_f1 is None or k_rc is None or a_rc is None:
        alasan = "metrik test set tidak lengkap"
    if alasan is not None:
        return Perbandingan(
            sebanding=False,
            alasan_tidak_sebanding=alasan,
            f1_macro=_tanpa_selisih(k_f1, a_f1),
            recall_penipuan=_tanpa_selisih(k_rc, a_rc),
            recall_modus_baru=_tanpa_selisih(k_mb[0], a_mb[0]),
            lebih_buruk=False,
        )
    f1, rc = _selisih(k_f1, a_f1), _selisih(k_rc, a_rc)
    mb_sama_set = k_mb[1] is not None and k_mb[1] == a_mb[1]
    mb = _selisih(k_mb[0], a_mb[0]) if mb_sama_set else _tanpa_selisih(k_mb[0], a_mb[0])
    return Perbandingan(
        sebanding=True,
        alasan_tidak_sebanding=None,
        f1_macro=f1,
        recall_penipuan=rc,
        recall_modus_baru=mb,
        lebih_buruk=ARAH_LEBIH_BURUK in (f1.arah, rc.arah),
    )


# ------------------------------------------------------------------ registri


class VersiTidakDitemukan(LookupError):  # noqa: N818
    """Nama versi tidak valid atau tidak ada di tabel `versi_model`."""


class BerkasModelHilang(FileNotFoundError):  # noqa: N818
    """Versi terdaftar tetapi `model.joblib`-nya tidak ada di server ini."""


class PerluKonfirmasi(Exception):  # noqa: N818
    """Aktivasi ditolak: versi lebih buruk atau tidak sebanding dan konfirmasi tidak diberikan."""

    def __init__(self, perbandingan: Perbandingan) -> None:
        super().__init__("aktivasi butuh konfirmasi")
        self.perbandingan = perbandingan


@dataclass(frozen=True)
class HasilRegistri:
    terdaftar: list[str]
    dilewati: list[tuple[str, str]]  # (nama, alasan)
    diaktifkan: str | None  # nama versi yang diaktifkan otomatis karena belum ada yang aktif


async def _kunci_registri(sesi: AsyncSession) -> None:
    """Kunci advisory tingkat transaksi; dilepas saat commit atau rollback."""
    await sesi.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": KUNCI_ADVISORY_REGISTRI})


def _baris_dari_disk(dasar: Path, nama: str) -> tuple[dict[str, Any] | None, str | None]:
    """(nilai kolom `versi_model`, alasan dilewati) dari folder versi `nama`."""
    m = muat_metrics_versi(dasar, nama)
    if m is None:
        return None, "metrics.json tidak ada atau tidak terbaca"
    r = ringkas_metrics(m)
    if r.versi != nama:
        return None, "kolom `versi` di metrics.json tidak sama dengan nama folder"
    if r.algoritma is None:
        return None, "metrics.json tidak memuat algoritma"
    return {
        "nama": nama,
        "algoritma": r.algoritma,
        "f1_macro": r.f1_macro,
        "recall_penipuan": r.recall_penipuan,
        "jumlah_data": r.jumlah_data,
        "dilatih_pada": r.dilatih_pada,
    }, None


async def daftarkan_dari_disk(
    sesi: AsyncSession,
    dasar: Path,
    *,
    hanya: str | None = None,
    aktifkan_jika_kosong: bool = True,
) -> HasilRegistri:
    """Upsert versi di folder `dasar` ke `versi_model`, lalu (opsional) aktifkan yang terbaru.

    Idempoten. `aktif` tidak pernah diubah oleh upsert. Jika tidak ada versi aktif dan
    `aktifkan_jika_kosong`, versi dengan `dilatih_pada` terbaru di antara yang ada di disk ini
    diaktifkan. `hanya` membatasi ke satu nama (nama tak valid: `VersiTidakDitemukan`).
    Meng-`commit` sesi.
    """
    if hanya is not None:
        if not nama_versi_valid(hanya) or hanya not in daftar_versi_disk(dasar):
            raise VersiTidakDitemukan(f"versi {hanya!r} tidak ada di {dasar}")
        nama_diproses = [hanya]
    else:
        nama_diproses = sorted(daftar_versi_disk(dasar))

    terdaftar: list[str] = []
    dilewati: list[tuple[str, str]] = []
    try:
        await _kunci_registri(sesi)
        for nama in nama_diproses:
            nilai, alasan = _baris_dari_disk(dasar, nama)
            if nilai is None:
                dilewati.append((nama, alasan or "tidak valid"))
                continue
            stmt = insert(VersiModel).values(**nilai)
            stmt = stmt.on_conflict_do_update(
                index_elements=[VersiModel.nama],
                set_={k: getattr(stmt.excluded, k) for k in nilai if k != "nama"},
            )
            await sesi.execute(stmt)
            terdaftar.append(nama)

        diaktifkan: str | None = None
        if aktifkan_jika_kosong and terdaftar:
            ada_aktif = await sesi.scalar(select(exists().where(VersiModel.aktif)))
            if not ada_aktif:
                baris = (
                    await sesi.execute(
                        select(VersiModel.id, VersiModel.nama)
                        .where(VersiModel.nama.in_(terdaftar))
                        .order_by(
                            VersiModel.dilatih_pada.desc().nulls_last(),
                            VersiModel.id.desc(),
                        )
                        .limit(1)
                    )
                ).first()
                if baris is not None:
                    await sesi.execute(
                        update(VersiModel).where(VersiModel.id == baris.id).values(aktif=True)
                    )
                    diaktifkan = baris.nama
        await sesi.commit()
    except BaseException:
        await sesi.rollback()
        raise
    if diaktifkan:
        logger.info("Versi model aktif pertama: %s", diaktifkan)
    return HasilRegistri(terdaftar=terdaftar, dilewati=dilewati, diaktifkan=diaktifkan)


@dataclass(frozen=True)
class BarisLaporan:
    """Satu baris CSV hasil `ml.ekspor_laporan`: `id` di `data_latih_tambahan` dan teks latihnya."""

    id: int
    teks: str


@dataclass(frozen=True)
class HasilTandai:
    """Hasil `tandai_laporan`; semua angka menghitung id unik di CSV."""

    unik: int  # id unik di CSV
    dipakai: int  # teksnya (hash) ada di `hash_latih` versi itu
    tidak_dipakai: int  # teksnya tidak ada di `hash_latih`: konflik label, test set, atau belum ada
    ditandai: int  # baris yang diubah dari NULL menjadi versi ini pada pemanggilan ini
    sudah_ditandai: int  # dipakai, tetapi sudah ditandai (versi ini atau versi lebih dulu)
    tidak_ada_di_db: int  # dipakai, tetapi id-nya tidak ada di `data_latih_tambahan`


def muat_hash_latih(dasar: Path, nama_versi: str) -> frozenset[str]:
    """`hash_latih` dari bundle `model.joblib` versi itu: hash teks yang benar-benar dilatihkan.

    Membuka pickle, tetapi hanya lewat `path_berkas_versi` (path dipastikan di dalam folder
    versi). Bundle yang `versi`-nya tidak sama dengan nama folder atau yang tidak memuat
    `hash_latih` ditolak (`ModelTidakValid`): tanpa daftar itu pemakaian teks tidak bisa
    dibuktikan.

    Raises:
        NamaVersiTidakValid: nama tidak valid atau berkasnya keluar dari folder versi.
        ModelTidakDitemukan, ModelTidakValid: bundle hilang, rusak, atau tidak lengkap.
    """
    bundle = muat_bundle(path_berkas_versi(dasar, nama_versi, NAMA_BERKAS_MODEL))
    if bundle.get("versi") != nama_versi:
        raise ModelTidakValid(f"bundle {nama_versi!r} berisi versi {bundle.get('versi')!r}")
    daftar = bundle.get("hash_latih")
    if not isinstance(daftar, list | tuple | set | frozenset) or not all(
        isinstance(h, str) for h in daftar
    ):
        raise ModelTidakValid(
            f"bundle {nama_versi!r} tidak memuat hash_latih; pemakaian laporan tak bisa dibuktikan"
        )
    return frozenset(daftar)


async def tandai_laporan(
    sesi: AsyncSession,
    baris: Sequence[BarisLaporan],
    nama_versi: str,
    *,
    dasar: Path | None = None,
) -> HasilTandai:
    """Isi `dipakai_di_versi` hanya untuk laporan yang teksnya benar-benar dilatihkan versi itu.

    Teks tiap baris di-hash dengan `hash_teks_model` (fungsi yang sama dengan `hash_latih` di
    `ml.train`) lalu dicocokkan dengan `hash_latih` di bundle versi itu. Id yang hash-nya tidak
    ada di sana (dibuang karena konflik label atau karena teksnya sudah ada di test set, atau
    versi itu dilatih sebelum laporan diekspor) tidak ditandai dan dihitung di `tidak_dipakai`.
    Laporan yang teksnya sama dengan contoh lain tetap dihitung dipakai: salinan pertamanya
    memang dilatihkan, dan `hash_latih` tidak membedakan sumbernya. Baris yang sudah ditandai
    tidak ditimpa. Meng-`commit` sesi.

    Raises:
        VersiTidakDitemukan: nama tak valid, belum terdaftar, atau berkasnya tidak aman.
        ModelTidakDitemukan, ModelTidakValid: bundle versi itu tidak bisa dipakai membuktikan.
    """
    if not nama_versi_valid(nama_versi):
        raise VersiTidakDitemukan("nama versi tidak valid")
    teks_per_id: dict[int, str] = {}
    for b in baris:
        if teks_per_id.setdefault(b.id, b.teks) != b.teks:
            raise ValueError(f"id {b.id} muncul dengan teks berbeda")
    try:  # sebelum menyentuh DB, dan di luar kunci registri
        hash_latih = await asyncio.to_thread(
            muat_hash_latih, dasar or dir_versi_bawaan(), nama_versi
        )
    except NamaVersiTidakValid as galat:
        raise VersiTidakDitemukan(f"berkas versi {nama_versi!r} tidak aman dipakai") from galat
    dipakai = sorted(i for i, t in teks_per_id.items() if hash_teks_model(t) in hash_latih)
    try:
        await _kunci_registri(sesi)
        id_versi = await sesi.scalar(select(VersiModel.id).where(VersiModel.nama == nama_versi))
        if id_versi is None:
            raise VersiTidakDitemukan(f"versi {nama_versi!r} belum terdaftar")
        ada = ditandai = 0
        for awal in range(0, len(dipakai), UKURAN_BATCH_ID):
            batch = dipakai[awal : awal + UKURAN_BATCH_ID]
            ada += int(
                await sesi.scalar(
                    select(func.count())
                    .select_from(DataLatihTambahan)
                    .where(DataLatihTambahan.id.in_(batch))
                )
                or 0
            )
            hasil = await sesi.execute(
                update(DataLatihTambahan)
                .where(
                    DataLatihTambahan.id.in_(batch),
                    DataLatihTambahan.dipakai_di_versi.is_(None),
                )
                .values(dipakai_di_versi=id_versi)
            )
            ditandai += hasil.rowcount or 0
        await sesi.commit()
    except BaseException:
        await sesi.rollback()
        raise
    return HasilTandai(
        unik=len(teks_per_id),
        dipakai=len(dipakai),
        tidak_dipakai=len(teks_per_id) - len(dipakai),
        ditandai=ditandai,
        sudah_ditandai=ada - ditandai,
        tidak_ada_di_db=len(dipakai) - ada,
    )


# ------------------------------------------------------------------ aktivasi


@dataclass(frozen=True)
class HasilAktivasi:
    nama: str
    sebelumnya: str | None
    berubah: bool  # False jika versi itu sudah aktif


async def aktifkan_versi(
    sesi: AsyncSession,
    nama: str,
    *,
    konfirmasi: bool,
    oleh: int,
    dasar: Path | None = None,
) -> HasilAktivasi:
    """Aktifkan versi `nama` dalam satu transaksi (nonaktifkan yang lama, aktifkan yang baru).

    Aturan rancangan §4 ("aktifkan hanya jika tidak lebih buruk"), diperiksa di server dengan
    `metrics.json` dari disk: jika versi ini lebih buruk dari yang aktif pada F1 macro atau
    recall penipuan test set, atau tidak sebanding (test set berbeda atau metrik tak terbaca),
    `konfirmasi` harus True, jika tidak `PerluKonfirmasi`. Tanpa versi aktif, tidak ada
    pembanding dan aktivasi langsung berjalan. Dicatat di log: siapa (`oleh`, id Admin),
    dari versi apa ke versi apa. Meng-`commit` sesi.

    Raises:
        VersiTidakDitemukan: nama tak valid atau belum terdaftar.
        BerkasModelHilang: `model.joblib` tidak ada di server ini.
        PerluKonfirmasi: lihat di atas.
    """
    dasar = dasar or dir_versi_bawaan()
    if not nama_versi_valid(nama):
        raise VersiTidakDitemukan("nama versi tidak valid")
    try:
        await _kunci_registri(sesi)
        target = (
            await sesi.execute(select(VersiModel).where(VersiModel.nama == nama))
        ).scalar_one_or_none()
        if target is None:
            raise VersiTidakDitemukan(f"versi {nama!r} belum terdaftar")
        id_target = target.id
        aktif = (
            await sesi.execute(select(VersiModel).where(VersiModel.aktif))
        ).scalar_one_or_none()
        # Nilai biasa, bukan objek ORM: rollback mengedaluwarsakan objek, dan membacanya lagi di
        # sesi async melempar MissingGreenlet.
        nama_sebelumnya = aktif.nama if aktif is not None else None
        if aktif is not None and aktif.id == id_target:
            await sesi.rollback()
            return HasilAktivasi(nama=nama, sebelumnya=nama_sebelumnya, berubah=False)

        if not _berkas_model_ada(dasar, nama):
            raise BerkasModelHilang(f"model.joblib versi {nama} tidak ada di server ini")

        perbandingan: Perbandingan | None = None
        if nama_sebelumnya is not None:
            perbandingan = bandingkan(
                _ringkasan_disk(dasar, nama), _ringkasan_disk(dasar, nama_sebelumnya)
            )
            if perbandingan.perlu_konfirmasi and not konfirmasi:
                raise PerluKonfirmasi(perbandingan)

        await sesi.execute(update(VersiModel).where(VersiModel.aktif).values(aktif=False))
        await sesi.execute(update(VersiModel).where(VersiModel.id == id_target).values(aktif=True))
        await sesi.commit()
    except BaseException:
        await sesi.rollback()
        raise
    logger.warning(
        "Versi model diaktifkan oleh admin_id=%d: %s -> %s (konfirmasi_diperlukan=%s)",
        oleh,
        nama_sebelumnya or "(belum ada)",
        nama,
        bool(perbandingan and perbandingan.perlu_konfirmasi),
    )
    return HasilAktivasi(nama=nama, sebelumnya=nama_sebelumnya, berubah=True)


def _berkas_model_ada(dasar: Path, nama: str) -> bool:
    """True jika `model.joblib` versi `nama` ada dan path-nya aman (bukan symlink ke luar)."""
    try:
        return path_berkas_versi(dasar, nama, NAMA_BERKAS_MODEL).is_file()
    except NamaVersiTidakValid:
        return False


def _ringkasan_disk(dasar: Path, nama: str) -> RingkasanMetrics | None:
    m = muat_metrics_versi(dasar, nama)
    return ringkas_metrics(m) if m is not None else None


# ------------------------------------------------------------------ data halaman Admin


@dataclass(frozen=True)
class BarisVersi:
    id: int
    nama: str
    algoritma: str
    dilatih_pada: datetime | None
    f1_macro: float | None
    recall_penipuan: float | None
    recall_modus_baru: float | None
    jumlah_data: int | None
    jumlah_evaluasi_test: int | None  # evaluasi test set saat versi ini dilatih (metrics.json)
    aktif: bool
    berkas_ada: bool
    perbandingan: Perbandingan | None  # None untuk versi aktif atau jika belum ada yang aktif


@dataclass(frozen=True)
class DataHalamanModel:
    versi: list[BarisVersi]
    aktif: str | None
    belum_terdaftar: list[str]
    data_tambahan_belum_dipakai: int


async def data_halaman_model(sesi: AsyncSession, dasar: Path | None = None) -> DataHalamanModel:
    dasar = dasar or dir_versi_bawaan()
    baris = list(
        (
            await sesi.scalars(
                select(VersiModel).order_by(
                    VersiModel.dilatih_pada.desc().nulls_last(), VersiModel.id.desc()
                )
            )
        ).all()
    )
    aktif = next((b for b in baris if b.aktif), None)
    ringkasan_aktif = _ringkasan_disk(dasar, aktif.nama) if aktif else None
    hasil: list[BarisVersi] = []
    for b in baris:
        r = _ringkasan_disk(dasar, b.nama)
        ada = _berkas_model_ada(dasar, b.nama)
        banding = None
        if aktif is not None and b.id != aktif.id:
            banding = bandingkan(r, ringkasan_aktif)
        hasil.append(
            BarisVersi(
                id=b.id,
                nama=b.nama,
                algoritma=b.algoritma,
                dilatih_pada=b.dilatih_pada,
                f1_macro=r.f1_macro if r and r.f1_macro is not None else b.f1_macro,
                recall_penipuan=(
                    r.recall_penipuan if r and r.recall_penipuan is not None else b.recall_penipuan
                ),
                recall_modus_baru=r.uji_terpisah.get("modus_baru", (None, None))[0] if r else None,
                jumlah_data=b.jumlah_data,
                jumlah_evaluasi_test=r.jumlah_evaluasi_test if r else None,
                aktif=b.aktif,
                berkas_ada=ada,
                perbandingan=banding,
            )
        )
    terdaftar = {b.nama for b in baris}
    belum = [n for n in daftar_versi_disk(dasar) if n not in terdaftar]
    belum_dipakai = await sesi.scalar(
        select(func.count())
        .select_from(DataLatihTambahan)
        .where(DataLatihTambahan.dipakai_di_versi.is_(None))
    )
    return DataHalamanModel(
        versi=hasil,
        aktif=aktif.nama if aktif else None,
        belum_terdaftar=belum,
        data_tambahan_belum_dipakai=int(belum_dipakai or 0),
    )


# ------------------------------------------------------------------ model aktif untuk aplikasi


# Pabrik sesi: dipanggil tanpa argumen dan menghasilkan sesi yang bisa dipakai `async with`.
# `async_sessionmaker[AsyncSession]` memenuhi tipe ini; `app.db.pabrik_sesi` (fungsi yang
# MENGEMBALIKAN sessionmaker) tidak, sehingga salah oper tertangkap oleh pemeriksa tipe.
PabrikSesi = Callable[[], AbstractAsyncContextManager[AsyncSession]]


class PenyediaModel:
    """Model teks yang sedang dipakai: mengikuti versi aktif di DB dengan cache dan TTL.

    `ambil()` mengembalikan `ModelKlasifikasi` atau None (aplikasi tetap berjalan tanpa model
    teks; putusan datang dari analisis tautan). Cache per proses: `{nama: model}`, dimuat malas.
    Selama `ttl` setelah pengecekan terakhir, `ambil()` tidak menyentuh DB. Saat pengecekan
    sedang berjalan, request lain memakai model yang ada (tidak menunggu DB yang lambat).
    """

    def __init__(
        self,
        pabrik_sesi: PabrikSesi,
        dasar: Path | None = None,
        *,
        path_cadangan: Path | None = None,
        ttl: float = TTL_CEK_AKTIF_DETIK,
        batas_waktu_db: float = BATAS_WAKTU_DB_DETIK,
        jam: Callable[[], float] | None = None,
        setelah_ganti: Callable[[ModelKlasifikasi | None], None] | None = None,
    ) -> None:
        self._pabrik = pabrik_sesi
        self._dasar = dasar or dir_versi_bawaan()
        self._path_cadangan = path_cadangan
        self._ttl = ttl
        self._batas_db = batas_waktu_db
        self._jam = jam or (lambda: time.monotonic())
        self._setelah_ganti = setelah_ganti
        self._cache: dict[str, ModelKlasifikasi] = {}
        self._model: ModelKlasifikasi | None = None
        self._nama: str | None = None  # versi aktif dari DB; None bila model dari cadangan
        self._path_metrics: Path | None = None
        self._dicek_pada: float | None = None
        self._kunci = asyncio.Lock()
        self._pesan_terakhir: str | None = None

    # -- akses -----------------------------------------------------------------------------

    @property
    def nama_aktif(self) -> str | None:
        """Nama versi aktif dari DB; None jika model berasal dari cadangan atau belum ada."""
        return self._nama

    @property
    def path_metrics(self) -> Path | None:
        """Path `metrics.json` model yang sedang dipakai; None jika tidak ada model."""
        return self._path_metrics

    def _segar(self) -> bool:
        return self._dicek_pada is not None and self._jam() - self._dicek_pada < self._ttl

    async def ambil(self) -> ModelKlasifikasi | None:
        if self._segar():
            return self._model
        if self._kunci.locked() and self._model is not None:
            return self._model  # ada yang sedang menyegarkan: pakai model yang ada
        async with self._kunci:
            if not self._segar():
                await self._segarkan()
            return self._model

    # -- penyegaran ------------------------------------------------------------------------

    def _catat(self, pesan: str, *args: object) -> None:
        """Peringatan hanya saat pesannya berubah, supaya log tidak penuh tiap `ttl`."""
        if pesan != self._pesan_terakhir:
            logger.warning(pesan, *args)
            self._pesan_terakhir = pesan

    def _pasang(
        self, model: ModelKlasifikasi | None, nama: str | None, metrics: Path | None
    ) -> None:
        berubah = model is not self._model
        self._model, self._nama, self._path_metrics = model, nama, metrics
        if berubah and self._setelah_ganti is not None:
            try:
                self._setelah_ganti(model)
            except Exception as galat:  # noqa: BLE001  # kait kompatibilitas tidak boleh menggagalkan
                logger.warning("Kait pergantian model gagal (%s)", type(galat).__name__)

    async def _baca_aktif(self) -> tuple[int, str] | None:
        async def kueri() -> tuple[int, str] | None:
            async with self._pabrik() as sesi:
                baris = (
                    await sesi.execute(
                        select(VersiModel.id, VersiModel.nama).where(VersiModel.aktif)
                    )
                ).first()
            return (baris.id, baris.nama) if baris else None

        return await asyncio.wait_for(kueri(), timeout=self._batas_db)

    async def _muat_versi(self, nama: str, id_versi: int) -> tuple[ModelKlasifikasi, Path]:
        path_model = path_berkas_versi(self._dasar, nama, NAMA_BERKAS_MODEL)
        model = self._cache.get(nama)
        if model is None:
            model = await asyncio.to_thread(muat_model, path_model)
            self._cache[nama] = model
        model.versi_model_id = id_versi
        return model, path_model.parent / NAMA_BERKAS_METRICS

    async def _muat_cadangan(self) -> tuple[ModelKlasifikasi, Path] | None:
        if self._path_cadangan is not None:
            path = self._path_cadangan
        else:
            terbaru = daftar_versi_disk(self._dasar)
            if not terbaru:
                return None
            path = path_berkas_versi(self._dasar, terbaru[0], NAMA_BERKAS_MODEL)
        kunci = f"{KUNCI_CADANGAN}:{path}"
        model = self._cache.get(kunci)
        if model is None:
            model = await asyncio.to_thread(muat_model, path)
            self._cache[kunci] = model
        model.versi_model_id = None  # tidak terhubung ke baris `versi_model`
        return model, path.parent / NAMA_BERKAS_METRICS

    async def _pakai_cadangan(self, alasan: str) -> None:
        try:
            hasil = await self._muat_cadangan()
        except Exception as galat:  # noqa: BLE001  # model rusak tidak boleh menjatuhkan aplikasi
            self._catat("%s; model cadangan gagal dimuat (%s)", alasan, type(galat).__name__)
            self._pasang(None, None, None)
            return
        if hasil is None:
            self._catat("%s; tidak ada model cadangan, aplikasi berjalan tanpa model teks", alasan)
            self._pasang(None, None, None)
            return
        model, metrics = hasil
        self._catat("%s; memakai model cadangan %s", alasan, model.versi)
        self._pasang(model, None, metrics)

    async def _segarkan(self) -> None:
        await self._segarkan_dari_db()
        # Hanya setelah selesai: pemanasan yang dibatalkan (waktu habis) tidak boleh menandai
        # cache sebagai segar padahal belum ada model.
        self._dicek_pada = self._jam()

    async def _segarkan_dari_db(self) -> None:
        try:
            aktif = await self._baca_aktif()
        except Exception as galat:  # noqa: BLE001  # DB mati tidak boleh menjatuhkan aplikasi
            alasan = f"Versi model aktif tidak terbaca dari DB ({type(galat).__name__})"
            if self._model is not None:
                self._catat("%s; tetap memakai model yang sedang berjalan", alasan)
                return
            await self._pakai_cadangan(alasan)
            return
        if aktif is None:
            await self._pakai_cadangan("Belum ada versi model aktif di DB")
            return
        id_versi, nama = aktif
        try:
            model, metrics = await self._muat_versi(nama, id_versi)
        except Exception as galat:  # noqa: BLE001
            alasan = f"Model versi aktif {nama} gagal dimuat ({type(galat).__name__})"
            if self._model is not None:
                self._catat("%s; tetap memakai model yang sedang berjalan", alasan)
                return
            await self._pakai_cadangan(alasan)
            return
        if self._pesan_terakhir is not None or self._nama != nama:
            logger.info("Model teks %s (%s) aktif dari DB", model.versi, model.algoritma)
        self._pesan_terakhir = None
        self._pasang(model, nama, metrics)


# ------------------------------------------------------------------ penghubung ke aplikasi


async def model_aktif(request: Request) -> ModelKlasifikasi | None:
    """Model teks untuk request ini.

    Jika aplikasi punya `app.state.penyedia_model` (dipasang `lifespan`), model mengikuti versi
    aktif di DB. Tanpa penyedia (mis. aplikasi diuji tanpa lifespan), yang dipakai adalah
    `app.state.model`. Tidak pernah melempar: tanpa model hasilnya None.
    """
    penyedia: PenyediaModel | None = getattr(request.app.state, "penyedia_model", None)
    if penyedia is None:
        return getattr(request.app.state, "model", None)
    return await penyedia.ambil()


async def catat_versi_pemeriksaan(
    sesi: AsyncSession, pemeriksaan_id: Any, model: object | None
) -> None:
    """Isi `pemeriksaan.versi_model_id` dengan versi model yang menghasilkan label.

    Hanya jika model punya `versi_model_id` dan pemeriksaan itu berlabel (model benar-benar
    dipakai). Kegagalan DB dicatat di log dan tidak menggagalkan jawaban ke pengguna.
    """
    id_versi = getattr(model, "versi_model_id", None)
    if not isinstance(id_versi, int) or isinstance(id_versi, bool):
        return
    try:
        await sesi.execute(
            update(Pemeriksaan)
            .where(Pemeriksaan.id == pemeriksaan_id, Pemeriksaan.label.is_not(None))
            .values(versi_model_id=id_versi)
        )
        await sesi.commit()
    except SQLAlchemyError as galat:
        await sesi.rollback()
        logger.warning("Versi model pemeriksaan tidak tercatat (%s)", type(galat).__name__)


def buat_penyedia(
    app_state: Any,
    pabrik_sesi: PabrikSesi,
    dasar: Path | None = None,
    *,
    ttl: float = TTL_CEK_AKTIF_DETIK,
    jam: Callable[[], float] | None = None,
) -> PenyediaModel:
    """Penyedia untuk aplikasi: `app.state.model` ikut diperbarui setiap model berganti.

    `pabrik_sesi` harus menghasilkan SESI saat dipanggil (mis. `app.db.buka_sesi`), bukan
    sessionmaker. `ttl` dan `jam` hanya untuk test (jam palsu).
    """
    path_env = os.environ.get(NAMA_ENV_MODEL_PATH)
    return PenyediaModel(
        pabrik_sesi,
        dasar,
        path_cadangan=Path(path_env) if path_env else None,
        ttl=ttl,
        jam=jam,
        setelah_ganti=lambda model: setattr(app_state, "model", model),
    )


async def pemanasan(penyedia: PenyediaModel, batas: float = BATAS_MUAT_AWAL_DETIK) -> None:
    """Muat model saat aplikasi mulai; gagal atau lambat dicatat dan tidak menghalangi start."""
    try:
        await asyncio.wait_for(penyedia.ambil(), timeout=batas)
    except Exception as galat:  # noqa: BLE001
        logger.warning("Pemanasan model gagal (%s); dicoba lagi saat request", type(galat).__name__)
