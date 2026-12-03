"""Pemuatan, dedup, dan pembagian data latih/uji (rancangan §4 "Data").

Urutan yang wajib: muat -> `hapus_duplikat` -> bagi/kunci test set -> baru EDA, praproses
lanjutan, dan pemilihan model hanya pada data latih. Test set dikunci di
`ml/data/pembagian.json` (hanya hash SHA-256 dari teks-praproses dan label, tanpa teks), supaya
pembagian tidak berubah walau data bertambah dan tidak ada kebocoran latih -> uji.

Aturan penguncian:
- `pembagian.json` hanya dibuat dengan `buat=True` (`--buat-pembagian`), sekali, setelah data awal
  lengkap (termasuk `contoh_tambahan*.csv`), dan tidak pernah ditimpa.
- Contoh baru masuk latih. `perluas=True` (`--perluas-uji`) membagi contoh baru secara
  stratified dan menambahkan sebagian ke test set; test set hanya bertambah, `versi_kunci` naik.
- Sumber bertanda `"hanya_latih": true` di konfigurasi (laporan pengguna, contoh tulisan sendiri)
  tidak pernah menjadi kandidat uji, baik saat `--buat-pembagian` maupun `--perluas-uji`:
  contohnya selalu masuk latih dan hash-nya dicatat ke `hash_latih`. Tanda itu menempel pada
  `Contoh.hanya_latih` (bukan pada nama berkas) dan bertahan lewat dedup: jika teks yang sama ada
  di sumber bertanda dan tidak bertanda, hasilnya tetap hanya-latih.
- Contoh baru yang berkonflik label dengan contoh di test set dibuang (test set menang).
- `versi_praproses` di berkas harus sama dengan `VERSI_PRAPROSES` kode; jika tidak, error
  "versi praproses berubah", bukan "data berubah".
- `jumlah_evaluasi_test` mencatat berapa kali test set dievaluasi.

Set uji terpisah (kunci opsional `uji_terpisah` di konfigurasi) tidak menjadi bagian dari
pembagian ini: lihat `ml/uji_terpisah.py`. Di sini hanya pembacaan konfigurasi dan CSV-nya.

Peta label dataset (kode mentah -> `normal`/`penipuan`/`promo`) tidak ditulis di kode karena
kode label dataset asli belum terverifikasi (docs/riset/dataset.md). Peta diberikan lewat
argumen CLI atau `ml/data/konfigurasi.json`.
"""

import argparse
import csv
import hashlib
import json
import logging
import os
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, TextIO

import numpy as np
from sklearn.model_selection import train_test_split

from app.ml.model import hash_teks_model
from app.ml.praproses import VERSI_PRAPROSES, praproses

LABEL_VALID = ("normal", "penipuan", "promo")

# Sumber nilai: brief tugas Fase 1 (bagi_data(rasio_uji=0.2, seed=42)).
SEED_DEFAULT = 42
RASIO_UJI_DEFAULT = 0.2

VERSI_SKEMA_PEMBAGIAN = 1

DIR_ML = Path(__file__).resolve().parent
DIR_DATA = DIR_ML / "data"
DIR_MODEL = DIR_ML / "model"
# Setiap versi model: `ml/model/versi/<versi>/{model.joblib,metrics.json}` (brief Fase 6).
DIR_VERSI_MODEL = DIR_MODEL / "versi"
PATH_PEMBAGIAN_DEFAULT = DIR_DATA / "pembagian.json"
PATH_KONFIGURASI_DEFAULT = DIR_DATA / "konfigurasi.json"
# Sumber: brief tugas "uji terpisah" (penghitung dan jejak di-commit seperti pembagian.json).
PATH_JEJAK_UJI_TERPISAH_DEFAULT = DIR_DATA / "uji_terpisah.json"


logger = logging.getLogger(__name__)


class ErrorData(ValueError):
    """Masalah pada data (kolom, isi, atau struktur)."""


class ErrorLabel(ErrorData):
    """Label mentah tidak ada di peta label, atau peta label tidak valid."""


class PembagianTidakCocok(ErrorData):
    """Test set terkunci tidak cocok dengan data atau versi praproses yang sekarang."""


class PembagianTidakAda(ErrorData):
    """`pembagian.json` belum ada dan tidak diminta dibuat (`--buat-pembagian`)."""


@dataclass(frozen=True)
class Contoh:
    teks: str
    label: str
    # True untuk contoh dari sumber `hanya_latih`: tidak boleh menjadi kandidat test set.
    hanya_latih: bool = False


