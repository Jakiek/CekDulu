"""Model klasifikasi pesan saat runtime: muat, prediksi, dan penjelasan (rancangan §4).

Berkas `model.joblib` adalah bundle `dict` dengan kunci wajib `versi`, `pipeline`,
`algoritma`, `kelas`, `dilatih_pada`, dan `versi_praproses`. Kunci lain (misalnya `hash_latih`,
`versi_sklearn`) boleh ada dan disimpan apa adanya di `ModelKlasifikasi.bundle`.

Jika `versi_praproses` di bundle berbeda dari `VERSI_PRAPROSES` kode yang berjalan, model
ditolak (`ModelTidakValid`, "versi praproses berubah"). Jika `versi_sklearn` berbeda dari yang
terpasang, hanya muncul peringatan.

Struktur pipeline (dibangun oleh `ml/train.py`):
`fitur` (FeatureUnion: `kata` lalu `karakter`) lalu `klasifikasi` (biasanya
`CalibratedClassifierCV`).

Keamanan: `joblib.load` membuka pickle, yang dapat menjalankan kode. Muat hanya berkas model
yang dihasilkan sendiri oleh `ml/train.py`, jangan berkas dari sumber yang tidak dipercaya.
"""

import warnings
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import sklearn

from app.ml.praproses import VERSI_PRAPROSES, tampilkan_token

NAMA_LANGKAH_FITUR = "fitur"
NAMA_LANGKAH_KLASIFIKASI = "klasifikasi"
NAMA_FITUR_KATA = "kata"
NAMA_FITUR_KARAKTER = "karakter"

KUNCI_BUNDLE_WAJIB = (
    "versi",
    "pipeline",
    "algoritma",
    "kelas",
    "dilatih_pada",
    "versi_praproses",
)


class ModelTidakDitemukan(FileNotFoundError):
    """Berkas model tidak ada."""


class ModelTidakValid(ValueError):
    """Berkas ada tetapi isinya bukan bundle model yang dikenali."""


@dataclass(frozen=True)
class Prediksi:
    label: str
    keyakinan: float
    probabilitas: dict[str, float]


def _estimator_dasar(terkalibrasi: Any) -> Any:
    """Estimator dasar dari satu `_CalibratedClassifier` (nama atribut berubah di sklearn 1.2)."""
    dasar = getattr(terkalibrasi, "estimator", None)
    return dasar if dasar is not None else terkalibrasi.base_estimator


def _bobot_kelas(estimator: Any, indeks_kelas: int, jumlah_kelas: int) -> np.ndarray:
    """Vektor bobot fitur untuk satu kelas.

    - Terkalibrasi: rata-rata bobot estimator dasar di `calibrated_classifiers_`.
    - Linear (`coef_`): baris `coef_` kelas tersebut.
    - Naive Bayes (`feature_log_prob_`): selisih log-probabilitas kelas itu terhadap rata-rata
      kelas lain.
    """
    if hasattr(estimator, "calibrated_classifiers_"):
        daftar = [
            _bobot_kelas(_estimator_dasar(c), indeks_kelas, jumlah_kelas)
            for c in estimator.calibrated_classifiers_
        ]
        return np.mean(daftar, axis=0)
    if hasattr(estimator, "coef_"):
        koef = np.asarray(estimator.coef_)
        if koef.shape[0] != jumlah_kelas:
            raise TypeError("bentuk coef_ tidak sesuai dengan jumlah kelas")
        return koef[indeks_kelas]
    if hasattr(estimator, "feature_log_prob_"):
        logprob = np.asarray(estimator.feature_log_prob_)
        lain = np.delete(logprob, indeks_kelas, axis=0)
        return logprob[indeks_kelas] - lain.mean(axis=0)
    raise TypeError(f"penjelasan tidak didukung untuk {type(estimator).__name__}")


