"""Set uji terpisah: ukuran tambahan di luar test set utama (dipakai pertama untuk "modus baru").

Test set utama dikunci dari dataset asli (`pembagian.json`). Contoh tambahan yang ditulis
sendiri (modus baru) masuk latih lewat `sumber`; kemampuan model pada modus itu diukur dengan
set uji terpisah yang ditulis tersendiri dan dilaporkan terpisah di `metrics.json["uji_terpisah"]`.

Aturan isolasi (urutan ini menjaga agar set terpisah tidak bocor dan tidak mengubah model):
- Set dibaca dari CSV-nya sendiri (kunci `uji_terpisah` di konfigurasi), tidak lewat `sumber`.
  Isinya tidak pernah masuk latih, CV, fit TF-IDF, kalibrasi, maupun `pembagian.json`, dan tidak
  terpengaruh `--buat-pembagian` atau `--perluas-uji`.
- Dedup di dalam set memakai `hash_teks` (hash teks-praproses) yang sama dengan pipeline. Teks
  sama berlabel sama: yang pertama dipertahankan. Teks sama berlabel berbeda: error (set uji
  tidak boleh punya label yang bertentangan).
- Contoh yang hash-nya sama dengan contoh latih, data sumber, atau test set utama menghentikan
  proses (`TumpangTindihUjiTerpisah`) dengan nama set, jumlah, dan nomor baris CSV. Tidak ada
  yang dibuang diam-diam.
- Set dievaluasi sekali per pelatihan, sesudah model akhir dilatih, dan oleh `ml.evaluate`.
  `--tanpa-test` tidak memuat dan tidak mengevaluasinya.
- `ml/data/uji_terpisah.json` (di-commit, tanpa teks) mencatat SHA-256 berkas aktif, penghitung
  evaluasi, dan `riwayat` SHA lama. Berkas CSV yang berubah (SHA beda) memindahkan entri lama ke
  riwayat dan penghitung mulai dari 0, sehingga mengubah set uji setelah hasilnya terlihat
  tetap tercatat. Jika SHA baru pernah ada di riwayat (A -> B -> A), hitungannya dilanjutkan dari
  angka lama. `total_evaluasi_semua_versi` menjumlahkan evaluasi dari semua SHA.
- SHA dihitung dari byte mentah berkas: perubahan CRLF atau BOM dianggap perubahan berkas.
- Jejak yang hilang tidak boleh diam-diam dibuat ulang dari nol (`periksa_jejak_tidak_hilang`).
"""

import hashlib
import io
import json
import os
from collections import Counter
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from ml.dataset import (
    LABEL_VALID,
    Contoh,
    ErrorData,
    SetUjiTerpisah,
    hash_teks,
    hitung_per_kelas,
    urai_csv,
)

# Sumber: brief tugas "uji terpisah" (skema berkas) dan pola `pembagian.json`.
VERSI_SKEMA_JEJAK = 1
# Sumber: pola pesan error `muat_csv` di ml/dataset.py (melaporkan paling banyak 10 baris).
MAKS_BARIS_DILAPORKAN = 10
KELOMPOK_KOSONG = "(tanpa kelompok)"


class TumpangTindihUjiTerpisah(ErrorData):
    """Contoh set uji terpisah identik dengan contoh latih, data sumber, atau test set utama."""


@dataclass(frozen=True)
class ContohTerpisah:
    contoh: Contoh
    nomor: int  # nomor baris di CSV tempat contoh dimulai (header = baris 1)
    kelompok: str | None
    hash: str


@dataclass(frozen=True)
class SetSiap:
    """Set uji terpisah yang sudah dimuat dan dideduplikasi, siap diperiksa dan dievaluasi."""

    spec: SetUjiTerpisah
    data: tuple[ContohTerpisah, ...]
    sha256_berkas: str
    duplikat_dibuang: int

    @property
    def contoh(self) -> list[Contoh]:
        return [d.contoh for d in self.data]


def _format_baris(nomor: Iterable[int]) -> str:
    urut = sorted(nomor)
    tampil = ", ".join(str(n) for n in urut[:MAKS_BARIS_DILAPORKAN])
    sisa = len(urut) - MAKS_BARIS_DILAPORKAN
    return tampil + (f" dan {sisa} lainnya" if sisa > 0 else "")