@dataclass(frozen=True)
class HasilDedup:
    contoh: list[Contoh]
    duplikat_dibuang: int  # baris ke-2 dan seterusnya dari teks yang labelnya konsisten
    konflik_teks: int  # jumlah teks (setelah praproses) dengan label berbeda
    konflik_baris: int  # jumlah baris yang dibuang karena konflik


@dataclass(frozen=True)
class Pembagian:
    """Isi `pembagian.json`: test set terkunci (hanya hash dan label, tanpa teks)."""

    versi_praproses: int
    versi_kunci: int  # naik 1 setiap kali test set diperluas
    seed: int  # seed pembagian awal dan perluasan
    rasio_uji: float  # rasio target
    hash_dataset: str  # ringkasan data saat dikunci atau terakhir diperluas
    uji: dict[str, str]  # hash teks-praproses -> label
    hash_latih: tuple[str, ...]  # hash contoh yang pernah dipakai sebagai latih
    jumlah_evaluasi_test: int

    @property
    def hash_uji(self) -> tuple[str, ...]:
        return tuple(sorted(self.uji))

    @property
    def hash_test_set(self) -> str:
        return _ringkas_pasangan(self.uji.items())

    def ke_dict(self) -> dict[str, Any]:
        return {
            "versi_skema": VERSI_SKEMA_PEMBAGIAN,
            "versi_praproses": self.versi_praproses,
            "versi_kunci": self.versi_kunci,
            "seed": self.seed,
            "rasio_uji": self.rasio_uji,
            "hash_dataset": self.hash_dataset,
            "jumlah_uji": len(self.uji),
            "jumlah_evaluasi_test": self.jumlah_evaluasi_test,
            "hash_test_set": self.hash_test_set,
            "uji": dict(sorted(self.uji.items())),
            "hash_latih": list(self.hash_latih),
        }


@dataclass(frozen=True)
class SumberData:
    path: Path
    kolom_teks: str
    kolom_label: str
    peta_label: dict[str, str] = field(default_factory=dict)
    # Sumber opsional dilewati bila berkasnya tidak ada (mis. `laporan_disetujui.csv`, yang baru
    # ada setelah `python -m ml.ekspor_laporan`). Sumber wajib yang hilang tetap error.
    opsional: bool = False
    # Contoh dari sumber ini hanya boleh masuk latih (mis. laporan pengguna): tidak pernah
    # menjadi kandidat test set, baik saat dikunci maupun saat diperluas.
    hanya_latih: bool = False


@dataclass(frozen=True)
class SetUjiTerpisah:
    """Set uji di luar test set utama (kunci `uji_terpisah` di konfigurasi).

    Tidak pernah dipakai melatih, CV, fit TF-IDF, atau kalibrasi, dan tidak masuk
    `pembagian.json`. Lihat `ml/uji_terpisah.py`.
    """

    nama: str
    path: Path
    kolom_teks: str
    kolom_label: str
    peta_label: dict[str, str]
    kolom_kelompok: str | None = None


@dataclass(frozen=True)
class BarisCsv:
    nomor: int  # nomor baris di berkas tempat rekaman dimulai (header = baris 1)
    contoh: Contoh
    kelompok: str | None  # nilai `kolom_kelompok`, None jika kolom itu tidak diminta


def hash_teks(teks: str) -> str:
    """SHA-256 dari teks setelah `praproses`; identitas sebuah contoh untuk dedup dan split.

    Definisinya satu: `app.ml.model.hash_teks_model`, yang juga dipakai
    `app.tugas.daftarkan_model` untuk mencocokkan laporan dengan `hash_latih` sebuah versi.
    """
    return hash_teks_model(teks)


def _ringkas_pasangan(pasangan: Iterable[tuple[str, str]]) -> str:
    baris = sorted(f"{h}\t{label}" for h, label in pasangan)
    return hashlib.sha256("\n".join(baris).encode("utf-8")).hexdigest()


def ringkasan_hash(contoh: list[Contoh]) -> str:
    """SHA-256 dari himpunan (hash teks, label); tidak bergantung pada urutan."""
    return _ringkas_pasangan((hash_teks(c.teks), c.label) for c in contoh)


def hitung_per_kelas(contoh: list[Contoh]) -> dict[str, int]:
    hitung = Counter(c.label for c in contoh)
    hasil = {kelas: hitung.get(kelas, 0) for kelas in LABEL_VALID}
    hasil["total"] = len(contoh)
    return hasil


# --- Memuat CSV -------------------------------------------------------------------------