class ModelKlasifikasi:
    """Pembungkus bundle model: prediksi dan penjelasan kata pemicu."""

    def __init__(self, bundle: Mapping[str, Any]) -> None:
        kurang = [k for k in KUNCI_BUNDLE_WAJIB if k not in bundle]
        if kurang:
            raise ModelTidakValid(f"bundle model tidak memuat kunci: {', '.join(kurang)}")
        if bundle["versi_praproses"] != VERSI_PRAPROSES:
            raise ModelTidakValid(
                f"versi praproses berubah: model dilatih dengan versi {bundle['versi_praproses']}, "
                f"kode sekarang versi {VERSI_PRAPROSES}; latih ulang model"
            )
        versi_sklearn = bundle.get("versi_sklearn")
        if versi_sklearn is not None and versi_sklearn != sklearn.__version__:
            warnings.warn(
                f"model dilatih dengan scikit-learn {versi_sklearn}, yang terpasang "
                f"{sklearn.__version__}; hasil bisa berbeda atau model gagal dimuat",
                UserWarning,
                stacklevel=2,
            )
        pipeline = bundle["pipeline"]
        langkah = getattr(pipeline, "named_steps", {})
        if NAMA_LANGKAH_FITUR not in langkah or NAMA_LANGKAH_KLASIFIKASI not in langkah:
            raise ModelTidakValid("pipeline tidak memiliki langkah 'fitur' dan 'klasifikasi'")
        if not hasattr(pipeline, "predict_proba"):
            raise ModelTidakValid("pipeline tidak mendukung predict_proba")
        if list(bundle["kelas"]) != list(pipeline.classes_):
            raise ModelTidakValid("urutan kelas di bundle berbeda dari pipeline")
        self.bundle: dict[str, Any] = dict(bundle)
        self._pipeline = pipeline
        self.versi: str = bundle["versi"]
        self.algoritma: str = bundle["algoritma"]
        self.kelas: list[str] = list(bundle["kelas"])
        self.dilatih_pada: str = bundle["dilatih_pada"]

    @property
    def pipeline(self) -> Any:
        return self._pipeline

    def prediksi(self, teks: str) -> Prediksi:
        """Kelas dengan probabilitas tertinggi, beserta probabilitas semua kelas."""
        proba = self._pipeline.predict_proba([teks])[0]
        probabilitas = {k: float(p) for k, p in zip(self.kelas, proba, strict=True)}
        indeks = int(np.argmax(proba))
        return Prediksi(
            label=self.kelas[indeks],
            keyakinan=float(proba[indeks]),
            probabilitas=probabilitas,
        )

    def jelaskan(self, teks: str, k: int = 5) -> list[tuple[str, float]]:
        """Maksimal `k` token kata dengan kontribusi positif terbesar ke kelas terprediksi.

        Kontribusi = bobot kelas x nilai TF-IDF kata pada teks ini. Hanya blok fitur kata
        (1-2 gram) yang dipakai, bukan n-gram karakter. Token pengganti ditampilkan sebagai
        "tautan", "angka", "nomor telepon". Daftar diurutkan dari kontribusi terbesar.
        """
        if k < 1:
            return []
        fitur = self._pipeline.named_steps[NAMA_LANGKAH_FITUR]
        klasifikasi = self._pipeline.named_steps[NAMA_LANGKAH_KLASIFIKASI]

        offset = 0
        vektor_kata = None
        for nama, transformer in fitur.transformer_list:
            if nama == NAMA_FITUR_KATA:
                vektor_kata = transformer
                break
            offset += len(transformer.vocabulary_)
        if vektor_kata is None:
            raise ModelTidakValid("pipeline tidak memiliki blok fitur 'kata'")

        indeks_kelas = self.kelas.index(self.prediksi(teks).label)
        bobot = _bobot_kelas(klasifikasi, indeks_kelas, len(self.kelas))
        jumlah_kata = len(vektor_kata.vocabulary_)
        bobot_kata = bobot[offset : offset + jumlah_kata]

        x = vektor_kata.transform([teks]).tocsr()
        nama_fitur = vektor_kata.get_feature_names_out()
        kontribusi = [
            (tampilkan_token(str(nama_fitur[i])), float(bobot_kata[i] * nilai))
            for i, nilai in zip(x.indices, x.data, strict=True)
        ]
        positif = [(token, nilai) for token, nilai in kontribusi if nilai > 0]
        positif.sort(key=lambda pasangan: (-pasangan[1], pasangan[0]))
        return positif[:k]


def muat_bundle(path: str | Path) -> dict[str, Any]:
    """Muat bundle mentah dari `path` dan pastikan berupa dict."""
    path = Path(path)
    if not path.is_file():
        raise ModelTidakDitemukan(
            f"berkas model tidak ditemukan: {path}. Jalankan `python -m ml.train` dahulu."
        )
    try:
        bundle = joblib.load(path)
    except Exception as galat:
        raise ModelTidakValid(f"berkas model tidak bisa dibaca: {path}") from galat
    if not isinstance(bundle, dict):
        raise ModelTidakValid(f"isi berkas model bukan bundle (dict): {path}")
    return bundle


def muat_model(path: str | Path) -> ModelKlasifikasi:
    """Muat `model.joblib` menjadi `ModelKlasifikasi`."""
    return ModelKlasifikasi(muat_bundle(path))
