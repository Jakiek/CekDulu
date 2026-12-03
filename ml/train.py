"""Latih dan evaluasi model klasifikasi pesan (rancangan §4 "Model").

Alur (urutan ini menjaga agar test set tidak bocor):
1. Muat data. Baris yang berkonflik label dengan test set terkunci dibuang (test set menang,
   jumlahnya dicatat di metrics dan dilaporkan sebagai peringatan). Lalu `hapus_duplikat`, dan
   pisahkan menurut `pembagian.json`. `pembagian.json` hanya dibuat dengan `--buat-pembagian`
   (sekali, setelah data awal lengkap); `--perluas-uji` hanya menambah test set.
2. `pastikan_tidak_bocor`: tidak ada teks yang sama di latih dan uji.
3. Bandingkan MultinomialNB, LogisticRegression, dan LinearSVC dengan 5-fold
   StratifiedKFold hanya pada data latih. TF-IDF ikut dilatih ulang di tiap lipatan karena
   berada di dalam `Pipeline`.
4. Pilih algoritma dengan F1 macro rata-rata tertinggi. Jika selisih F1 macro terhadap yang
   tertinggi <= 0,01, pilih yang recall kelas penipuan rata-ratanya paling tinggi di antara
   kandidat tersebut (melewatkan penipuan lebih berbahaya daripada salah tandai).
   Latih ulang pemenang pada seluruh data latih, dibungkus
   `CalibratedClassifierCV(method="sigmoid", cv=5)`.
5. Evaluasi satu kali di test set terkunci, naikkan `jumlah_evaluasi_test`, simpan
   `model.joblib` dan `metrics.json` di `ml/model/versi/<versi>/` (atau `--keluaran-model`).
   Dengan `--tanpa-test` langkah 5 dilewati sama sekali
   (eksperimen: hanya CV, test set tidak disentuh, tidak ada model yang ditulis).
6. Jika konfigurasi punya kunci `uji_terpisah`, setiap set terpisah (modus baru, dll.) diperiksa
   tumpang tindihnya dengan latih dan test set utama sebelum CV, lalu dievaluasi sekali setelah
   model akhir dilatih dan dilaporkan di `metrics["uji_terpisah"]` (lihat `ml/uji_terpisah.py`).
   Set itu tidak pernah ikut latih, CV, TF-IDF, kalibrasi, atau `pembagian.json`. `--tanpa-test`
   tidak memuat maupun mengevaluasinya.

Nuansa kalibrasi (sengaja tidak diubah): fitur TF-IDF dilatih sekali pada seluruh data latih,
baru kemudian `CalibratedClassifierCV` membagi data latih menjadi 5 lipatan. Akibatnya IDF dan
kosakata sudah "melihat" lipatan kalibrasi (teksnya saja, tanpa label), tetapi tidak pernah
melihat test set. Model akhir adalah ensemble 5 estimator (satu per lipatan kalibrasi), bukan
satu estimator tunggal; `jelaskan` merata-ratakan koefisien kelimanya.

Seluruh proses deterministik dengan `--seed`. Jalankan dari akar repo:
`python -m ml.train --konfigurasi ml/data/konfigurasi.json`.
"""

import argparse
import json
import os
import platform
import sys
import warnings
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import sklearn
from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import make_scorer, recall_score
from sklearn.model_selection import StratifiedKFold, cross_validate
from sklearn.naive_bayes import MultinomialNB
from sklearn.pipeline import FeatureUnion, Pipeline
from sklearn.svm import LinearSVC

from app.ml.model import (
    NAMA_BERKAS_METRICS,
    NAMA_BERKAS_MODEL,
    NAMA_FITUR_KARAKTER,
    NAMA_FITUR_KATA,
    NAMA_LANGKAH_FITUR,
    NAMA_LANGKAH_KLASIFIKASI,
    NamaVersiTidakValid,
    dir_versi,
)
from app.ml.praproses import VERSI_PRAPROSES, praproses
from ml.dataset import (
    DIR_VERSI_MODEL,
    LABEL_VALID,
    PATH_PEMBAGIAN_DEFAULT,
    RASIO_UJI_DEFAULT,
    SEED_DEFAULT,
    Contoh,
    ErrorData,
    SetUjiTerpisah,
    catat_evaluasi,
    catat_latih_baru,
    hash_teks,
    hitung_per_kelas,
    muat_semua,
    perbarui_pembagian,
    ringkasan_hash,
    siapkan_pembagian,
    simpan_pembagian,
    sumber_dari_args,
    tambah_argumen_data,
    uji_terpisah_dari_args,
)
from ml.evaluate import hitung_metrik
from ml.uji_terpisah import (
    evaluasi_semua,
    muat_jejak,
    periksa_jejak_tidak_hilang,
    siapkan_uji_terpisah,
    simpan_jejak,
)

