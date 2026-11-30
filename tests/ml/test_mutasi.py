"""Test yang menjaga pipeline dari kesalahan diam-diam (hasil review `peninjau`).

Setiap test di sini ditulis agar GAGAL bila salah satu dari enam mutasi berikut dimasukkan:
1. model akhir dilatih pada latih+uji (kebocoran);
2. `jelaskan` memakai kelas indeks 0, bukan kelas terprediksi;
3. `jelaskan` memakai blok karakter, bukan blok kata;
4. recall CV dihitung untuk kelas lain (misalnya promo), bukan penipuan;
5. F1 weighted menggantikan F1 macro;
6. label per kelas tertukar di `hitung_metrik`.
Nilai yang dicek dihitung tangan dari data kecil, bukan dari keluaran kode yang diuji.
"""

import numpy as np
import pytest
from sklearn.base import BaseEstimator, ClassifierMixin
from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import get_scorer
from sklearn.naive_bayes import MultinomialNB
from sklearn.pipeline import FeatureUnion, Pipeline

from app.ml.model import ModelKlasifikasi
from app.ml.praproses import VERSI_PRAPROSES, praproses
from ml import dataset, evaluate, train
from ml.dataset import Contoh
from tests.ml.conftest import baris_sintetis

KELAS = list(dataset.LABEL_VALID)


# --- (1) model akhir hanya dilatih pada data latih; test set dievaluasi sekali -------------


def test_model_akhir_dilatih_persis_pada_data_latih_dan_uji_dievaluasi_sekali(
    tmp_path, monkeypatch
):
    mentah = [Contoh(t, k) for t, k in baris_sintetis()]
    akhir: list[tuple[list[str], list[str]]] = []
    asli_fit = Pipeline.fit

    def pengintai_fit(self, X, y=None, **kwargs):  # noqa: N803
        if isinstance(self.steps[-1][1], CalibratedClassifierCV):
            akhir.append((list(X), list(y)))
        return asli_fit(self, X, y, **kwargs)

    evaluasi: list[list[str]] = []
    asli_metrik = train.hitung_metrik

    def pengintai_metrik(pipeline, uji):
        evaluasi.append([c.teks for c in uji])
        return asli_metrik(pipeline, uji)

    monkeypatch.setattr(Pipeline, "fit", pengintai_fit)
    monkeypatch.setattr(train, "hitung_metrik", pengintai_metrik)
    path = tmp_path / "pembagian.json"
    train.jalankan_pelatihan(
        mentah, dir_model=tmp_path / "m", path_pembagian=path, buat_pembagian=True
    )

    pembagian = dataset.muat_pembagian(path)
    assert len(akhir) == 1  # satu kali fit model akhir
    teks_fit, label_fit = akhir[0]
    hash_fit = [dataset.hash_teks(t) for t in teks_fit]
    # Persis data latih: tidak ada hash uji, tidak ada yang hilang, tidak ada duplikat.
    assert set(hash_fit).isdisjoint(pembagian.uji)
    assert sorted(hash_fit) == sorted(pembagian.hash_latih)
    assert len(hash_fit) == len(set(hash_fit))
    peta_label = {dataset.hash_teks(c.teks): c.label for c in dataset.hapus_duplikat(mentah).contoh}
    assert label_fit == [peta_label[h] for h in hash_fit]
    # Test set dievaluasi tepat sekali, dan yang dievaluasi persis test set terkunci.
    assert len(evaluasi) == 1
    assert sorted(dataset.hash_teks(t) for t in evaluasi[0]) == sorted(pembagian.uji)


# --- (2) dan (3) `jelaskan` dengan koefisien buatan tangan --------------------------------

KORPUS = [
    "hadiah transfer segera",
    "rapat besok pagi",
    "diskon murah hari ini",
    "hadiah transfer rapat",
]
QUERY = "hadiah transfer rapat"


def _union(urutan: tuple[str, ...]) -> FeatureUnion:
    pembuat = {
        "kata": lambda: TfidfVectorizer(
            preprocessor=praproses, lowercase=False, ngram_range=(1, 2), sublinear_tf=True
        ),
        "karakter": lambda: TfidfVectorizer(
            preprocessor=praproses, lowercase=False, analyzer="char_wb", ngram_range=(3, 5)
        ),
    }
    return FeatureUnion([(nama, pembuat[nama]()) for nama in urutan]).fit(KORPUS)


