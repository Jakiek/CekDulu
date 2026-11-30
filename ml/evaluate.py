"""Evaluasi ulang model pada test set terkunci dan bandingkan dengan `metrics.json`.

Pemeriksaan, berurutan:
1. Test set dibentuk ulang dari data dan `pembagian.json` (baris yang berkonflik label dengan
   test set dibuang lebih dulu; test set menang). Hash test set harus cocok dengan
   `pembagian.json`, `metrics.json`, dan bundle model; jika tidak (misalnya test set diperluas
   sejak model dilatih), keluar dengan kode 2. Versi praproses yang berbeda juga kode 2.
2. Tidak ada teks test set yang termasuk data latih model (daftar hash latih ada di bundle).
3. Metrik dihitung ulang dan harus sama dengan `metrics.json` (kode 1 jika berbeda). Setiap
   evaluasi menaikkan `jumlah_evaluasi_test` di `pembagian.json`.
4. `--min-f1` (opsional): kode 1 jika F1 macro di bawah ambang. Tanpa ambang secara default,
   karena target metrik belum ditetapkan (rancangan §4 dan §13).

Kode keluar: 0 sukses, 1 metrik tidak cocok atau di bawah ambang, 2 masalah data atau berkas.
"""

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    precision_recall_fscore_support,
)

from app.ml.model import ModelKlasifikasi, ModelTidakDitemukan, ModelTidakValid, muat_bundle
from ml.dataset import (
    DIR_MODEL,
    LABEL_VALID,
    PATH_PEMBAGIAN_DEFAULT,
    Contoh,
    ErrorData,
    catat_evaluasi,
    hash_teks,
    muat_semua,
    perbarui_pembagian,
    siapkan_pembagian,
    sumber_dari_args,
    tambah_argumen_data,
)

KELUAR_OK = 0
KELUAR_METRIK = 1
KELUAR_DATA = 2

TOLERANSI_MUTLAK = 1e-9


def hitung_metrik(pipeline: Any, uji: list[Contoh]) -> dict[str, Any]:
    """Metrik pada `uji`: accuracy, F1 macro, presisi/recall/F1 per kelas, confusion matrix."""
    y_benar = [c.label for c in uji]
    y_duga = list(pipeline.predict([c.teks for c in uji]))
    kelas = list(LABEL_VALID)
    presisi, recall, f1, dukungan = precision_recall_fscore_support(
        y_benar, y_duga, labels=kelas, zero_division=0
    )
    return {
        "accuracy": float(accuracy_score(y_benar, y_duga)),
        "f1_macro": float(
            f1_score(y_benar, y_duga, labels=kelas, average="macro", zero_division=0)
        ),
        "per_kelas": {
            k: {
                "presisi": float(presisi[i]),
                "recall": float(recall[i]),
                "f1": float(f1[i]),
                "dukungan": int(dukungan[i]),
            }
            for i, k in enumerate(kelas)
        },
        "confusion_matrix": {
            "urutan_label": kelas,
            "baris": "label benar",
            "kolom": "label prediksi",
            "matriks": confusion_matrix(y_benar, y_duga, labels=kelas).tolist(),
        },
    }


def _sama(a: Any, b: Any) -> bool:
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_sama(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_sama(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, float) or isinstance(b, float):
        return math.isclose(a, b, rel_tol=0.0, abs_tol=TOLERANSI_MUTLAK)
    return a == b


def evaluasi(
    contoh_mentah: list[Contoh],
    path_model: Path,
    path_metrics: Path,
    path_pembagian: Path,
    min_f1: float | None = None,
) -> int:
    """Jalankan semua pemeriksaan; kembalikan kode keluar."""
    siap = siapkan_pembagian(contoh_mentah, path_pembagian)
    pembagian, uji = siap.pembagian, siap.uji
    if siap.konflik_dengan_uji:
        print(f"PERINGATAN: {siap.konflik_dengan_uji} baris konflik label dengan test set dibuang")

    bundle = muat_bundle(path_model)
    model = ModelKlasifikasi(bundle)
    metrics = json.loads(Path(path_metrics).read_text(encoding="utf-8"))

    if metrics.get("versi_kunci") != pembagian.versi_kunci:
        print(
            "GAGAL: test set diperluas sejak model dilatih "
            f"(versi_kunci {metrics.get('versi_kunci')} -> {pembagian.versi_kunci}); "
            "latih ulang model dengan pembagian yang sekarang"
        )
        return KELUAR_DATA
    if not (
        metrics.get("hash_test_set") == pembagian.hash_test_set
        and bundle.get("hash_test_set") == pembagian.hash_test_set
    ):
        print("GAGAL: hash test set di metrics.json atau model tidak cocok dengan pembagian.json")
        return KELUAR_DATA
    hash_latih = bundle.get("hash_latih")
    if hash_latih is None:
        print("GAGAL: bundle model tidak memuat hash_latih, kebocoran tidak bisa diperiksa")
        return KELUAR_DATA
    bocor = set(hash_latih) & {hash_teks(c.teks) for c in uji}
    if bocor:
        print(f"GAGAL: {len(bocor)} contoh test set ada di data latih model (kebocoran data)")
        return KELUAR_DATA

    baru = hitung_metrik(model.pipeline, uji)
    pembagian_baru = catat_evaluasi(siap.pembagian_disk)
    perbarui_pembagian(path_pembagian, siap.pembagian_disk, pembagian_baru)
    print(f"Evaluasi test set ke-{pembagian_baru.jumlah_evaluasi_test}")
    kode = KELUAR_OK
    if not _sama(baru, metrics.get("test")):
        print("GAGAL: metrik hasil hitung ulang berbeda dari metrics.json")
        kode = KELUAR_METRIK
    else:
        print("Metrik hitung ulang sama dengan metrics.json")
    print(f"F1 macro test set: {baru['f1_macro']:.4f}; accuracy: {baru['accuracy']:.4f}")
    if min_f1 is not None and baru["f1_macro"] < min_f1:
        print(f"GAGAL: F1 macro {baru['f1_macro']:.4f} di bawah ambang {min_f1}")
        kode = KELUAR_METRIK
    return kode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluasi ulang model pada test set terkunci.")
    tambah_argumen_data(parser)
    parser.add_argument("--model", type=Path, default=DIR_MODEL / "model.joblib")
    parser.add_argument("--metrics", type=Path, default=DIR_MODEL / "metrics.json")
    parser.add_argument("--pembagian", type=Path, default=PATH_PEMBAGIAN_DEFAULT)
    parser.add_argument("--min-f1", type=float, default=None, help="ambang F1 macro (opsional)")
    args = parser.parse_args(argv)
    try:
        contoh = muat_semua(sumber_dari_args(args))
        return evaluasi(contoh, args.model, args.metrics, args.pembagian, args.min_f1)
    except (ErrorData, ModelTidakDitemukan, ModelTidakValid, OSError, json.JSONDecodeError) as g:
        print(f"GAGAL: {g}", file=sys.stderr)
        return KELUAR_DATA


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