# Sumber konstanta: brief tugas Fase 1, rancangan §4 "Model", dan arahan orchestrator
# (min_df dan ambang near-duplicate).
ALGORITMA = ("multinomial_nb", "logistic_regression", "linear_svc")
N_LIPATAN = 5  # rancangan §4 butir 3: 5-fold cross-validation
SELISIH_F1_SERI = 0.01  # brief: selisih <= 0,01 dianggap seri, lalu recall penipuan menentukan
NGRAM_KATA = (1, 2)  # rancangan §4 butir 2
NGRAM_KARAKTER = (3, 5)  # rancangan §4 butir 2
KELAS_PENTING = "penipuan"  # rancangan §4 butir 3: recall kelas penipuan
LOGREG_MAX_ITER = 2000  # brief
MIN_DF = 2  # arahan orchestrator: n-gram yang hanya muncul di satu pesan tidak masuk vocabulary
AMBANG_NEAR_DUPLIKAT = 0.9  # arahan orchestrator: kosinus TF-IDF karakter, hanya dilaporkan

KRITERIA_PEMILIHAN = (
    f"F1 macro rata-rata {N_LIPATAN}-fold CV (hanya data latih) tertinggi; jika selisih terhadap "
    f"yang tertinggi <= {SELISIH_F1_SERI}, pilih recall kelas '{KELAS_PENTING}' rata-rata "
    "tertinggi di antara kandidat tersebut; jika masih sama, F1 macro lebih tinggi."
)


class KebocoranData(ErrorData):
    """Teks yang sama ditemukan di data latih dan data uji."""


@dataclass(frozen=True)
class HasilCV:
    f1_macro_mean: float
    f1_macro_std: float
    recall_penipuan_mean: float
    recall_penipuan_std: float


def bangun_tfidf_kata() -> TfidfVectorizer:
    return TfidfVectorizer(
        preprocessor=praproses,
        lowercase=False,
        analyzer="word",
        ngram_range=NGRAM_KATA,
        sublinear_tf=True,
        min_df=MIN_DF,
    )


def bangun_tfidf_karakter() -> TfidfVectorizer:
    return TfidfVectorizer(
        preprocessor=praproses,
        lowercase=False,
        analyzer="char_wb",
        ngram_range=NGRAM_KARAKTER,
        min_df=MIN_DF,
    )


def bangun_fitur() -> FeatureUnion:
    """TF-IDF kata (1-2 gram, sublinear) digabung TF-IDF karakter `char_wb` (3-5 gram).

    `praproses` dipakai sebagai `preprocessor`, sehingga pipeline menerima teks mentah.
    `min_df=2` membuang n-gram yang hanya muncul di satu pesan, sehingga vocabulary model
    tidak memuat potongan unik dari satu pesan (misalnya nama atau nomor yang lolos praproses).
    """
    return FeatureUnion(
        [(NAMA_FITUR_KATA, bangun_tfidf_kata()), (NAMA_FITUR_KARAKTER, bangun_tfidf_karakter())]
    )


def bangun_estimator(nama: str, seed: int) -> Any:
    if nama == "multinomial_nb":
        return MultinomialNB()
    if nama == "logistic_regression":
        return LogisticRegression(
            max_iter=LOGREG_MAX_ITER, class_weight="balanced", random_state=seed
        )
    if nama == "linear_svc":
        return LinearSVC(class_weight="balanced", dual="auto", random_state=seed)
    raise ValueError(f"algoritma tidak dikenal: {nama}")


def bangun_pipeline(nama: str, seed: int, terkalibrasi: bool = False) -> Pipeline:
    estimator = bangun_estimator(nama, seed)
    if terkalibrasi:
        estimator = CalibratedClassifierCV(estimator, method="sigmoid", cv=N_LIPATAN)
    return Pipeline([(NAMA_LANGKAH_FITUR, bangun_fitur()), (NAMA_LANGKAH_KLASIFIKASI, estimator)])


def pastikan_tidak_bocor(latih: list[Contoh], uji: list[Contoh]) -> None:
    """Gagal jika ada teks (setelah praproses) yang muncul di latih dan uji sekaligus."""
    irisan = {hash_teks(c.teks) for c in latih} & {hash_teks(c.teks) for c in uji}
    if irisan:
        raise KebocoranData(f"{len(irisan)} teks ada di data latih dan data uji sekaligus")