def _periksa_peta(peta_label: dict[str, str]) -> None:
    tidak_valid = sorted({v for v in peta_label.values() if v not in LABEL_VALID})
    if tidak_valid:
        raise ErrorLabel(
            f"peta label berisi kelas yang tidak dikenal: {tidak_valid}; "
            f"kelas valid: {list(LABEL_VALID)}"
        )


def urai_csv(
    berkas: TextIO,
    asal: str | Path,
    kolom_teks: str,
    kolom_label: str,
    peta_label: dict[str, str],
    kolom_kelompok: str | None = None,
) -> list[BarisCsv]:
    """Urai CSV (sudah terbuka dengan `newline=""`) menjadi `BarisCsv`.

    Kolom lain di luar yang diminta diabaikan. Label mentah yang tidak ada di `peta_label`
    menghentikan proses dengan `ErrorLabel` (semua label tak dikenal dilaporkan sekaligus).
    Baris dengan teks kosong ditolak, bukan dibuang diam-diam. `nomor` adalah nomor baris
    fisik tempat rekaman dimulai, sehingga cocok dengan editor walau ada baris kosong atau
    teks multi-baris.
    """
    _periksa_peta(peta_label)
    pembaca = csv.reader(berkas)
    header = next(pembaca, None) or []
    posisi = {nama: i for i, nama in enumerate(header)}
    diminta = [kolom_teks, kolom_label] + ([kolom_kelompok] if kolom_kelompok else [])
    for nama in diminta:
        if nama not in posisi:
            raise ErrorData(f"kolom '{nama}' tidak ada di {asal}; kolom tersedia: {header}")

    def nilai(rekaman: list[str], nama: str) -> str:
        i = posisi[nama]
        return rekaman[i] if i < len(rekaman) else ""

    hasil: list[BarisCsv] = []
    label_asing: Counter[str] = Counter()
    baris_kosong: list[int] = []
    akhir_sebelumnya = pembaca.line_num
    for rekaman in pembaca:
        nomor = akhir_sebelumnya + 1
        akhir_sebelumnya = pembaca.line_num
        if not rekaman:  # baris kosong; tidak dianggap rekaman
            continue
        mentah = nilai(rekaman, kolom_label).strip()
        teks = nilai(rekaman, kolom_teks)
        if mentah not in peta_label:
            label_asing[mentah] += 1
            continue
        if not praproses(teks):
            baris_kosong.append(nomor)
            continue
        kelompok = nilai(rekaman, kolom_kelompok).strip() if kolom_kelompok else None
        hasil.append(BarisCsv(nomor, Contoh(teks=teks, label=peta_label[mentah]), kelompok))
    if label_asing:
        raise ErrorLabel(
            f"label mentah tidak ada di peta label ({asal}): "
            f"{dict(label_asing)}; peta berisi {sorted(peta_label)}"
        )
    if baris_kosong:
        raise ErrorData(f"teks kosong di {asal}, baris: {baris_kosong[:10]}")
    return hasil


def muat_csv(
    path: str | Path,
    kolom_teks: str,
    kolom_label: str,
    peta_label: dict[str, str],
    encoding: str = "utf-8-sig",
) -> list[Contoh]:
    """Baca CSV menjadi daftar `Contoh`; kolom tambahan (mis. `modus`, `sumber`) diabaikan."""
    with open(path, newline="", encoding=encoding) as berkas:
        baris = urai_csv(berkas, path, kolom_teks, kolom_label, peta_label)
    return [b.contoh for b in baris]


# --- Dedup ------------------------------------------------------------------------------


def hapus_duplikat(contoh: list[Contoh]) -> HasilDedup:
    """Hapus duplikat berdasarkan hasil `praproses`.

    Teks yang sama dengan label sama: yang pertama dipertahankan, dengan `hanya_latih` True jika
    salah satu salinannya hanya-latih. Teks yang sama dengan label berbeda (konflik): semua
    barisnya dibuang. Urutan kemunculan pertama dijaga.
    """
    kelompok: dict[str, list[Contoh]] = {}
    for c in contoh:
        kelompok.setdefault(praproses(c.teks), []).append(c)
    hasil: list[Contoh] = []
    duplikat = konflik_teks = konflik_baris = 0
    for baris in kelompok.values():
        if len({c.label for c in baris}) > 1:
            konflik_teks += 1
            konflik_baris += len(baris)
            continue
        pertama = baris[0]
        if not pertama.hanya_latih and any(c.hanya_latih for c in baris):
            pertama = replace(pertama, hanya_latih=True)
        hasil.append(pertama)
        duplikat += len(baris) - 1
    return HasilDedup(hasil, duplikat, konflik_teks, konflik_baris)