def _indeks_fitur(union: FeatureUnion) -> dict[str, int]:
    """Peta nama fitur (berawalan nama blok) ke kolom di matriks gabungan."""
    return {nama: i for i, nama in enumerate(union.get_feature_names_out())}


def _bobot_buatan(union: FeatureUnion) -> np.ndarray:
    """Koefisien 3 kelas x semua fitur, nilai dipilih agar salah kelas atau blok terlihat."""
    idx = _indeks_fitur(union)
    w = np.zeros((3, len(idx)))
    for nama, i in idx.items():
        if nama.startswith("karakter__"):
            w[1, i] = 50.0  # penipuan: semua fitur karakter sangat positif (umpan blok karakter)
            w[0, i] = 40.0  # normal juga, agar salah kelas dan salah blok sama-sama kentara
    w[1, idx["kata__hadiah"]] = 3.0
    w[1, idx["kata__transfer"]] = 1.0
    w[1, idx["kata__rapat"]] = -2.0
    w[0, idx["kata__hadiah"]] = 9.0  # kelas 0: jawaban salah bila `jelaskan` memakai indeks 0
    w[0, idx["kata__rapat"]] = 7.0
    w[2, idx["kata__transfer"]] = 5.0
    return w


def _nilai_tfidf(union: FeatureUnion, token: str) -> float:
    vektor = dict(union.transformer_list)["kata"]
    kolom = vektor.vocabulary_[token]
    return float(vektor.transform([QUERY])[0, kolom])


@pytest.mark.parametrize("urutan", [("kata", "karakter"), ("karakter", "kata")])
def test_jelaskan_nilai_tangan_kelas_dan_blok_benar(urutan):
    union = _union(urutan)
    w = _bobot_buatan(union)
    klf = LogisticRegression()
    klf.classes_ = np.array(KELAS)
    klf.coef_ = w
    klf.intercept_ = np.zeros(3)
    klf.n_features_in_ = w.shape[1]
    pipeline = Pipeline([("fitur", union), ("klasifikasi", klf)])
    model = ModelKlasifikasi(_bundle(pipeline))

    assert model.prediksi(QUERY).label == "penipuan"  # kelas terprediksi = indeks 1
    hasil = model.jelaskan(QUERY, k=5)

    v_hadiah, v_transfer = _nilai_tfidf(union, "hadiah"), _nilai_tfidf(union, "transfer")
    # Hanya kata dengan kontribusi positif untuk PENIPUAN: hadiah (3 x v) dan transfer (1 x v).
    # "rapat" negatif; bigram berkoefisien 0; fitur karakter (nilai 50) tidak boleh muncul.
    assert [t for t, _ in hasil] == ["hadiah", "transfer"]
    assert hasil[0][1] == pytest.approx(3.0 * v_hadiah)
    assert hasil[1][1] == pytest.approx(1.0 * v_transfer)
    assert v_hadiah > 0 and v_transfer > 0
    # k membatasi jumlah, urutan tetap dari kontribusi terbesar.
    assert [t for t, _ in model.jelaskan(QUERY, k=1)] == ["hadiah"]


def test_jelaskan_ensemble_terkalibrasi_merata_ratakan_koefisien():
    union = _union(("kata", "karakter"))
    w1, w2 = _bobot_buatan(union), _bobot_buatan(union)
    idx = _indeks_fitur(union)
    w1[1, idx["kata__hadiah"]] = 2.0
    w2[1, idx["kata__hadiah"]] = 4.0  # rata-rata 3,0

    def lr(w):
        e = LogisticRegression()
        e.classes_ = np.array(KELAS)
        e.coef_ = w
        e.intercept_ = np.zeros(3)
        return e

    class Terkalibrasi(ClassifierMixin, BaseEstimator):
        """Tiruan `CalibratedClassifierCV` yang sudah terlatih: ensemble 2 estimator dasar."""

        classes_ = np.array(KELAS)

        def __init__(self):
            self.calibrated_classifiers_ = [
                type("K", (), {"estimator": lr(w1)})(),
                type("K", (), {"estimator": lr(w2)})(),
            ]

        def fit(self, X, y):  # noqa: N803
            return self

        def predict_proba(self, X):  # noqa: N803
            skor = X @ ((w1 + w2) / 2).T
            skor = np.asarray(skor)
            e = np.exp(skor - skor.max(axis=1, keepdims=True))
            return e / e.sum(axis=1, keepdims=True)

    pipeline = Pipeline([("fitur", union), ("klasifikasi", Terkalibrasi())])
    model = ModelKlasifikasi(_bundle(pipeline))
    assert model.prediksi(QUERY).label == "penipuan"
    hasil = dict(model.jelaskan(QUERY))
    assert set(hasil) == {"hadiah", "transfer"}
    assert hasil["hadiah"] == pytest.approx(3.0 * _nilai_tfidf(union, "hadiah"))