def muat_set(spec: SetUjiTerpisah) -> SetSiap:
    """Baca CSV set (satu kali, SHA-256 dihitung dari byte yang sama yang diurai) lalu dedup."""
    try:
        mentah = spec.path.read_bytes()
    except OSError as galat:
        raise ErrorData(
            f"set uji terpisah '{spec.nama}': berkas tidak bisa dibaca: {spec.path} ({galat})"
        ) from galat
    try:
        teks = mentah.decode("utf-8-sig")
    except UnicodeDecodeError as galat:
        raise ErrorData(
            f"set uji terpisah '{spec.nama}': {spec.path} bukan UTF-8 yang valid ({galat})"
        ) from galat
    try:
        baris = urai_csv(
            io.StringIO(teks, newline=""),
            spec.path,
            spec.kolom_teks,
            spec.kolom_label,
            spec.peta_label,
            spec.kolom_kelompok,
        )
    except ErrorData as galat:
        raise type(galat)(f"set uji terpisah '{spec.nama}': {galat}") from galat
    if not baris:
        raise ErrorData(f"set uji terpisah '{spec.nama}' kosong: {spec.path}")

    kelompok_hash: dict[str, list[ContohTerpisah]] = {}
    for b in baris:
        h = hash_teks(b.contoh.teks)
        kelompok_hash.setdefault(h, []).append(ContohTerpisah(b.contoh, b.nomor, b.kelompok, h))
    konflik = [g for g in kelompok_hash.values() if len({d.contoh.label for d in g}) > 1]
    if konflik:
        raise ErrorData(
            f"set uji terpisah '{spec.nama}' ({spec.path}): {len(konflik)} teks berlabel "
            "bertentangan di dalam set; baris CSV: "
            f"{_format_baris(d.nomor for g in konflik for d in g)}. Perbaiki labelnya."
        )
    data = tuple(g[0] for g in kelompok_hash.values())
    return SetSiap(
        spec=spec,
        data=data,
        sha256_berkas=hashlib.sha256(mentah).hexdigest(),
        duplikat_dibuang=len(baris) - len(data),
    )


def periksa_tumpang_tindih(
    siap: SetSiap, *, hash_latih: Collection[str], hash_uji_utama: Collection[str]
) -> None:
    """Hentikan proses jika ada contoh set yang hash-nya sama dengan latih atau test set utama."""
    uji, latih = set(hash_uji_utama), set(hash_latih)
    di_uji = [d.nomor for d in siap.data if d.hash in uji]
    di_latih = [d.nomor for d in siap.data if d.hash not in uji and d.hash in latih]
    if not (di_uji or di_latih):
        return
    bagian = []
    if di_uji:
        bagian.append(
            f"{len(di_uji)} contoh identik dengan test set utama (baris CSV: "
            f"{_format_baris(di_uji)})"
        )
    if di_latih:
        bagian.append(
            f"{len(di_latih)} contoh identik dengan data latih/sumber (baris CSV: "
            f"{_format_baris(di_latih)})"
        )
    raise TumpangTindihUjiTerpisah(
        f"set uji terpisah '{siap.spec.nama}' ({siap.spec.path}) bocor: {'; '.join(bagian)}. "
        "Hapus atau tulis ulang contoh itu di CSV set; tidak dibuang otomatis. Jika ini terjadi "
        "pada --buat-pembagian, pembagian.json sudah tertulis dari data utama dan tetap sah: "
        "perbaiki set, lalu jalankan ulang TANPA --buat-pembagian."
    )