# --- Pembagian dan penguncian test set --------------------------------------------------


def _urut(contoh: list[Contoh]) -> list[Contoh]:
    return sorted(contoh, key=lambda c: hash_teks(c.teks))


def _pastikan_unik(contoh: list[Contoh]) -> dict[str, Contoh]:
    peta = {hash_teks(c.teks): c for c in contoh}
    if len(peta) != len(contoh):
        raise ErrorData("data masih memuat duplikat; jalankan hapus_duplikat lebih dulu")
    return peta


def bagi_data(
    contoh: list[Contoh],
    rasio_uji: float = RASIO_UJI_DEFAULT,
    seed: int = SEED_DEFAULT,
) -> tuple[list[Contoh], list[Contoh]]:
    """Bagi stratified menjadi (latih, uji). Wajib dijalankan setelah `hapus_duplikat`.

    Contoh diurutkan menurut hash teks lebih dulu, sehingga hasil tidak bergantung pada
    urutan baris di CSV.
    """
    if not 0 < rasio_uji < 1:
        raise ValueError("rasio_uji harus di antara 0 dan 1")
    peta = _pastikan_unik(contoh)
    urut = [peta[h] for h in sorted(peta)]
    latih, uji = train_test_split(
        urut,
        test_size=rasio_uji,
        random_state=seed,
        stratify=[c.label for c in urut],
    )
    # Urutan kanonik (menurut hash) agar CV dan pelatihan identik, baik pembagian baru dibuat
    # maupun dimuat dari pembagian.json; StratifiedKFold(shuffle=True) bergantung pada urutan.
    return _urut(list(latih)), _urut(list(uji))


def buat_pembagian(
    latih: list[Contoh], uji: list[Contoh], rasio_uji: float, seed: int
) -> Pembagian:
    """Pembagian awal (`versi_kunci` 1) dari data latih dan uji hasil `bagi_data`."""
    return Pembagian(
        versi_praproses=VERSI_PRAPROSES,
        versi_kunci=1,
        seed=seed,
        rasio_uji=rasio_uji,
        hash_dataset=ringkasan_hash([*latih, *uji]),
        uji={hash_teks(c.teks): c.label for c in uji},
        hash_latih=tuple(sorted(hash_teks(c.teks) for c in latih)),
        jumlah_evaluasi_test=0,
    )


def _periksa_versi(pembagian: Pembagian) -> None:
    if pembagian.versi_praproses != VERSI_PRAPROSES:
        raise PembagianTidakCocok(
            f"versi praproses berubah: pembagian dikunci dengan versi {pembagian.versi_praproses}, "
            f"kode sekarang versi {VERSI_PRAPROSES}. Hash test set tidak lagi sebanding dengan "
            "hash saat dikunci. Kembalikan praproses atau buat pembagian baru dengan sengaja "
            "dan catat alasannya."
        )


def selesaikan_konflik_uji(
    contoh_mentah: list[Contoh], pembagian: Pembagian
) -> tuple[list[Contoh], int]:
    """Buang baris yang teksnya ada di test set tetapi labelnya berbeda dari label terkunci.

    Contoh di test set selalu menang. Mengembalikan (baris yang dipertahankan, jumlah dibuang).
    """
    hasil = [c for c in contoh_mentah if pembagian.uji.get(hash_teks(c.teks), c.label) == c.label]
    return hasil, len(contoh_mentah) - len(hasil)


def terapkan_pembagian(
    contoh: list[Contoh], pembagian: Pembagian
) -> tuple[list[Contoh], list[Contoh]]:
    """Pisahkan `contoh` menurut test set terkunci.

    Versi praproses harus sama. Setiap hash uji harus ada di data (jika tidak:
    `PembagianTidakCocok`), dan label contoh uji harus sama dengan saat dikunci. Contoh lain,
    termasuk yang baru ditambahkan, menjadi latih.
    """
    _periksa_versi(pembagian)
    peta = _pastikan_unik(contoh)
    hilang = [h for h in pembagian.uji if h not in peta]
    if hilang:
        raise PembagianTidakCocok(
            f"{len(hilang)} dari {len(pembagian.uji)} contoh test set terkunci tidak "
            "ditemukan di data; data berubah sehingga test set tidak lagi utuh"
        )
    uji = _urut([peta[h] for h in pembagian.uji])
    if ringkasan_hash(uji) != pembagian.hash_test_set:
        raise PembagianTidakCocok("label contoh test set berubah sejak dikunci")
    terkunci = set(pembagian.uji)
    latih = _urut([c for h, c in peta.items() if h not in terkunci])
    if not latih:
        raise PembagianTidakCocok("tidak ada data latih setelah test set dikeluarkan")
    return latih, uji