def test_jelaskan_naive_bayes_selisih_log_prob_terhadap_kelas_lain():
    union = _union(("kata", "karakter"))
    idx = _indeks_fitur(union)
    lp = np.full((3, len(idx)), -6.0)
    for nama, i in idx.items():
        if nama.startswith("karakter__"):
            lp[1, i] = -0.1  # umpan blok karakter: bobot penipuan = -0,1 - (-6) = 5,9
    lp[1, idx["kata__hadiah"]] = -1.0
    lp[0, idx["kata__hadiah"]] = -3.0
    lp[2, idx["kata__hadiah"]] = -5.0  # bobot penipuan = -1 - mean(-3, -5) = 3,0
    lp[1, idx["kata__transfer"]] = -2.0  # bobot = -2 - (-6) = 4,0
    lp[1, idx["kata__rapat"]] = -8.0  # bobot = -8 - (-6) = -2,0 (negatif, tidak boleh muncul)
    nb = MultinomialNB()
    nb.classes_ = np.array(KELAS)
    nb.feature_log_prob_ = lp
    nb.class_log_prior_ = np.log(np.full(3, 1 / 3))
    nb.n_features_in_ = len(idx)
    nb.feature_count_ = np.ones_like(lp)
    nb.class_count_ = np.ones(3)
    model = ModelKlasifikasi(_bundle(Pipeline([("fitur", union), ("klasifikasi", nb)])))

    assert model.prediksi(QUERY).label == "penipuan"
    hasil = dict(model.jelaskan(QUERY, k=10))
    assert set(hasil) == {"hadiah", "transfer"}
    assert hasil["hadiah"] == pytest.approx(3.0 * _nilai_tfidf(union, "hadiah"))
    assert hasil["transfer"] == pytest.approx(4.0 * _nilai_tfidf(union, "transfer"))


def _bundle(pipeline) -> dict:
    return {
        "versi": "uji",
        "pipeline": pipeline,
        "algoritma": "uji",
        "kelas": KELAS,
        "dilatih_pada": "2026-01-01T00:00:00+00:00",
        "versi_praproses": VERSI_PRAPROSES,
    }


# --- (4), (5), (6) metrik dengan prediksi yang diketahui ----------------------------------


class Penebak(ClassifierMixin, BaseEstimator):
    """Pipeline tiruan yang mengembalikan prediksi yang sudah ditentukan."""

    classes_ = np.array(KELAS)

    def __init__(self, tebakan=()):
        self.tebakan = tebakan

    def predict(self, X):  # noqa: N803
        assert len(X) == len(self.tebakan)
        return np.array(self.tebakan)


# Benar:  normal x4, penipuan x3, promo x2.
# Tebakan: normal -> N,N,N,P ; penipuan -> P,P,N ; promo -> N,N.
BENAR = ["normal"] * 4 + ["penipuan"] * 3 + ["promo"] * 2
TEBAKAN = [
    "normal",
    "normal",
    "normal",
    "penipuan",
    "penipuan",
    "penipuan",
    "normal",
    "normal",
    "normal",
]
# Matriks (baris = benar, kolom = prediksi, urutan normal/penipuan/promo):
#   normal    [3, 1, 0]   presisi 3/6, recall 3/4, F1 0,6
#   penipuan  [1, 2, 0]   presisi 2/3, recall 2/3, F1 2/3
#   promo     [2, 0, 0]   presisi 0 (tak pernah ditebak), recall 0, F1 0
# F1 macro = (0,6 + 2/3 + 0) / 3 ; F1 weighted = (4 x 0,6 + 3 x 2/3) / 9 (berbeda); accuracy 5/9.
F1_MACRO = (0.6 + 2 / 3 + 0.0) / 3
F1_WEIGHTED = (4 * 0.6 + 3 * (2 / 3)) / 9