def _pastikan_cukup_data(latih: list[Contoh]) -> None:
    hitung = hitung_per_kelas(latih)
    kurang = {k: hitung[k] for k in LABEL_VALID if hitung[k] < N_LIPATAN}
    if kurang:
        raise ErrorData(
            f"data latih per kelas kurang dari {N_LIPATAN} (untuk {N_LIPATAN}-fold CV dan "
            f"kalibrasi): {kurang}"
        )


def bangun_skor() -> dict[str, Any]:
    """Skor CV: F1 macro dan recall kelas penipuan saja."""
    return {
        "f1_macro": "f1_macro",
        "recall_penipuan": make_scorer(
            recall_score, labels=[KELAS_PENTING], average="macro", zero_division=0
        ),
    }


def bandingkan_algoritma(
    teks_latih: list[str], label_latih: list[str], seed: int
) -> dict[str, HasilCV]:
    """CV 5-fold StratifiedKFold. Hanya menerima data latih: test set tidak pernah masuk."""
    pembagi = StratifiedKFold(n_splits=N_LIPATAN, shuffle=True, random_state=seed)
    hasil: dict[str, HasilCV] = {}
    for nama in ALGORITMA:
        cv = cross_validate(
            bangun_pipeline(nama, seed),
            teks_latih,
            label_latih,
            cv=pembagi,
            scoring=bangun_skor(),
            error_score="raise",
        )
        hasil[nama] = HasilCV(
            f1_macro_mean=float(np.mean(cv["test_f1_macro"])),
            f1_macro_std=float(np.std(cv["test_f1_macro"])),
            recall_penipuan_mean=float(np.mean(cv["test_recall_penipuan"])),
            recall_penipuan_std=float(np.std(cv["test_recall_penipuan"])),
        )
    return hasil


def pilih_algoritma(hasil: dict[str, HasilCV]) -> str:
    """Terapkan `KRITERIA_PEMILIHAN`."""
    terbaik = max(h.f1_macro_mean for h in hasil.values())
    kandidat = [
        nama for nama, h in hasil.items() if terbaik - h.f1_macro_mean <= SELISIH_F1_SERI + 1e-12
    ]
    return max(
        kandidat,
        key=lambda n: (hasil[n].recall_penipuan_mean, hasil[n].f1_macro_mean, -ALGORITMA.index(n)),
    )


def latih_akhir(nama: str, teks_latih: list[str], label_latih: list[str], seed: int) -> Pipeline:
    """Latih ulang `nama` di seluruh data latih, dengan kalibrasi sigmoid (cv=5)."""
    pipeline = bangun_pipeline(nama, seed, terkalibrasi=True)
    pipeline.fit(teks_latih, label_latih)
    return pipeline


def hitung_near_duplikat(
    latih: list[Contoh], uji: list[Contoh], ambang: float = AMBANG_NEAR_DUPLIKAT
) -> dict[str, Any]:
    """Diagnostik: persentase contoh uji yang mirip contoh latih (hanya dilaporkan).

    Kemiripan = kosinus TF-IDF karakter (`char_wb` 3-5 gram, dilatih hanya pada data latih)
    antara contoh uji dan contoh latih terdekatnya. Tidak mengubah pembagian.
    """
    if not uji:
        return {"ambang": ambang, "jumlah": 0, "jumlah_uji": 0, "persen": 0.0}
    vektor = bangun_tfidf_karakter()
    x_latih = vektor.fit_transform([c.teks for c in latih])
    x_uji = vektor.transform([c.teks for c in uji])
    terdekat = (x_uji @ x_latih.T).max(axis=1).toarray().ravel()
    jumlah = int((terdekat >= ambang).sum())
    return {
        "ambang": ambang,
        "jumlah": jumlah,
        "jumlah_uji": len(uji),
        "persen": 100.0 * jumlah / len(uji),
        "ukuran": (
            "kosinus TF-IDF karakter (char_wb 3-5, fit pada data latih) ke contoh latih terdekat"
        ),
    }


def _baca_metrics_lama(path: Path) -> dict[str, Any] | None:
    """`metrics.json` dari pelatihan sebelumnya; None jika belum ada atau rusak."""
    try:
        isi = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return isi if isinstance(isi, dict) else None