def siapkan_uji_terpisah(
    daftar: list[SetUjiTerpisah],
    *,
    contoh_mentah: list[Contoh],
    latih: list[Contoh],
    hash_latih_tercatat: Collection[str],
    hash_uji_utama: Collection[str],
) -> list[SetSiap]:
    """Muat semua set, lalu periksa tumpang tindih dengan latih, data sumber, dan test set utama.

    "Data sumber" mencakup baris yang dibuang saat dedup (duplikat atau konflik), karena teks itu
    sudah pernah ada di data latih mentah.
    """
    if not daftar:
        return []
    hash_latih = {hash_teks(c.teks) for c in [*latih, *contoh_mentah]} | set(hash_latih_tercatat)
    hasil = []
    for spec in daftar:
        siap = muat_set(spec)
        periksa_tumpang_tindih(siap, hash_latih=hash_latih, hash_uji_utama=hash_uji_utama)
        hasil.append(siap)
    return hasil


# --- Penghitung dan jejak ---------------------------------------------------------------


@dataclass(frozen=True)
class RiwayatSha:
    sha256_berkas: str
    jumlah_evaluasi: int


@dataclass(frozen=True)
class EntriJejak:
    sha256_berkas: str  # SHA-256 berkas CSV yang aktif
    jumlah_evaluasi: int  # berapa kali berkas aktif ini dievaluasi
    riwayat: tuple[RiwayatSha, ...] = field(default_factory=tuple)  # SHA lama, urut kronologis

    @property
    def total_evaluasi_semua_versi(self) -> int:
        return self.jumlah_evaluasi + sum(r.jumlah_evaluasi for r in self.riwayat)

    def per_sha(self) -> dict[str, int]:
        """Jumlah evaluasi per SHA (aktif dan riwayat digabung)."""
        hasil = {self.sha256_berkas: self.jumlah_evaluasi}
        for r in self.riwayat:
            hasil[r.sha256_berkas] = hasil.get(r.sha256_berkas, 0) + r.jumlah_evaluasi
        return hasil


@dataclass(frozen=True)
class Jejak:
    """Isi `uji_terpisah.json`: per nama set, SHA aktif, penghitung, dan riwayat. Tanpa teks."""

    entri: dict[str, EntriJejak] = field(default_factory=dict)

    def ke_dict(self) -> dict[str, Any]:
        return {
            "versi_skema": VERSI_SKEMA_JEJAK,
            "set": {
                nama: {
                    "sha256_berkas": e.sha256_berkas,
                    "jumlah_evaluasi": e.jumlah_evaluasi,
                    "total_evaluasi_semua_versi": e.total_evaluasi_semua_versi,
                    "riwayat": [
                        {"sha256_berkas": r.sha256_berkas, "jumlah_evaluasi": r.jumlah_evaluasi}
                        for r in e.riwayat
                    ],
                }
                for nama, e in sorted(self.entri.items())
            },
        }


def _bilangan(nilai: Any) -> int:
    if isinstance(nilai, bool) or not isinstance(nilai, int) or nilai < 0:
        raise ErrorData(f"jumlah_evaluasi harus bilangan bulat >= 0, bukan {nilai!r}")
    return nilai


def muat_jejak(path: str | Path) -> Jejak:
    """Baca `uji_terpisah.json`. Berkas yang belum ada berarti belum ada set yang dievaluasi."""
    path = Path(path)
    if not path.exists():
        return Jejak()
    try:
        mentah = json.loads(path.read_text(encoding="utf-8"))
        if mentah["versi_skema"] != VERSI_SKEMA_JEJAK:
            raise ErrorData(
                f"versi skema jejak uji terpisah tidak didukung: {mentah['versi_skema']}"
            )
        entri = {
            str(nama): EntriJejak(
                sha256_berkas=str(e["sha256_berkas"]),
                jumlah_evaluasi=_bilangan(e["jumlah_evaluasi"]),
                riwayat=tuple(
                    RiwayatSha(str(r["sha256_berkas"]), _bilangan(r["jumlah_evaluasi"]))
                    for r in e["riwayat"]
                ),
            )
            for nama, e in mentah["set"].items()
        }
        for nama, e in mentah["set"].items():
            if (
                _bilangan(e["total_evaluasi_semua_versi"])
                != entri[str(nama)].total_evaluasi_semua_versi
            ):
                raise ErrorData(f"total_evaluasi_semua_versi '{nama}' tidak cocok dengan isi jejak")
    except (KeyError, TypeError, AttributeError, ValueError, json.JSONDecodeError) as galat:
        if isinstance(galat, ErrorData):
            raise
        raise ErrorData(f"berkas jejak uji terpisah tidak valid: {path} ({galat!r})") from galat
    return Jejak(entri)


