"""Test model runtime: muat, prediksi, dan penjelasan kata pemicu."""

import re
import warnings
from pathlib import Path

import joblib
import pytest
import sklearn
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, Pipeline
from sklearn.tree import DecisionTreeClassifier

from app.ml.model import (
    ModelKlasifikasi,
    ModelTidakDitemukan,
    ModelTidakValid,
    muat_model,
)
from app.ml.praproses import VERSI_PRAPROSES, praproses, tampilkan_token
from ml import dataset, train
from tests.ml.conftest import NORMAL, PENIPUAN, PROMO, baris_sintetis

KELAS = list(dataset.LABEL_VALID)
CONTOH_TEKS = [
    PENIPUAN[0],
    PENIPUAN[1],
    NORMAL[2],
    PROMO[5],
    "klik http://x.example/a atau hubungi 08120000111, transfer Rp50.000 sekarang",
    "",
    "kata yang belum pernah terlihat sama sekali xyzzy",
]


def bundle_dari(pipeline, algoritma: str = "uji") -> dict:
    return {
        "versi": "uji",
        "pipeline": pipeline,
        "algoritma": algoritma,
        "kelas": [str(k) for k in pipeline.classes_],
        "dilatih_pada": "2026-01-01T00:00:00+00:00",
        "versi_praproses": VERSI_PRAPROSES,
    }


@pytest.fixture(scope="module")
def data_latih() -> tuple[list[str], list[str]]:
    data = dataset.hapus_duplikat([dataset.Contoh(t, k) for t, k in baris_sintetis()]).contoh
    return [c.teks for c in data], [c.label for c in data]


@pytest.fixture(scope="module", params=train.ALGORITMA)
def model(request, data_latih) -> ModelKlasifikasi:
    teks, label = data_latih
    pipeline = train.latih_akhir(request.param, teks, label, seed=42)
    return ModelKlasifikasi(bundle_dari(pipeline, request.param))


def kata_dalam(teks: str) -> set[str]:
    """Kata yang boleh muncul di penjelasan: kata teks (setelah praproses) dan nama tampilan."""
    hasil: set[str] = set()
    for kata in re.findall(r"\w\w+", praproses(teks)):
        hasil.update(tampilkan_token(kata).split())
    return hasil


# --- muat_model -------------------------------------------------------------------------


def test_muat_model_dari_hasil_pelatihan(pelatihan):
    model = muat_model(pelatihan["model"])
    assert model.versi == pelatihan["metrics_isi"]["versi"]
    assert model.algoritma == pelatihan["metrics_isi"]["algoritma"]
    assert model.kelas == KELAS
    assert "hash_latih" in model.bundle


def test_model_tidak_ada_error_jelas(tmp_path):
    with pytest.raises(ModelTidakDitemukan, match="ml.train"):
        muat_model(tmp_path / "tidak_ada.joblib")


def test_berkas_bukan_model_error(tmp_path):
    rusak = tmp_path / "rusak.joblib"
    rusak.write_bytes(b"bukan joblib")
    with pytest.raises(ModelTidakValid, match="tidak bisa dibaca"):
        muat_model(rusak)
    daftar = tmp_path / "daftar.joblib"
    joblib.dump([1, 2, 3], daftar)
    with pytest.raises(ModelTidakValid, match="bukan bundle"):
        muat_model(daftar)


def test_bundle_tidak_lengkap_error(pelatihan):
    bundle = joblib.load(pelatihan["model"])
    for kunci in ["versi", "pipeline", "algoritma", "kelas", "dilatih_pada", "versi_praproses"]:
        sisa = {k: v for k, v in bundle.items() if k != kunci}
        with pytest.raises(ModelTidakValid, match=kunci):
            ModelKlasifikasi(sisa)


def test_bundle_kelas_tidak_cocok_error(pelatihan):
    bundle = joblib.load(pelatihan["model"])
    with pytest.raises(ModelTidakValid, match="urutan kelas"):
        ModelKlasifikasi({**bundle, "kelas": list(reversed(bundle["kelas"]))})


def test_bundle_pipeline_salah_bentuk_error(pelatihan, data_latih):
    bundle = joblib.load(pelatihan["model"])
    with pytest.raises(ModelTidakValid, match="langkah"):
        ModelKlasifikasi({**bundle, "pipeline": object()})
    teks, label = data_latih
    tanpa_proba = train.bangun_pipeline("linear_svc", 42).fit(teks, label)
    with pytest.raises(ModelTidakValid, match="predict_proba"):
        ModelKlasifikasi(bundle_dari(tanpa_proba))


# --- prediksi ---------------------------------------------------------------------------