def perluas_uji(contoh: list[Contoh], pembagian: Pembagian) -> Pembagian:
    """Perluas test set dengan contoh baru. Hanya menambah.

    Contoh baru = hash yang tidak ada di test set maupun daftar latih yang tercatat. Contoh
    `hanya_latih` (laporan pengguna, dll.) tidak pernah menjadi kandidat uji: hash-nya langsung
    dicatat ke latih. Kandidat uji dibagi stratified per kelas dengan seed dan rasio dari
    pembagian (jumlah uji per kelas = pembulatan terdekat rasio x jumlah kandidat di kelas itu).
    Contoh lama tidak pernah dipindah. `versi_kunci` naik 1 bila ada contoh yang masuk ke test set.
    Jika semua contoh baru hanya-latih, tidak ada yang diperluas: hanya `hash_latih` bertambah
    (sama seperti tanpa `--perluas-uji`). `contoh` harus sudah dedup.
    """
    _periksa_versi(pembagian)
    peta = _pastikan_unik(contoh)
    dikenal = set(pembagian.uji) | set(pembagian.hash_latih)
    baru = [peta[h] for h in sorted(peta) if h not in dikenal]
    if not baru:
        return pembagian
    kandidat = [c for c in baru if not c.hanya_latih]
    if not kandidat:
        return replace(
            pembagian,
            hash_latih=tuple(sorted({*pembagian.hash_latih, *(hash_teks(c.teks) for c in baru)})),
        )
    acak = np.random.RandomState(pembagian.seed)
    uji_baru: list[Contoh] = []
    for kelas in LABEL_VALID:
        grup = [c for c in kandidat if c.label == kelas]
        jumlah = int(pembagian.rasio_uji * len(grup) + 0.5)
        urutan = acak.permutation(len(grup))
        uji_baru.extend(grup[i] for i in urutan[:jumlah])
    hash_uji_baru = {hash_teks(c.teks) for c in uji_baru}
    latih_baru = [hash_teks(c.teks) for c in baru if hash_teks(c.teks) not in hash_uji_baru]
    uji = {**pembagian.uji, **{hash_teks(c.teks): c.label for c in uji_baru}}
    return replace(
        pembagian,
        versi_kunci=pembagian.versi_kunci + (1 if uji_baru else 0),
        hash_dataset=ringkasan_hash(contoh),
        uji=dict(sorted(uji.items())),
        hash_latih=tuple(sorted({*pembagian.hash_latih, *latih_baru})),
    )


def catat_latih_baru(pembagian: Pembagian, latih: list[Contoh]) -> Pembagian:
    """Catat contoh latih yang belum tercatat, agar `perluas_uji` tahu mana yang sudah dipakai."""
    hash_baru = {hash_teks(c.teks) for c in latih} - set(pembagian.hash_latih)
    if not hash_baru:
        return pembagian
    return replace(pembagian, hash_latih=tuple(sorted({*pembagian.hash_latih, *hash_baru})))


def catat_evaluasi(pembagian: Pembagian) -> Pembagian:
    """Naikkan penghitung evaluasi test set."""
    return replace(pembagian, jumlah_evaluasi_test=pembagian.jumlah_evaluasi_test + 1)