def _metrics_lama_gabungan(dir_tujuan: Path) -> dict[str, Any] | None:
    """Hasil `uji_terpisah` yang pernah tercatat, dari `metrics.json` di `dir_tujuan` dan, bila
    `dir_tujuan` berada di dalam sebuah folder bernama `versi`, dari semua versi saudaranya.

    Dipakai `periksa_jejak_tidak_hilang`: penghitung evaluasi set uji terpisah tidak boleh mulai
    dari 0 hanya karena versi baru ditulis ke folder yang kosong.
    """
    kandidat = [dir_tujuan / NAMA_BERKAS_METRICS]
    if dir_tujuan.parent.name == DIR_VERSI_MODEL.name and dir_tujuan.parent.is_dir():
        kandidat += sorted(dir_tujuan.parent.glob(f"*/{NAMA_BERKAS_METRICS}"))
    tercatat: dict[str, Any] = {}
    for path in kandidat:
        isi = _baca_metrics_lama(path)
        if isi and isinstance(isi.get("uji_terpisah"), dict):
            tercatat.update(isi["uji_terpisah"])
    return {"uji_terpisah": tercatat} if tercatat else None


def _simpan_bundle(bundle: dict[str, Any], path: Path) -> None:
    sementara = path.with_name(path.name + ".tmp")
    joblib.dump(bundle, sementara)
    os.replace(sementara, path)


def _tentukan_tujuan(
    versi: str, dir_model: Path | None, dir_versi_dasar: Path, tanpa_test: bool
) -> Path:
    """Folder keluaran: `dir_model` jika diberikan, selain itu `dir_versi_dasar / versi`.

    Folder yang sudah berisi `model.joblib` atau `metrics.json` tidak pernah ditimpa, baik jalur
    bawaan maupun `--keluaran-model` (versi yang sudah didaftarkan harus tetap sama dengan
    artefaknya). Dicek sebelum CV dan sebelum test set disentuh.
    """
    try:
        bawaan = dir_versi(dir_versi_dasar, versi)
    except NamaVersiTidakValid as galat:
        raise ErrorData(f"nama versi tidak valid: {versi!r} ({galat})") from galat
    tujuan = dir_model if dir_model is not None else bawaan
    if not tanpa_test and any(
        os.path.lexists(tujuan / nama) for nama in (NAMA_BERKAS_MODEL, NAMA_BERKAS_METRICS)
    ):
        raise ErrorData(
            f"versi {versi} sudah ada di {tujuan}; versi yang sudah dibuat tidak ditimpa. "
            "Pakai --versi atau --keluaran-model lain, atau hapus folder itu secara sengaja."
        )
    return tujuan