def catat_evaluasi_terpisah(jejak: Jejak, nama: str, sha256_berkas: str) -> Jejak:
    """Naikkan penghitung set `nama`.

    SHA sama dengan yang aktif: naik 1. SHA berbeda: entri aktif lama pindah ke riwayat. Jika SHA
    baru belum pernah ada, penghitung mulai dari 0 (lalu naik 1 untuk evaluasi ini); jika pernah
    ada di riwayat (A -> B -> A), entri riwayatnya diangkat kembali dan hitungannya dilanjutkan.
    """
    lama = jejak.entri.get(nama)
    if lama is None:
        baru = EntriJejak(sha256_berkas, 1)
    elif lama.sha256_berkas == sha256_berkas:
        baru = replace(lama, jumlah_evaluasi=lama.jumlah_evaluasi + 1)
    else:
        sebelumnya = sum(
            r.jumlah_evaluasi for r in lama.riwayat if r.sha256_berkas == sha256_berkas
        )
        sisa = tuple(r for r in lama.riwayat if r.sha256_berkas != sha256_berkas)
        riwayat = (*sisa, RiwayatSha(lama.sha256_berkas, lama.jumlah_evaluasi))
        baru = EntriJejak(sha256_berkas, sebelumnya + 1, riwayat)
    return Jejak({**jejak.entri, nama: baru})


def _perubahan_sah(lama: EntriJejak, baru: EntriJejak) -> bool:
    """Jumlah evaluasi per SHA tidak boleh turun dan tidak ada SHA yang hilang dari catatan."""
    nilai_baru = baru.per_sha()
    return all(nilai_baru.get(sha, -1) >= n for sha, n in lama.per_sha().items())


def periksa_jejak_tidak_hilang(
    nama_set: Collection[str],
    jejak: Jejak,
    path_jejak: str | Path,
    metrics_lama: dict[str, Any] | None,
) -> None:
    """Hentikan proses jika jejak tidak memuat set yang hasilnya sudah ada di `metrics.json`.

    Jejak yang hilang atau terpotong berarti penghitung akan mulai dari 0 dan menyembunyikan
    evaluasi sebelumnya. Jangan dibuat ulang; pulihkan dari git.
    """
    tercatat = (metrics_lama or {}).get("uji_terpisah") or {}
    hilang = sorted(n for n in nama_set if n in tercatat and n not in jejak.entri)
    if hilang:
        raise ErrorData(
            f"jejak uji terpisah {path_jejak} tidak memuat {hilang}, padahal metrics.json sudah "
            "memuat hasilnya: berkas jejak hilang atau terpotong. Pulihkan dari git "
            f"(`git restore {path_jejak}` atau `git checkout -- {path_jejak}`); jangan dibuat "
            "ulang dari nol karena penghitung evaluasi akan mulai dari 0 dan riwayat hilang."
        )


def simpan_jejak(path: str | Path, lama: Jejak, baru: Jejak) -> None:
    """Tulis jejak `baru` secara atomik, hanya jika disk masih sama dengan `lama` dan perubahannya
    sebatas penambahan (jumlah evaluasi per SHA tidak turun, tidak ada SHA yang hilang)."""
    path = Path(path)
    if muat_jejak(path) != lama:
        raise ErrorData(f"{path} berubah di disk saat proses berjalan; ulangi dari awal")
    for nama, entri_lama in lama.entri.items():
        entri_baru = baru.entri.get(nama)
        if entri_baru is None or not _perubahan_sah(entri_lama, entri_baru):
            raise ErrorData(
                f"perubahan jejak uji terpisah ditolak untuk '{nama}': penghitung dan riwayat "
                "hanya boleh bertambah"
            )
    path.parent.mkdir(parents=True, exist_ok=True)
    sementara = path.with_name(path.name + ".tmp")
    sementara.write_text(json.dumps(baru.ke_dict(), indent=2) + "\n", encoding="utf-8")
    os.replace(sementara, path)


