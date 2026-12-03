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

5. Set uji terpisah (kunci `uji_terpisah` di konfigurasi, jika ada): diperiksa tumpang tindihnya
   dengan latih dan test set utama (error kode 2 bila bocor), dievaluasi dengan model ini, dan
   penghitungnya naik di `uji_terpisah.json`. Hasilnya dibandingkan dengan
   `metrics.json["uji_terpisah"]` (kecuali penghitung evaluasi); beda atau berkas CSV berubah sejak
   pelatihan: kode 1. Set yang belum ada di `metrics.json` hanya dilaporkan.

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

from app.ml.model import (
    NAMA_BERKAS_METRICS,
    NAMA_BERKAS_MODEL,
    ModelKlasifikasi,
    ModelTidakDitemukan,
    ModelTidakValid,
    NamaVersiTidakValid,
    daftar_versi_disk,
    muat_bundle,
    path_berkas_versi,
)
from ml.dataset import (
    DIR_VERSI_MODEL,
    LABEL_VALID,
    PATH_JEJAK_UJI_TERPISAH_DEFAULT,
    PATH_PEMBAGIAN_DEFAULT,
    Contoh,
    ErrorData,
    SetUjiTerpisah,
    catat_evaluasi,
    hash_teks,
    muat_semua,
    perbarui_pembagian,
    siapkan_pembagian,
    sumber_dari_args,
    tambah_argumen_data,
    uji_terpisah_dari_args,
)
from ml.uji_terpisah import (
    evaluasi_semua,
    muat_jejak,
    periksa_jejak_tidak_hilang,
    siapkan_uji_terpisah,
    simpan_jejak,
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


def _sama_aman(a: Any, b: Any) -> bool:
    try:
        return _sama(a, b)
    except TypeError:  # tipe berbeda (mis. angka vs None) berarti tidak sama
        return False


def _bandingkan_terpisah(baru: dict[str, dict[str, Any]], metrics: dict[str, Any]) -> int:
    """Cetak ringkasan tiap set terpisah dan bandingkan dengan `metrics.json` (tanpa penghitung)."""
    kode = KELUAR_OK
    tersimpan = metrics.get("uji_terpisah") or {}
    for nama, hasil in baru.items():
        recall = hasil["recall_penipuan"]
        print(
            f"Set uji terpisah '{nama}' (evaluasi ke-{hasil['jumlah_evaluasi']}): "
            f"accuracy {hasil['accuracy']:.4f}; F1 macro {hasil['f1_macro']:.4f}; "
            f"recall penipuan {'n/a' if recall is None else f'{recall:.4f}'}"
        )
        lama = tersimpan.get(nama)
        if lama is None:
            print(f"  '{nama}' belum ada di metrics.json (model lebih lama): hanya dilaporkan")
            continue
        if lama.get("sha256_berkas") != hasil["sha256_berkas"]:
            print(f"GAGAL: berkas set uji terpisah '{nama}' berubah sejak model dilatih")
            kode = KELUAR_METRIK
            continue
        penghitung = ("jumlah_evaluasi", "total_evaluasi_semua_versi")
        tanpa_hitung = {k: v for k, v in hasil.items() if k not in penghitung}
        lama_tanpa_hitung = {k: v for k, v in lama.items() if k not in penghitung}
        if not _sama_aman(tanpa_hitung, lama_tanpa_hitung):
            print(f"GAGAL: metrik set uji terpisah '{nama}' berbeda dari metrics.json")
            kode = KELUAR_METRIK
        else:
            print(f"  metrik '{nama}' sama dengan metrics.json")
    return kode


def evaluasi(
    contoh_mentah: list[Contoh],
    path_model: Path,
    path_metrics: Path,
    path_pembagian: Path,
    min_f1: float | None = None,
    uji_terpisah: list[SetUjiTerpisah] | None = None,
    path_jejak_uji_terpisah: Path = PATH_JEJAK_UJI_TERPISAH_DEFAULT,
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

    set_terpisah = siapkan_uji_terpisah(
        uji_terpisah or [],
        contoh_mentah=contoh_mentah,
        latih=siap.latih,
        hash_latih_tercatat=pembagian.hash_latih,
        hash_uji_utama=pembagian.uji,
    )
    jejak_lama = muat_jejak(path_jejak_uji_terpisah) if set_terpisah else None
    if jejak_lama is not None:
        periksa_jejak_tidak_hilang(
            [st.spec.nama for st in set_terpisah], jejak_lama, path_jejak_uji_terpisah, metrics
        )

    baru = hitung_metrik(model.pipeline, uji)
    metrik_terpisah, jejak_baru = {}, None
    if set_terpisah:
        # Near-duplikat dihitung terhadap data yang benar-benar dipakai model ini.
        dipakai = set(hash_latih)
        latih_model = [c for c in siap.latih if hash_teks(c.teks) in dipakai]
        metrik_terpisah, jejak_baru = evaluasi_semua(
            set_terpisah, model.pipeline, latih_model, jejak_lama
        )
    pembagian_baru = catat_evaluasi(siap.pembagian_disk)
    perbarui_pembagian(path_pembagian, siap.pembagian_disk, pembagian_baru)
    if jejak_baru is not None:
        simpan_jejak(path_jejak_uji_terpisah, jejak_lama, jejak_baru)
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
    if metrik_terpisah and _bandingkan_terpisah(metrik_terpisah, metrics) != KELUAR_OK:
        kode = KELUAR_METRIK
    return kode


def tentukan_path(
    versi: str | None, model: Path | None, metrics: Path | None, dasar: Path = DIR_VERSI_MODEL
) -> tuple[Path, Path]:
    """(path model, path metrics) dari `--versi`, `--model`, dan `--metrics`.

    Urutan: `--model`/`--metrics` yang diberikan menang; sisanya dari folder `--versi`; tanpa
    `--versi`, versi terbaru di `dasar`. `--model` saja berarti `metrics.json` di sebelahnya.
    """
    if model is not None:
        return model, metrics or model.parent / NAMA_BERKAS_METRICS
    if versi is None:
        ada = daftar_versi_disk(dasar)
        if not ada:
            raise ErrorData(f"tidak ada versi model di {dasar}; jalankan `python -m ml.train`")
        versi = ada[0]
    try:
        path_model = path_berkas_versi(dasar, versi, NAMA_BERKAS_MODEL)
        return path_model, metrics or path_berkas_versi(dasar, versi, NAMA_BERKAS_METRICS)
    except NamaVersiTidakValid as galat:
        raise ErrorData(f"nama versi tidak valid: {versi!r} ({galat})") from galat


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluasi ulang model pada test set terkunci.")
    tambah_argumen_data(parser)
    parser.add_argument(
        "--versi", default=None, help="nama versi di ml/model/versi/ (bawaan: yang terbaru)"
    )
    parser.add_argument(
        "--model", type=Path, default=None, help="path model.joblib (menimpa --versi)"
    )
    parser.add_argument("--metrics", type=Path, default=None, help="path metrics.json")
    parser.add_argument(
        "--dir-versi", type=Path, default=DIR_VERSI_MODEL, help="folder induk versi untuk --versi"
    )
    parser.add_argument("--pembagian", type=Path, default=PATH_PEMBAGIAN_DEFAULT)
    parser.add_argument("--min-f1", type=float, default=None, help="ambang F1 macro (opsional)")
    args = parser.parse_args(argv)
    try:
        path_model, path_metrics = tentukan_path(
            args.versi, args.model, args.metrics, args.dir_versi
        )
        contoh = muat_semua(sumber_dari_args(args))
        return evaluasi(
            contoh,
            path_model,
            path_metrics,
            args.pembagian,
            args.min_f1,
            uji_terpisah_dari_args(args),
            args.jejak_uji_terpisah,
        )
    except (ErrorData, ModelTidakDitemukan, ModelTidakValid, OSError, json.JSONDecodeError) as g:
        print(f"GAGAL: {g}", file=sys.stderr)
        return KELUAR_DATA


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