def test_hitung_metrik_nilai_tangan():
    uji = [Contoh(f"pesan uji nomor {chr(97 + i)}", k) for i, k in enumerate(BENAR)]
    m = evaluate.hitung_metrik(Penebak(TEBAKAN), uji)
    assert m["accuracy"] == pytest.approx(5 / 9)
    assert m["f1_macro"] == pytest.approx(F1_MACRO)
    assert m["f1_macro"] != pytest.approx(F1_WEIGHTED)  # bukan F1 weighted
    pk = m["per_kelas"]
    assert pk["normal"] == {"presisi": 0.5, "recall": 0.75, "f1": pytest.approx(0.6), "dukungan": 4}
    assert pk["penipuan"]["presisi"] == pytest.approx(2 / 3)
    assert pk["penipuan"]["recall"] == pytest.approx(2 / 3)
    assert pk["penipuan"]["f1"] == pytest.approx(2 / 3)
    assert pk["penipuan"]["dukungan"] == 3
    assert pk["promo"] == {"presisi": 0.0, "recall": 0.0, "f1": 0.0, "dukungan": 2}
    cm = m["confusion_matrix"]
    assert cm["urutan_label"] == ["normal", "penipuan", "promo"]
    assert cm["matriks"] == [[3, 1, 0], [1, 2, 0], [2, 0, 0]]


def test_scorer_recall_cv_adalah_kelas_penipuan_dan_f1_adalah_macro():
    skor = train.bangun_skor()
    x = [f"pesan {i}" for i in range(len(BENAR))]
    penebak = Penebak(TEBAKAN)
    # Recall penipuan = 2/3. Recall normal 0,75 dan promo 0 berbeda: salah kelas ketahuan.
    assert skor["recall_penipuan"](penebak, x, BENAR) == pytest.approx(2 / 3)
    assert get_scorer(skor["f1_macro"])(penebak, x, BENAR) == pytest.approx(F1_MACRO)


def test_bandingkan_algoritma_memakai_skor_yang_sama(monkeypatch):
    """Skor yang benar-benar diteruskan ke `cross_validate` adalah skor di atas."""
    terlihat: list[dict] = []

    def pengintai(estimator, X, y, **kwargs):  # noqa: N803
        terlihat.append(kwargs["scoring"])
        n = kwargs["cv"].get_n_splits()
        return {"test_f1_macro": np.zeros(n), "test_recall_penipuan": np.zeros(n)}

    monkeypatch.setattr(train, "cross_validate", pengintai)
    train.bandingkan_algoritma(["a"] * 10, ["normal"] * 10, seed=42)
    assert len(terlihat) == len(train.ALGORITMA)
    x = [f"pesan {i}" for i in range(len(BENAR))]
    for skor in terlihat:
        assert set(skor) == {"f1_macro", "recall_penipuan"}
        assert skor["recall_penipuan"](Penebak(TEBAKAN), x, BENAR) == pytest.approx(2 / 3)
        assert get_scorer(skor["f1_macro"])(Penebak(TEBAKAN), x, BENAR) == pytest.approx(F1_MACRO)


# --- TF-IDF dilatih ulang di setiap lipatan CV --------------------------------------------


def test_tfidf_di_dalam_lipatan_dilatih_ulang_per_lipatan(monkeypatch):
    data = dataset.hapus_duplikat([Contoh(t, k) for t, k in baris_sintetis()]).contoh
    latih, _ = dataset.bagi_data(data)
    teks = [c.teks for c in latih]
    label = [c.label for c in latih]
    rekaman: list[tuple[int, frozenset[str]]] = []
    asli_fit = Pipeline.fit

    def pengintai_fit(self, X, y=None, **kwargs):  # noqa: N803
        hasil = asli_fit(self, X, y, **kwargs)
        if not isinstance(self.steps[-1][1], CalibratedClassifierCV):
            kata = dict(self.named_steps["fitur"].transformer_list)["kata"]
            rekaman.append((len(X), frozenset(kata.vocabulary_)))
        return hasil

    monkeypatch.setattr(Pipeline, "fit", pengintai_fit)
    train.bandingkan_algoritma(teks, label, seed=42)
    monkeypatch.undo()

    penuh = frozenset(train.bangun_tfidf_kata().fit(teks).vocabulary_)
    assert len(rekaman) == len(train.ALGORITMA) * train.N_LIPATAN
    for n_fit, kosakata in rekaman:
        assert n_fit < len(teks)  # tiap lipatan dilatih pada sebagian data latih saja
        assert kosakata <= penuh  # df >= 2 di lipatan berarti df >= 2 di seluruh data latih
    assert any(kosakata < penuh for _, kosakata in rekaman)  # vocabulary lipatan lebih kecil
    assert len({kosakata for _, kosakata in rekaman}) > 1  # dan berbeda antar lipatan