def jalankan_pelatihan(
    contoh_mentah: list[Contoh],
    *,
    dir_model: Path | None = None,
    dir_versi_dasar: Path = DIR_VERSI_MODEL,
    path_pembagian: Path,
    seed: int = SEED_DEFAULT,
    rasio_uji: float = RASIO_UJI_DEFAULT,
    versi: str | None = None,
    buat_pembagian: bool = False,
    perluas_uji: bool = False,
    tanpa_test: bool = False,
    uji_terpisah: list[SetUjiTerpisah] | None = None,
    path_jejak_uji_terpisah: Path | None = None,
) -> dict[str, Any]:
    """Seluruh alur pelatihan. Mengembalikan isi `metrics.json`.

    Keluaran ditulis ke `dir_model` bila diberikan; jika tidak, ke `dir_versi_dasar / <versi>`
    (nama versi divalidasi `POLA_NAMA_VERSI`). Folder versi yang sudah berisi model tidak
    ditimpa: versi yang sudah didaftarkan harus tetap sama dengan artefaknya.

    Dengan `tanpa_test=True` hanya CV yang dijalankan: test set tidak dievaluasi, model dan
    metrics tidak ditulis, dan `pembagian.json` tidak diubah (kecuali dibuat lewat
    `buat_pembagian`). Hasilnya berupa dict CV saja, dan `uji_terpisah` diabaikan.

    `uji_terpisah` (daftar `SetUjiTerpisah`) dievaluasi sekali setelah model akhir dilatih; hasilnya
    di `metrics["uji_terpisah"]`, penghitungnya di `path_jejak_uji_terpisah`. Tanpa daftar itu
    perilaku tidak berubah.
    """
    if tanpa_test and perluas_uji:
        raise ErrorData("--tanpa-test tidak bisa bersama --perluas-uji (test set tidak disentuh)")
    # `tulis=False`: `pembagian.json` baru ditulis setelah pemeriksaan "versi sudah ada" lolos,
    # supaya pelatihan yang ditolak karena itu tidak meninggalkan test set yang terkunci.
    siap = siapkan_pembagian(
        contoh_mentah,
        path_pembagian,
        buat=buat_pembagian,
        perluas=perluas_uji,
        rasio_uji=rasio_uji,
        seed=seed,
        tulis=False,
    )
    if siap.konflik_dengan_uji:
        warnings.warn(
            f"{siap.konflik_dengan_uji} baris baru dibuang karena labelnya berkonflik dengan "
            "contoh di test set terkunci (contoh di test set dimenangkan)",
            UserWarning,
            stacklevel=2,
        )
    latih, uji, pembagian, dedup = siap.latih, siap.uji, siap.pembagian, siap.dedup
    pastikan_tidak_bocor(latih, uji)
    _pastikan_cukup_data(latih)
    hash_dataset = ringkasan_hash([*latih, *uji])
    versi = versi or f"{datetime.now(UTC):%Y%m%d}-{hash_dataset[:8]}"
    tujuan = _tentukan_tujuan(versi, dir_model, dir_versi_dasar, tanpa_test)
    if siap.baru_dibuat:  # sesudah "versi sudah ada" lolos, sebelum pemeriksaan set uji terpisah
        simpan_pembagian(path_pembagian, siap.pembagian)
    set_terpisah = []
    jejak_lama = None
    if uji_terpisah and not tanpa_test:
        if path_jejak_uji_terpisah is None:
            raise ErrorData("uji_terpisah memerlukan path_jejak_uji_terpisah")
        # Gagal lebih awal (sebelum CV) jika set bocor ke latih atau test set utama.
        set_terpisah = siapkan_uji_terpisah(
            uji_terpisah,
            contoh_mentah=contoh_mentah,
            latih=latih,
            hash_latih_tercatat=pembagian.hash_latih,
            hash_uji_utama=pembagian.uji,
        )
        jejak_lama = muat_jejak(path_jejak_uji_terpisah)
        periksa_jejak_tidak_hilang(
            [st.spec.nama for st in set_terpisah],
            jejak_lama,
            path_jejak_uji_terpisah,
            _metrics_lama_gabungan(tujuan),
        )

    teks_latih = [c.teks for c in latih]
    label_latih = [c.label for c in latih]
    hasil_cv = bandingkan_algoritma(teks_latih, label_latih, seed)
    algoritma = pilih_algoritma(hasil_cv)
    cv_dict = {
        "n_lipatan": N_LIPATAN,
        "hanya_data_latih": True,
        "hasil": {nama: asdict(h) for nama, h in hasil_cv.items()},
    }
    if tanpa_test:
        return {
            "algoritma": algoritma,
            "kriteria_pemilihan": KRITERIA_PEMILIHAN,
            "seed": seed,
            "jumlah_data": {"latih": hitung_per_kelas(latih)},
            "cv": cv_dict,
            "catatan": "tanpa test set: tidak ada evaluasi test, model, atau metrics.json ditulis",
        }

    pipeline = latih_akhir(algoritma, teks_latih, label_latih, seed)
    metrik_test = hitung_metrik(pipeline, uji)  # satu-satunya evaluasi di test set
    near_duplikat = hitung_near_duplikat(latih, uji)
    metrik_terpisah, jejak_baru = (
        evaluasi_semua(set_terpisah, pipeline, latih, jejak_lama) if set_terpisah else ({}, None)
    )

    # Catat evaluasi dan contoh latih segera, sebelum menulis model, agar penghitung tidak hilang.
    pembagian_final = catat_evaluasi(catat_latih_baru(pembagian, latih))
    perbarui_pembagian(path_pembagian, siap.pembagian_disk, pembagian_final)
    if jejak_baru is not None:
        simpan_jejak(path_jejak_uji_terpisah, jejak_lama, jejak_baru)

    sekarang = datetime.now(UTC)
    tanggal = sekarang.isoformat(timespec="seconds")
    kelas = [str(k) for k in pipeline.classes_]
    metrics = {
        "versi": versi,
        "tanggal": tanggal,
        "algoritma": algoritma,
        "kriteria_pemilihan": KRITERIA_PEMILIHAN,
        "seed": seed,
        "seed_pembagian": pembagian_final.seed,
        "versi_kunci": pembagian_final.versi_kunci,
        "versi_praproses": VERSI_PRAPROSES,
        "rasio_uji": pembagian_final.rasio_uji,
        "rasio_uji_aktual": len(uji) / (len(uji) + len(latih)),
        "jumlah_evaluasi_test": pembagian_final.jumlah_evaluasi_test,
        "versi_python": platform.python_version(),
        "versi_sklearn": sklearn.__version__,
        "versi_numpy": np.__version__,
        "kelas": kelas,
        "jumlah_data": {"latih": hitung_per_kelas(latih), "uji": hitung_per_kelas(uji)},
        "uji_ditambahkan_run_ini": siap.uji_ditambahkan,
        "duplikat_dibuang": dedup.duplikat_dibuang,
        "konflik_dibuang": {"teks": dedup.konflik_teks, "baris": dedup.konflik_baris},
        "konflik_dengan_uji_dibuang": siap.konflik_dengan_uji,
        "cv": cv_dict,
        "test": metrik_test,
        "near_duplikat_uji": near_duplikat,
        "hash_dataset": hash_dataset,
        "hash_test_set": pembagian_final.hash_test_set,
    }
    if metrik_terpisah:  # kunci hanya ada jika konfigurasi punya uji_terpisah
        metrics["uji_terpisah"] = metrik_terpisah
    bundle = {
        "versi": versi,
        "pipeline": pipeline,
        "algoritma": algoritma,
        "kelas": kelas,
        "dilatih_pada": tanggal,
        "versi_praproses": VERSI_PRAPROSES,
        "versi_sklearn": sklearn.__version__,
        # Tambahan di luar daftar kunci brief: dipakai `evaluate.py` untuk memeriksa kebocoran.
        "hash_latih": sorted(hash_teks(c.teks) for c in latih),
        "hash_test_set": pembagian_final.hash_test_set,
    }
    tujuan.mkdir(parents=True, exist_ok=True)
    _simpan_bundle(bundle, tujuan / NAMA_BERKAS_MODEL)
    (tujuan / NAMA_BERKAS_METRICS).write_text(
        json.dumps(metrics, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return metrics


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Latih model klasifikasi pesan CekDulu.")
    tambah_argumen_data(parser)
    parser.add_argument(
        "--keluaran-model",
        type=Path,
        default=None,
        help="folder keluaran (bawaan: ml/model/versi/<versi>/)",
    )
    parser.add_argument(
        "--dir-versi",
        type=Path,
        default=DIR_VERSI_MODEL,
        help="folder induk versi (bawaan: ml/model/versi); dipakai bila tanpa --keluaran-model",
    )
    parser.add_argument("--pembagian", type=Path, default=PATH_PEMBAGIAN_DEFAULT)
    parser.add_argument("--seed", type=int, default=SEED_DEFAULT)
    parser.add_argument("--rasio-uji", type=float, default=RASIO_UJI_DEFAULT)
    parser.add_argument("--versi", default=None)
    parser.add_argument(
        "--buat-pembagian",
        action="store_true",
        help="buat pembagian.json (sekali, setelah data awal lengkap); tidak pernah menimpa",
    )
    parser.add_argument(
        "--perluas-uji",
        action="store_true",
        help="tambahkan sebagian contoh baru ke test set (hanya menambah)",
    )
    parser.add_argument(
        "--tanpa-test",
        action="store_true",
        help="eksperimen: hanya CV; test set tidak disentuh dan model tidak ditulis",
    )
    args = parser.parse_args(argv)
    try:
        contoh = muat_semua(sumber_dari_args(args))
        metrics = jalankan_pelatihan(
            contoh,
            dir_model=args.keluaran_model,
            dir_versi_dasar=args.dir_versi,
            path_pembagian=args.pembagian,
            seed=args.seed,
            rasio_uji=args.rasio_uji,
            versi=args.versi,
            buat_pembagian=args.buat_pembagian,
            perluas_uji=args.perluas_uji,
            tanpa_test=args.tanpa_test,
            uji_terpisah=uji_terpisah_dari_args(args),
            path_jejak_uji_terpisah=args.jejak_uji_terpisah,
        )
    except (ErrorData, OSError, json.JSONDecodeError) as galat:
        print(f"GAGAL: {galat}", file=sys.stderr)
        return 2
    if args.tanpa_test:
        print(json.dumps(metrics, indent=2, ensure_ascii=False))
        return 0
    lokasi = args.keluaran_model or args.dir_versi / metrics["versi"]
    print(f"Model {metrics['versi']} ({metrics['algoritma']}) disimpan di {lokasi}")
    print(f"Metrik test set: lihat {lokasi / NAMA_BERKAS_METRICS}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
