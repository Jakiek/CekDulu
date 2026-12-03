"""Artefak model di repo: kedua versi ada, valid, dan sebanding (dasar demo "dua versi model")."""

import json
import warnings

from app.ml.model import daftar_versi_disk, dir_versi, muat_model, nama_versi_valid
from app.services.versi_model import bandingkan, ringkas_metrics
from ml.dataset import DIR_MODEL, DIR_VERSI_MODEL

VERSI_PERTAMA = "20261202-f389b07b"
VERSI_KEDUA = "20261203-4fc3f148"


def test_kedua_versi_ada_di_folder_versi_dan_tidak_ada_artefak_di_akar():
    ada = daftar_versi_disk(DIR_VERSI_MODEL)
    assert {VERSI_PERTAMA, VERSI_KEDUA} <= set(ada)
    assert all(nama_versi_valid(n) for n in ada)
    # Artefak lama di akar `ml/model/` dipindahkan; image menyalin seluruh `ml/model/`.
    assert not (DIR_MODEL / "model.joblib").exists()
    assert not (DIR_MODEL / "metrics.json").exists()


def test_kedua_versi_termuat_dan_cocok_dengan_metrics():
    for nama in (VERSI_PERTAMA, VERSI_KEDUA):
        folder = dir_versi(DIR_VERSI_MODEL, nama)
        metrics = json.loads((folder / "metrics.json").read_text(encoding="utf-8"))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # beda versi scikit-learn hanya peringatan
            model = muat_model(folder / "model.joblib")
        assert metrics["versi"] == nama == model.versi


def test_kedua_versi_memakai_test_set_terkunci_yang_sama():
    def ringkas(nama):
        folder = dir_versi(DIR_VERSI_MODEL, nama)
        return ringkas_metrics(json.loads((folder / "metrics.json").read_text(encoding="utf-8")))

    pertama, kedua = ringkas(VERSI_PERTAMA), ringkas(VERSI_KEDUA)
    assert pertama.hash_test_set and pertama.hash_test_set == kedua.hash_test_set
    banding = bandingkan(kedua, pertama)
    assert banding.sebanding
    # Fakta yang dicatat STATUS.md: versi kedua sedikit lebih rendah di F1 macro test set
    # (pengecualian sadar pemilik), jadi mengaktifkannya dari versi pertama butuh konfirmasi.
    assert banding.lebih_buruk and banding.perlu_konfirmasi