# --- Evaluasi ---------------------------------------------------------------------------


def evaluasi_set(
    siap: SetSiap, pipeline: Any, latih: list[Contoh], jumlah_evaluasi: int, total_evaluasi: int
) -> dict[str, Any]:
    """Metrik satu set terpisah. Format `per_kelas` dan `confusion_matrix` sama dengan `test`.

    `recall_penipuan` bernilai None jika set tidak memuat contoh penipuan (bukan 0 yang
    menyesatkan). `f1_macro` dihitung atas ketiga kelas seperti `test`, sehingga kelas yang tidak
    ada di set menurunkannya; `f1_macro_kelas_berdukungan` hanya atas kelas yang punya contoh.
    """
    # Impor di sini untuk menghindari impor melingkar (train dan evaluate memakai modul ini).
    from ml.evaluate import hitung_metrik
    from ml.train import KELAS_PENTING, hitung_near_duplikat

    contoh = siap.contoh
    metrik = hitung_metrik(pipeline, contoh)
    per_kelas = metrik["per_kelas"]
    berdukungan = [k for k in LABEL_VALID if per_kelas[k]["dukungan"] > 0]
    recall_penting = per_kelas[KELAS_PENTING]
    hasil: dict[str, Any] = {
        "berkas": str(siap.spec.path),
        "sha256_berkas": siap.sha256_berkas,
        "jumlah_evaluasi": jumlah_evaluasi,
        "total_evaluasi_semua_versi": total_evaluasi,
        "jumlah_per_kelas": hitung_per_kelas(contoh),
        "duplikat_dibuang": siap.duplikat_dibuang,
        "accuracy": metrik["accuracy"],
        "f1_macro": metrik["f1_macro"],
        "f1_macro_kelas_berdukungan": (
            sum(per_kelas[k]["f1"] for k in berdukungan) / len(berdukungan)
        ),
        "kelas_tanpa_dukungan": [k for k in LABEL_VALID if k not in berdukungan],
        "recall_penipuan": recall_penting["recall"] if recall_penting["dukungan"] else None,
        "per_kelas": per_kelas,
        "confusion_matrix": metrik["confusion_matrix"],
        "per_kelompok": {},
        "near_duplikat_latih": hitung_near_duplikat(latih, contoh),
    }
    if siap.spec.kolom_kelompok:
        duga = list(pipeline.predict([c.teks for c in contoh]))
        grup: dict[str, list[tuple[str, str]]] = {}
        for d, prediksi in zip(siap.data, duga, strict=True):
            grup.setdefault(d.kelompok or KELOMPOK_KOSONG, []).append((d.contoh.label, prediksi))
        for nama, pasangan in sorted(grup.items()):
            benar_per_kelas = Counter(label for label, _ in pasangan)
            hasil["per_kelompok"][nama] = {
                "jumlah": len(pasangan),
                "benar": sum(1 for label, prediksi in pasangan if label == prediksi),
                # Label benar yang paling banyak; seri diselesaikan menurut urutan LABEL_VALID.
                "label_mayoritas": max(LABEL_VALID, key=lambda k: benar_per_kelas.get(k, 0)),
                "prediksi": {
                    k: n for k in LABEL_VALID if (n := sum(1 for _, p in pasangan if p == k))
                },
            }
    return hasil


def evaluasi_semua(
    daftar: list[SetSiap], pipeline: Any, latih: list[Contoh], jejak: Jejak
) -> tuple[dict[str, dict[str, Any]], Jejak]:
    """Evaluasi setiap set sekali. Murni: tidak menulis berkas; pemanggil menyimpan `jejak` baru
    lewat `simpan_jejak` setelah semua pemeriksaan lain lolos."""
    metrik: dict[str, dict[str, Any]] = {}
    for siap in daftar:
        jejak = catat_evaluasi_terpisah(jejak, siap.spec.nama, siap.sha256_berkas)
        entri = jejak.entri[siap.spec.nama]
        metrik[siap.spec.nama] = evaluasi_set(
            siap, pipeline, latih, entri.jumlah_evaluasi, entri.total_evaluasi_semua_versi
        )
    return metrik, jejak