@pytest.mark.parametrize("teks", CONTOH_TEKS)
def test_prediksi_probabilitas_dan_label(model, teks):
    hasil = model.prediksi(teks)
    assert hasil.label in KELAS
    assert list(hasil.probabilitas) == KELAS
    assert sum(hasil.probabilitas.values()) == pytest.approx(1.0)
    assert all(0.0 <= p <= 1.0 for p in hasil.probabilitas.values())
    assert hasil.keyakinan == max(hasil.probabilitas.values())
    assert hasil.probabilitas[hasil.label] == hasil.keyakinan


# --- jelaskan ---------------------------------------------------------------------------


@pytest.mark.parametrize("teks", CONTOH_TEKS)
@pytest.mark.parametrize("k", [1, 3, 5, 100])
def test_jelaskan_hanya_token_kata_dari_teks(model, teks, k):
    hasil = model.jelaskan(teks, k=k)
    assert len(hasil) <= k
    boleh = kata_dalam(teks)
    for token, kontribusi in hasil:
        assert kontribusi > 0
        # Setiap kata penyusun token (1-2 gram) berasal dari teks atau label pengganti;
        # n-gram karakter (mis. "lik") tidak akan lolos pemeriksaan ini.
        assert 1 <= len(token.split()) <= 3
        assert set(token.split()) <= boleh
    nilai = [v for _, v in hasil]
    assert nilai == sorted(nilai, reverse=True)
    assert len({t for t, _ in hasil}) == len(hasil)


def test_jelaskan_teks_latih_menghasilkan_token(model):
    for teks in (PENIPUAN[4], NORMAL[6], PROMO[10]):
        assert len(model.jelaskan(teks)) >= 1


def test_jelaskan_default_lima_dan_k_nol(model):
    assert len(model.jelaskan(PENIPUAN[0])) <= 5
    assert model.jelaskan(PENIPUAN[0], k=0) == []
    assert model.jelaskan("", k=5) == []


def test_jelaskan_menampilkan_nama_pengganti(model):
    teks = "klik http://x.example/a atau hubungi 08120000111, transfer Rp50.000 sekarang"
    mentah = {"urltoken", "numtoken", "phonetoken"}
    for token, _ in model.jelaskan(teks, k=100):
        assert not mentah & set(token.split())


def test_jelaskan_estimator_tanpa_kalibrasi(data_latih):
    teks, label = data_latih
    pipeline = train.bangun_pipeline("logistic_regression", 42).fit(teks, label)
    hasil = ModelKlasifikasi(bundle_dari(pipeline)).jelaskan(PENIPUAN[0])
    assert 1 <= len(hasil) <= 5


def test_jelaskan_estimator_tidak_didukung(data_latih):
    teks, label = data_latih
    pipeline = Pipeline(
        [("fitur", train.bangun_fitur()), ("klasifikasi", DecisionTreeClassifier(random_state=0))]
    ).fit(teks, label)
    with pytest.raises(TypeError, match="tidak didukung"):
        ModelKlasifikasi(bundle_dari(pipeline)).jelaskan(PENIPUAN[0])


def test_jelaskan_tanpa_blok_kata_error(data_latih):
    teks, label = data_latih
    fitur = FeatureUnion([("karakter", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5)))])
    pipeline = Pipeline([("fitur", fitur), ("klasifikasi", LogisticRegression())]).fit(teks, label)
    with pytest.raises(ModelTidakValid, match="blok fitur 'kata'"):
        ModelKlasifikasi(bundle_dari(pipeline)).jelaskan(PENIPUAN[0])


def test_model_dimuat_dari_path_bisa_memprediksi(pelatihan: dict):
    model = muat_model(Path(pelatihan["model"]))
    hasil = model.prediksi(PENIPUAN[0])
    assert hasil.label in KELAS


def test_versi_praproses_berbeda_ditolak_dengan_pesan_tepat(pelatihan):
    bundle = joblib.load(pelatihan["model"])
    with pytest.raises(ModelTidakValid, match="versi praproses berubah"):
        ModelKlasifikasi({**bundle, "versi_praproses": VERSI_PRAPROSES + 1})


def test_versi_sklearn_berbeda_hanya_peringatan(pelatihan):
    bundle = joblib.load(pelatihan["model"])
    with pytest.warns(UserWarning, match="scikit-learn 0.0.1"):
        model = ModelKlasifikasi({**bundle, "versi_sklearn": "0.0.1"})
    assert model.prediksi(PENIPUAN[0]).label in KELAS  # tetap bisa dipakai
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        ModelKlasifikasi({**bundle, "versi_sklearn": sklearn.__version__})  # sama: tanpa peringatan
        ModelKlasifikasi({k: v for k, v in bundle.items() if k != "versi_sklearn"})