def simpan_pembagian(path: str | Path, pembagian: Pembagian) -> None:
    """Tulis `pembagian.json` baru. Gagal jika berkas sudah ada: test set tidak ditimpa."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "x", encoding="utf-8") as berkas:
        json.dump(pembagian.ke_dict(), berkas, indent=2)
        berkas.write("\n")


def perbarui_pembagian(path: str | Path, lama: Pembagian, baru: Pembagian) -> None:
    """Ganti `pembagian.json` dengan `baru`, hanya jika perubahannya sebatas penambahan.

    Syarat: isi berkas di disk masih sama dengan `lama`; test set dan daftar latih hanya
    bertambah (label uji tidak berubah); `versi_kunci`, penghitung evaluasi, seed, rasio, dan
    versi praproses tidak turun atau berubah. Penulisan atomik.
    """
    path = Path(path)
    if muat_pembagian(path) != lama:
        raise ErrorData(f"{path} berubah di disk saat proses berjalan; ulangi dari awal")
    if not (
        lama.uji.items() <= baru.uji.items()
        and set(lama.hash_latih) <= set(baru.hash_latih)
        and set(baru.uji).isdisjoint(baru.hash_latih)
        and baru.versi_kunci >= lama.versi_kunci
        and baru.jumlah_evaluasi_test >= lama.jumlah_evaluasi_test
        and (baru.seed, baru.rasio_uji, baru.versi_praproses)
        == (lama.seed, lama.rasio_uji, lama.versi_praproses)
    ):
        raise ErrorData("perubahan pembagian ditolak: test set terkunci hanya boleh ditambah")
    sementara = path.with_name(path.name + ".tmp")
    sementara.write_text(json.dumps(baru.ke_dict(), indent=2) + "\n", encoding="utf-8")
    os.replace(sementara, path)


def muat_pembagian(path: str | Path) -> Pembagian:
    try:
        mentah = json.loads(Path(path).read_text(encoding="utf-8"))
        if mentah["versi_skema"] != VERSI_SKEMA_PEMBAGIAN:
            raise ErrorData(f"versi skema pembagian tidak didukung: {mentah['versi_skema']}")
        uji = {str(h): str(label) for h, label in mentah["uji"].items()}
        if len(uji) != mentah["jumlah_uji"]:
            raise ErrorData("daftar uji tidak konsisten (jumlah)")
        asing = sorted({label for label in uji.values() if label not in LABEL_VALID})
        if asing:
            raise ErrorData(f"label tidak dikenal di daftar uji: {asing}")
        hash_latih = tuple(str(h) for h in mentah["hash_latih"])
        if len(set(hash_latih)) != len(hash_latih) or not set(uji).isdisjoint(hash_latih):
            raise ErrorData("daftar latih tidak konsisten (duplikat atau beririsan dengan uji)")
        pembagian = Pembagian(
            versi_praproses=int(mentah["versi_praproses"]),
            versi_kunci=int(mentah["versi_kunci"]),
            seed=int(mentah["seed"]),
            rasio_uji=float(mentah["rasio_uji"]),
            hash_dataset=str(mentah["hash_dataset"]),
            uji=uji,
            hash_latih=hash_latih,
            jumlah_evaluasi_test=int(mentah["jumlah_evaluasi_test"]),
        )
        if mentah["hash_test_set"] != pembagian.hash_test_set:
            raise ErrorData("hash_test_set tidak cocok dengan isi daftar uji (berkas diubah?)")
        return pembagian
    except (KeyError, TypeError, AttributeError, ValueError, json.JSONDecodeError) as galat:
        if isinstance(galat, ErrorData):
            raise
        raise ErrorData(f"berkas pembagian tidak valid: {path} ({galat!r})") from galat


@dataclass(frozen=True)
class HasilSiapan:
    latih: list[Contoh]
    uji: list[Contoh]
    pembagian: Pembagian  # keadaan efektif (mungkin sudah diperluas di memori)
    pembagian_disk: Pembagian  # keadaan di disk saat dimuat atau dibuat
    dedup: HasilDedup
    konflik_dengan_uji: int  # baris baru yang dibuang karena konflik dengan test set
    uji_ditambahkan: int  # contoh yang masuk test set pada pemanggilan ini (--perluas-uji)
    baru_dibuat: bool


def siapkan_pembagian(
    contoh_mentah: list[Contoh],
    path: str | Path,
    *,
    buat: bool = False,
    perluas: bool = False,
    rasio_uji: float = RASIO_UJI_DEFAULT,
    seed: int = SEED_DEFAULT,
    tulis: bool = True,
) -> HasilSiapan:
    """Dedup lalu pisahkan data menurut test set terkunci.

    - `buat=True`: bagi stratified dan tulis `pembagian.json` baru (gagal bila sudah ada).
    - Tanpa `buat`: `pembagian.json` wajib ada (`PembagianTidakAda` bila tidak). Argumen
      `rasio_uji` dan `seed` diabaikan; berkas yang menang. Baris yang berkonflik label dengan
      test set dibuang lebih dulu (test set menang), baru dedup. Contoh baru masuk latih,
      atau, dengan `perluas=True`, sebagian masuk test set (lihat `perluas_uji`).
    Fungsi ini tidak mengubah berkas yang sudah ada; penyimpanan perubahan dilakukan pemanggil
    lewat `perbarui_pembagian`. Dengan `buat=True` berkas baru ditulis di sini, kecuali
    `tulis=False`: pemanggil menulisnya sendiri (`simpan_pembagian`) setelah pemeriksaan lain
    lolos; `HasilSiapan.baru_dibuat` menandai bahwa itu perlu dilakukan.
    """
    path = Path(path)
    if buat and perluas:
        raise ErrorData("--buat-pembagian dan --perluas-uji tidak bisa dipakai bersamaan")
    if buat:
        if path.exists():
            raise ErrorData(
                f"{path} sudah ada; test set terkunci tidak dibuat ulang. Hapus manual hanya "
                "jika sengaja membagi ulang, dan catat alasannya."
            )
        dedup = hapus_duplikat(contoh_mentah)
        kandidat = [c for c in dedup.contoh if not c.hanya_latih]
        latih, uji = bagi_data(kandidat, rasio_uji=rasio_uji, seed=seed)
        # Contoh hanya-latih tidak ikut dibagi: seluruhnya latih.
        latih = _urut([*latih, *(c for c in dedup.contoh if c.hanya_latih)])
        pembagian = buat_pembagian(latih, uji, rasio_uji, seed)
        if tulis:
            simpan_pembagian(path, pembagian)
        return HasilSiapan(latih, uji, pembagian, pembagian, dedup, 0, 0, True)
    if not path.exists():
        raise PembagianTidakAda(
            f"{path} belum ada. Buat test set terkunci sekali dengan --buat-pembagian, setelah "
            "data awal lengkap (termasuk contoh_tambahan*.csv)."
        )
    disk = muat_pembagian(path)
    _periksa_versi(disk)
    mentah, konflik = selesaikan_konflik_uji(contoh_mentah, disk)
    dedup = hapus_duplikat(mentah)
    efektif = perluas_uji(dedup.contoh, disk) if perluas else disk
    # Jaring pengaman kedua: apa pun yang terjadi di `perluas_uji`, contoh hanya-latih yang baru
    # tidak boleh ada di test set.
    bocor = {hash_teks(c.teks) for c in dedup.contoh if c.hanya_latih} & (
        set(efektif.uji) - set(disk.uji)
    )
    if bocor:
        raise PembagianTidakCocok(
            f"{len(bocor)} contoh hanya-latih (mis. laporan pengguna) masuk test set; ditolak"
        )
    latih, uji = terapkan_pembagian(dedup.contoh, efektif)
    return HasilSiapan(
        latih, uji, efektif, disk, dedup, konflik, len(efektif.uji) - len(disk.uji), False
    )


# --- Sumber data dari konfigurasi atau argumen CLI --------------------------------------


def _boolean_opsional(nilai: object, nama: str = "opsional") -> bool:
    if not isinstance(nilai, bool):
        raise TypeError(f"'{nama}' harus berupa true atau false")
    return nilai


def muat_konfigurasi(path: str | Path) -> list[SumberData]:
    """Baca `konfigurasi.json`.

    Bentuk: {"sumber": [{"path", "kolom_teks", "kolom_label", "peta_label", "opsional",
    "hanya_latih"}]}. `opsional` (boolean, bawaan false): jika true dan berkasnya tidak ada,
    sumber dilewati. `hanya_latih` (boolean, bawaan false): jika true, contoh sumber itu tidak
    pernah menjadi kandidat test set (lihat docstring modul).
    """
    path = Path(path)
    if not path.is_file():
        raise ErrorData(f"berkas konfigurasi tidak ditemukan: {path}")
    try:
        mentah = json.loads(path.read_text(encoding="utf-8"))
        return [
            SumberData(
                path=Path(s["path"]),
                kolom_teks=s["kolom_teks"],
                kolom_label=s["kolom_label"],
                peta_label={str(k): str(v) for k, v in s["peta_label"].items()},
                opsional=_boolean_opsional(s.get("opsional", False), "opsional"),
                hanya_latih=_boolean_opsional(s.get("hanya_latih", False), "hanya_latih"),
            )
            for s in mentah["sumber"]
        ]
    except (KeyError, TypeError, AttributeError, json.JSONDecodeError) as galat:
        raise ErrorData(f"konfigurasi tidak valid: {path} ({galat!r})") from galat


def muat_uji_terpisah_konfigurasi(path: str | Path) -> list[SetUjiTerpisah]:
    """Baca kunci opsional `uji_terpisah` di `konfigurasi.json`; tanpa kunci: daftar kosong.

    Bentuk: {"uji_terpisah": [{"nama", "path", "kolom_teks", "kolom_label", "peta_label",
    "kolom_kelompok" (opsional)}]}. `nama` unik dan menjadi kunci di `metrics.json` serta
    `uji_terpisah.json`.
    """
    path = Path(path)
    if not path.is_file():
        raise ErrorData(f"berkas konfigurasi tidak ditemukan: {path}")
    try:
        mentah = json.loads(path.read_text(encoding="utf-8"))
        daftar = mentah.get("uji_terpisah", [])
        if not isinstance(daftar, list):
            raise TypeError("'uji_terpisah' harus berupa daftar")
        hasil = []
        for s in daftar:
            nama = s["nama"]
            if not isinstance(nama, str) or not nama.strip():
                raise TypeError("'nama' set uji terpisah harus berupa teks tidak kosong")
            peta = {str(k): str(v) for k, v in s["peta_label"].items()}
            _periksa_peta(peta)
            kelompok = s.get("kolom_kelompok")
            hasil.append(
                SetUjiTerpisah(
                    nama=nama,
                    path=Path(s["path"]),
                    kolom_teks=s["kolom_teks"],
                    kolom_label=s["kolom_label"],
                    peta_label=peta,
                    kolom_kelompok=str(kelompok) if kelompok else None,
                )
            )
    except (KeyError, TypeError, AttributeError, json.JSONDecodeError) as galat:
        raise ErrorData(f"konfigurasi uji_terpisah tidak valid: {path} ({galat!r})") from galat
    kembar = sorted(n for n, jumlah in Counter(h.nama for h in hasil).items() if jumlah > 1)
    if kembar:
        raise ErrorData(f"nama set uji terpisah harus unik, ganda: {kembar} ({path})")
    return hasil


def muat_semua(sumber: list[SumberData]) -> list[Contoh]:
    if not sumber:
        raise ErrorData("tidak ada sumber data")
    hasil: list[Contoh] = []
    dilewati = 0
    for s in sumber:
        if s.opsional and not s.path.is_file():
            logger.info("Sumber opsional dilewati (berkas tidak ada): %s", s.path)
            dilewati += 1
            continue
        contoh = muat_csv(s.path, s.kolom_teks, s.kolom_label, s.peta_label)
        if s.hanya_latih:
            contoh = [replace(c, hanya_latih=True) for c in contoh]
        hasil.extend(contoh)
    if dilewati == len(sumber):
        raise ErrorData("tidak ada data: semua sumber bersifat opsional dan berkasnya tidak ada")
    return hasil


def tambah_argumen_data(parser: argparse.ArgumentParser) -> None:
    """Argumen sumber data yang dipakai bersama oleh `train.py` dan `evaluate.py`."""
    kelompok = parser.add_argument_group("sumber data")
    kelompok.add_argument("--konfigurasi", type=Path, help="berkas konfigurasi JSON sumber data")
    kelompok.add_argument("--csv", type=Path, help="satu berkas CSV (alternatif konfigurasi)")
    kelompok.add_argument("--kolom-teks", help="nama kolom teks (dengan --csv)")
    kelompok.add_argument("--kolom-label", help="nama kolom label (dengan --csv)")
    kelompok.add_argument(
        "--peta-label",
        help='JSON kode mentah -> kelas, mis. \'{"kode_a": "normal"}\' (dengan --csv)',
    )
    kelompok.add_argument(
        "--jejak-uji-terpisah",
        type=Path,
        default=PATH_JEJAK_UJI_TERPISAH_DEFAULT,
        help="berkas penghitung dan riwayat evaluasi set uji terpisah (dipakai jika ada "
        "kunci uji_terpisah di konfigurasi)",
    )


def sumber_dari_args(args: argparse.Namespace) -> list[SumberData]:
    if args.csv is not None:
        if args.konfigurasi is not None:
            raise ErrorData("pakai --csv atau --konfigurasi, jangan keduanya")
        if not (args.kolom_teks and args.kolom_label and args.peta_label):
            raise ErrorData("--csv memerlukan --kolom-teks, --kolom-label, dan --peta-label")
        try:
            peta = json.loads(args.peta_label)
            peta = {str(k): str(v) for k, v in peta.items()}
        except (json.JSONDecodeError, AttributeError) as galat:
            raise ErrorData(f"--peta-label bukan JSON objek yang valid ({galat!r})") from galat
        return [SumberData(args.csv, args.kolom_teks, args.kolom_label, peta)]
    return muat_konfigurasi(args.konfigurasi or PATH_KONFIGURASI_DEFAULT)


def uji_terpisah_dari_args(args: argparse.Namespace) -> list[SetUjiTerpisah]:
    """Set uji terpisah dari konfigurasi. Mode `--csv` (satu berkas) tidak punya set terpisah."""
    if args.csv is not None:
        return []
    return muat_uji_terpisah_konfigurasi(args.konfigurasi or PATH_KONFIGURASI_DEFAULT)
