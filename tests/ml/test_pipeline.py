"""Test data, pembagian terkunci, pelatihan, evaluasi, dan skrip unduh (tanpa jaringan)."""

import argparse
import json
import shutil
import warnings
from collections import Counter
from dataclasses import replace
from pathlib import Path

import joblib
import pytest
import sklearn

from app.ml.praproses import VERSI_PRAPROSES, praproses
from ml import dataset, evaluate, train
from ml.dataset import (
    Contoh,
    ErrorData,
    ErrorLabel,
    PembagianTidakAda,
    PembagianTidakCocok,
)
from tests.ml.conftest import (
    JUMLAH_DUPLIKAT,
    JUMLAH_KONFLIK_BARIS,
    JUMLAH_KONFLIK_TEKS,
    KOLOM_LABEL,
    KOLOM_TEKS,
    PETA_LABEL,
    PROMO,
    argumen_data,
    baris_sintetis,
    tulis_csv,
)


def muat(path: Path) -> list[Contoh]:
    return dataset.muat_csv(path, KOLOM_TEKS, KOLOM_LABEL, PETA_LABEL)


def kunci(contoh: list[Contoh]) -> set[str]:
    return {praproses(c.teks) for c in contoh}


def contoh_baru(per_kelas: int = 12) -> list[Contoh]:
    """Contoh sintetis tambahan; kata pembeda dibuat dari huruf agar tidak jadi `numtoken`."""
    awalan = {
        "normal": "sampai jumpa di rumah",
        "penipuan": "transfer biaya admin agar hadiah cair",
        "promo": "diskon belanja akhir pekan di toko",
    }
    huruf = "abcdefghijklmnopqrstuvwxyz"
    return [
        Contoh(f"{awalan[k]} kode{huruf[i]}{huruf[(i * 7) % 26]}", k)
        for k in dataset.LABEL_VALID
        for i in range(per_kelas)
    ]


@pytest.fixture
def data_bersih(csv_sintetis: Path) -> list[Contoh]:
    return dataset.hapus_duplikat(muat(csv_sintetis)).contoh


@pytest.fixture
def terkunci(data_bersih, tmp_path):
    """(path pembagian, hasil siapkan) setelah `--buat-pembagian` pada data sintetis."""
    path = tmp_path / "pembagian.json"
    return path, dataset.siapkan_pembagian(data_bersih, path, buat=True)


# --- muat_csv ---------------------------------------------------------------------------


def test_muat_csv_memetakan_label(csv_sintetis):
    contoh = muat(csv_sintetis)
    assert len(contoh) == len(baris_sintetis())
    assert {c.label for c in contoh} == set(dataset.LABEL_VALID)


def test_peta_label_tidak_lengkap_error(csv_sintetis):
    with pytest.raises(ErrorLabel, match="'c'"):
        dataset.muat_csv(csv_sintetis, KOLOM_TEKS, KOLOM_LABEL, {"a": "normal", "b": "penipuan"})


def test_peta_label_ke_kelas_tidak_valid_error(csv_sintetis):
    with pytest.raises(ErrorLabel, match="tidak dikenal"):
        dataset.muat_csv(csv_sintetis, KOLOM_TEKS, KOLOM_LABEL, {**PETA_LABEL, "c": "spam"})


def test_kolom_tidak_ada_error(csv_sintetis):
    with pytest.raises(ErrorData, match="kolom 'tidak_ada'"):
        dataset.muat_csv(csv_sintetis, "tidak_ada", KOLOM_LABEL, PETA_LABEL)


def test_teks_kosong_ditolak(tmp_path):
    path = tmp_path / "kosong.csv"
    path.write_text(f"{KOLOM_TEKS},{KOLOM_LABEL}\n   ,a\nhalo,a\n", encoding="utf-8")
    with pytest.raises(ErrorData, match="teks kosong"):
        muat(path)


# --- hapus_duplikat ---------------------------------------------------------------------


def test_hapus_duplikat_dan_konflik(csv_sintetis):
    mentah = muat(csv_sintetis)
    hasil = dataset.hapus_duplikat(mentah)
    assert hasil.duplikat_dibuang == JUMLAH_DUPLIKAT
    assert hasil.konflik_teks == JUMLAH_KONFLIK_TEKS
    assert hasil.konflik_baris == JUMLAH_KONFLIK_BARIS
    assert len(hasil.contoh) == len(mentah) - JUMLAH_DUPLIKAT - JUMLAH_KONFLIK_BARIS
    assert praproses(PROMO[0]) not in kunci(hasil.contoh)  # konflik dibuang seluruhnya
    kunci_hasil = [praproses(c.teks) for c in hasil.contoh]
    assert len(kunci_hasil) == len(set(kunci_hasil))
    assert Counter(c.label for c in hasil.contoh) == {"normal": 30, "penipuan": 30, "promo": 29}


# --- bagi_data --------------------------------------------------------------------------


def test_bagi_data_stratified_dan_tidak_beririsan(data_bersih):
    latih, uji = dataset.bagi_data(data_bersih)
    assert kunci(latih).isdisjoint(kunci(uji))
    assert kunci(latih) | kunci(uji) == kunci(data_bersih)
    total, per_uji = Counter(c.label for c in data_bersih), Counter(c.label for c in uji)
    for kelas in dataset.LABEL_VALID:
        assert abs(per_uji[kelas] - dataset.RASIO_UJI_DEFAULT * total[kelas]) <= 1


def test_bagi_data_deterministik_dan_tidak_bergantung_urutan(data_bersih):
    _, uji1 = dataset.bagi_data(data_bersih, seed=42)
    _, uji2 = dataset.bagi_data(data_bersih, seed=42)
    _, uji_terbalik = dataset.bagi_data(list(reversed(data_bersih)), seed=42)
    _, uji_seed_lain = dataset.bagi_data(data_bersih, seed=7)
    assert uji1 == uji2
    assert kunci(uji1) == kunci(uji_terbalik)
    assert kunci(uji1) != kunci(uji_seed_lain)


def test_bagi_data_menolak_data_belum_dedup(csv_sintetis):
    with pytest.raises(ErrorData, match="duplikat"):
        dataset.bagi_data(muat(csv_sintetis))


@pytest.mark.parametrize("rasio", [0, 1, -0.1, 1.5])
def test_bagi_data_rasio_tidak_valid(data_bersih, rasio):
    with pytest.raises(ValueError, match="rasio_uji"):
        dataset.bagi_data(data_bersih, rasio_uji=rasio)


# --- test set terkunci ------------------------------------------------------------------


def test_pembagian_terkunci_dipakai_ulang(data_bersih, terkunci):
    path, awal = terkunci
    assert awal.baru_dibuat and path.exists()
    # Argumen lain diabaikan: berkas yang menang, bukan pembagian ulang.
    ulang = dataset.siapkan_pembagian(data_bersih, path, rasio_uji=0.5, seed=7)
    assert not ulang.baru_dibuat
    assert ulang.pembagian == awal.pembagian
    # Urutan juga sama: StratifiedKFold(shuffle=True) bergantung pada urutan data latih.
    assert ulang.uji == awal.uji
    assert ulang.latih == awal.latih


def test_pembagian_json_hanya_memuat_hash_dan_metadata(data_bersih, terkunci):
    path, awal = terkunci
    isi = path.read_text(encoding="utf-8")
    mentah = json.loads(isi)
    assert mentah["seed"] == dataset.SEED_DEFAULT
    assert mentah["versi_kunci"] == 1
    assert mentah["versi_praproses"] == VERSI_PRAPROSES
    assert mentah["jumlah_evaluasi_test"] == 0
    assert mentah["jumlah_uji"] == len(mentah["uji"]) == len(awal.uji)
    assert all(len(h) == 64 for h in mentah["uji"])
    assert set(mentah["uji"].values()) <= set(dataset.LABEL_VALID)
    assert len(mentah["hash_latih"]) == len(awal.latih)
    assert not any(c.teks in isi for c in data_bersih)


def test_tanpa_flag_dan_tanpa_berkas_error_jelas(data_bersih, tmp_path):
    with pytest.raises(PembagianTidakAda, match="--buat-pembagian"):
        dataset.siapkan_pembagian(data_bersih, tmp_path / "pembagian.json")
    assert not (tmp_path / "pembagian.json").exists()  # tidak dibuat diam-diam


def test_buat_pembagian_tidak_menimpa_dan_tidak_bersama_perluas(data_bersih, terkunci):
    path, _ = terkunci
    sebelum = path.read_bytes()
    with pytest.raises(ErrorData, match="sudah ada"):
        dataset.siapkan_pembagian(data_bersih, path, buat=True)
    assert path.read_bytes() == sebelum
    with pytest.raises(ErrorData, match="bersamaan"):
        dataset.siapkan_pembagian(data_bersih, path, buat=True, perluas=True)


def test_data_baru_masuk_latih_dan_uji_tetap(data_bersih, terkunci):
    path, awal = terkunci
    baru = Contoh("Pesan baru yang belum pernah ada sebelumnya di korpus", "normal")
    hasil = dataset.siapkan_pembagian([*data_bersih, baru], path)
    assert baru in hasil.latih
    assert hasil.uji == awal.uji
    assert hasil.uji_ditambahkan == 0


def test_hash_test_hilang_menghentikan_proses(data_bersih, terkunci):
    path, awal = terkunci
    hilang = praproses(awal.uji[0].teks)
    sisa = [c for c in data_bersih if praproses(c.teks) != hilang]
    with pytest.raises(PembagianTidakCocok, match="tidak ditemukan"):
        dataset.siapkan_pembagian(sisa, path)


def test_konflik_label_dengan_test_set_test_set_menang(data_bersih, terkunci):
    path, awal = terkunci
    target = awal.uji[0]
    lain = "promo" if target.label != "promo" else "normal"
    # Baris baru dengan teks sama tetapi label lain, di samping baris aslinya.
    mentah = [*data_bersih, Contoh(target.teks.upper(), lain)]
    hasil = dataset.siapkan_pembagian(mentah, path)
    assert hasil.konflik_dengan_uji == 1
    assert hasil.uji == awal.uji  # contoh di test set tetap, labelnya tidak berubah
    assert target.label == next(c.label for c in hasil.uji if c.teks == target.teks)
    assert hasil.dedup.konflik_teks == 0  # sudah diselesaikan sebelum dedup


def test_label_test_berubah_tanpa_baris_asli_menghentikan_proses(data_bersih, terkunci):
    path, awal = terkunci
    target = praproses(awal.uji[0].teks)
    lain = "promo" if awal.uji[0].label != "promo" else "normal"
    diubah = [Contoh(c.teks, lain) if praproses(c.teks) == target else c for c in data_bersih]
    with pytest.raises(PembagianTidakCocok, match="tidak ditemukan"):
        dataset.siapkan_pembagian(diubah, path)


def test_versi_praproses_berubah_pesan_tepat(data_bersih, terkunci):
    path, _ = terkunci
    mentah = json.loads(path.read_text(encoding="utf-8"))
    mentah["versi_praproses"] = VERSI_PRAPROSES + 1
    path.write_text(json.dumps(mentah), encoding="utf-8")
    with pytest.raises(PembagianTidakCocok, match="versi praproses berubah") as galat:
        dataset.siapkan_pembagian(data_bersih, path)
    assert "tidak ditemukan" not in str(galat.value)
    with pytest.raises(PembagianTidakCocok, match="versi praproses berubah"):
        dataset.terapkan_pembagian(data_bersih, dataset.muat_pembagian(path))


def test_pembagian_tidak_pernah_ditimpa(terkunci):
    path, awal = terkunci
    with pytest.raises(FileExistsError):
        dataset.simpan_pembagian(path, awal.pembagian)


def test_berkas_pembagian_rusak_error(terkunci):
    path, _ = terkunci
    asli = json.loads(path.read_text(encoding="utf-8"))
    for isi in ["bukan json", "{}", json.dumps({"versi_skema": 99})]:
        path.write_text(isi, encoding="utf-8")
        with pytest.raises(ErrorData, match="tidak valid|tidak didukung"):
            dataset.muat_pembagian(path)

    def tulis(**ubah):
        path.write_text(json.dumps({**asli, **ubah}), encoding="utf-8")

    tulis(jumlah_uji=len(asli["uji"]) + 1)
    with pytest.raises(ErrorData, match="tidak konsisten"):
        dataset.muat_pembagian(path)
    hash_pertama = next(iter(asli["uji"]))
    tulis(uji={**asli["uji"], hash_pertama: "spam"})
    with pytest.raises(ErrorData, match="tidak dikenal"):
        dataset.muat_pembagian(path)
    tulis(hash_latih=[*asli["hash_latih"], hash_pertama])
    with pytest.raises(ErrorData, match="beririsan"):
        dataset.muat_pembagian(path)
    kelas_lain = "promo" if asli["uji"][hash_pertama] != "promo" else "normal"
    tulis(uji={**asli["uji"], hash_pertama: kelas_lain})  # label diubah tanpa mengubah digest
    with pytest.raises(ErrorData, match="hash_test_set"):
        dataset.muat_pembagian(path)


# --- perluasan test set -----------------------------------------------------------------


def test_perluas_uji_hanya_menambah(data_bersih, terkunci):
    path, awal = terkunci
    baru = contoh_baru(12)
    hasil = dataset.siapkan_pembagian([*data_bersih, *baru], path, perluas=True)
    sesudah = hasil.pembagian
    # Per kelas: pembulatan terdekat 0,2 x 12 = 2,4 -> 2 contoh uji.
    assert hasil.uji_ditambahkan == 2 * len(dataset.LABEL_VALID)
    assert sesudah.versi_kunci == awal.pembagian.versi_kunci + 1
    assert awal.pembagian.uji.items() <= sesudah.uji.items()  # contoh lama tidak dipindah
    uji_baru = set(sesudah.uji) - set(awal.pembagian.uji)
    assert uji_baru <= {dataset.hash_teks(c.teks) for c in baru}
    assert Counter(sesudah.uji[h] for h in uji_baru) == {k: 2 for k in dataset.LABEL_VALID}
    assert kunci(hasil.latih).isdisjoint(kunci(hasil.uji))
    assert {praproses(c.teks) for c in awal.latih} <= kunci(hasil.latih)  # latih lama tetap latih
    assert path.read_bytes() == json.dumps(awal.pembagian.ke_dict(), indent=2).encode() + b"\n"


def test_perluas_uji_deterministik_dan_idempoten(data_bersih, terkunci):
    path, _ = terkunci
    semua = [*data_bersih, *contoh_baru(12)]
    satu = dataset.siapkan_pembagian(semua, path, perluas=True)
    dua = dataset.siapkan_pembagian(list(reversed(semua)), path, perluas=True)
    assert satu.pembagian == dua.pembagian
    # Setelah disimpan, contoh baru dikenal dan perluasan berikutnya tidak menambah apa pun.
    dataset.perbarui_pembagian(path, satu.pembagian_disk, satu.pembagian)
    tiga = dataset.siapkan_pembagian(semua, path, perluas=True)
    assert tiga.uji_ditambahkan == 0
    assert tiga.pembagian.versi_kunci == satu.pembagian.versi_kunci


def test_perluas_tidak_memindahkan_contoh_yang_pernah_dilatih(data_bersih, terkunci):
    path, awal = terkunci
    gelombang1 = contoh_baru(12)
    # Tanpa --perluas-uji: gelombang 1 masuk latih dan dicatat.
    biasa = dataset.siapkan_pembagian([*data_bersih, *gelombang1], path)
    assert kunci(gelombang1) <= kunci(biasa.latih)
    dataset.perbarui_pembagian(
        path, biasa.pembagian_disk, dataset.catat_latih_baru(biasa.pembagian, biasa.latih)
    )
    # Gelombang 2 diperluas: hanya gelombang 2 yang boleh masuk test set.
    gelombang2 = [Contoh(c.teks + " tambahan", c.label) for c in contoh_baru(12)]
    hasil = dataset.siapkan_pembagian([*data_bersih, *gelombang1, *gelombang2], path, perluas=True)
    uji_baru = {praproses(c.teks) for c in hasil.uji} - {praproses(c.teks) for c in awal.uji}
    assert uji_baru and uji_baru <= kunci(gelombang2)
    assert kunci(gelombang1) <= kunci(hasil.latih)


def test_perluas_tanpa_contoh_baru_tidak_menaikkan_versi(data_bersih, terkunci):
    path, awal = terkunci
    hasil = dataset.siapkan_pembagian(data_bersih, path, perluas=True)
    assert hasil.pembagian == awal.pembagian
    assert hasil.uji_ditambahkan == 0


def test_perbarui_pembagian_menolak_pengurangan_dan_perubahan_diam_diam(terkunci):
    path, awal = terkunci
    p = awal.pembagian
    hash_pertama = next(iter(p.uji))
    kurang = replace(p, uji={h: k for h, k in p.uji.items() if h != hash_pertama})
    with pytest.raises(ErrorData, match="ditolak"):
        dataset.perbarui_pembagian(path, p, kurang)
    label_lain = replace(
        p, uji={**p.uji, hash_pertama: "promo" if p.uji[hash_pertama] != "promo" else "normal"}
    )
    with pytest.raises(ErrorData, match="ditolak"):
        dataset.perbarui_pembagian(path, p, label_lain)
    turun = replace(p, versi_kunci=0)
    with pytest.raises(ErrorData, match="ditolak"):
        dataset.perbarui_pembagian(path, p, turun)
    sudah_berubah = dataset.catat_evaluasi(p)
    dataset.perbarui_pembagian(path, p, sudah_berubah)
    with pytest.raises(ErrorData, match="berubah di disk"):
        dataset.perbarui_pembagian(path, p, sudah_berubah)  # `lama` sudah usang


# --- konfigurasi dan argumen sumber data ------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    dataset.tambah_argumen_data(parser)
    return parser


def test_konfigurasi_json_dimuat(csv_sintetis, tmp_path):
    konfigurasi = tmp_path / "konfigurasi.json"
    konfigurasi.write_text(
        json.dumps(
            {
                "sumber": [
                    {
                        "path": str(csv_sintetis),
                        "kolom_teks": KOLOM_TEKS,
                        "kolom_label": KOLOM_LABEL,
                        "peta_label": PETA_LABEL,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    args = _parser().parse_args(["--konfigurasi", str(konfigurasi)])
    contoh = dataset.muat_semua(dataset.sumber_dari_args(args))
    assert len(contoh) == len(baris_sintetis())


def test_konfigurasi_rusak_atau_hilang_error(tmp_path):
    with pytest.raises(ErrorData, match="tidak ditemukan"):
        dataset.muat_konfigurasi(tmp_path / "tidak_ada.json")
    rusak = tmp_path / "rusak.json"
    rusak.write_text('{"sumber": [{"path": "x"}]}', encoding="utf-8")
    with pytest.raises(ErrorData, match="tidak valid"):
        dataset.muat_konfigurasi(rusak)


def test_argumen_csv_tidak_lengkap_error(tmp_path, monkeypatch):
    monkeypatch.setattr(dataset, "PATH_KONFIGURASI_DEFAULT", tmp_path / "tidak_ada.json")
    with pytest.raises(ErrorData, match="memerlukan"):
        dataset.sumber_dari_args(_parser().parse_args(["--csv", "x.csv"]))
    with pytest.raises(ErrorData, match="bukan JSON"):
        dataset.sumber_dari_args(
            _parser().parse_args(
                ["--csv", "x.csv", "--kolom-teks", "t", "--kolom-label", "l", "--peta-label", "{"]
            )
        )
    with pytest.raises(ErrorData, match="jangan keduanya"):
        dataset.sumber_dari_args(
            _parser().parse_args(["--csv", "x.csv", "--konfigurasi", "k.json"])
        )
    with pytest.raises(ErrorData, match="tidak ditemukan"):  # tanpa argumen: konfigurasi default
        dataset.sumber_dari_args(_parser().parse_args([]))
    with pytest.raises(ErrorData, match="tidak ada sumber"):
        dataset.muat_semua([])


# --- pelatihan --------------------------------------------------------------------------


def test_pastikan_tidak_bocor():
    a = Contoh("Halo dunia 123", "normal")
    b = Contoh("halo dunia 456", "normal")  # sama dengan a setelah praproses
    with pytest.raises(train.KebocoranData):
        train.pastikan_tidak_bocor([a], [b])
    train.pastikan_tidak_bocor([a], [Contoh("teks lain sama sekali", "promo")])


def test_cv_hanya_memakai_data_latih(data_bersih, monkeypatch):
    latih, uji = dataset.bagi_data(data_bersih)
    dipanggil: list[tuple[list[str], list[str]]] = []
    asli = train.cross_validate

    def pengintai(estimator, X, y, **kwargs):  # noqa: N803
        dipanggil.append((list(X), list(y)))
        return asli(estimator, X, y, **kwargs)

    monkeypatch.setattr(train, "cross_validate", pengintai)
    train.bandingkan_algoritma([c.teks for c in latih], [c.label for c in latih], seed=42)

    assert len(dipanggil) == len(train.ALGORITMA)
    kunci_uji = kunci(uji)
    for teks, label in dipanggil:
        assert len(teks) == len(latih)
        assert {praproses(t) for t in teks} == kunci(latih)
        assert {praproses(t) for t in teks}.isdisjoint(kunci_uji)
        assert Counter(label) == Counter(c.label for c in latih)


def _cv(f1: float, recall: float) -> train.HasilCV:
    return train.HasilCV(f1, 0.0, recall, 0.0)


def test_pilih_algoritma_f1_tertinggi_jika_selisih_besar():
    hasil = {
        "multinomial_nb": _cv(0.70, 0.99),
        "logistic_regression": _cv(0.90, 0.60),
        "linear_svc": _cv(0.85, 0.70),
    }
    assert train.pilih_algoritma(hasil) == "logistic_regression"


def test_pilih_algoritma_seri_memakai_recall_penipuan():
    hasil = {
        "multinomial_nb": _cv(0.80, 0.99),  # jauh di bawah: bukan kandidat
        "logistic_regression": _cv(0.90, 0.70),
        "linear_svc": _cv(0.89, 0.80),  # selisih 0,01 (seri), recall lebih tinggi
    }
    assert train.pilih_algoritma(hasil) == "linear_svc"


def test_pilih_algoritma_selisih_di_atas_ambang_tidak_seri():
    hasil = {
        "multinomial_nb": _cv(0.50, 0.50),
        "logistic_regression": _cv(0.90, 0.70),
        "linear_svc": _cv(0.88, 0.99),  # selisih 0,02
    }
    assert train.pilih_algoritma(hasil) == "logistic_regression"


def test_algoritma_tidak_dikenal():
    with pytest.raises(ValueError, match="tidak dikenal"):
        train.bangun_estimator("random_forest", 42)


def test_data_latih_per_kelas_terlalu_sedikit():
    sedikit = [Contoh(f"pesan {k} nomor {i}", k) for k in dataset.LABEL_VALID for i in range(3)]
    with pytest.raises(ErrorData, match="kurang dari"):
        train._pastikan_cukup_data(sedikit)


def test_tfidf_memakai_min_df_dua():
    union = train.bangun_fitur()
    for _, vektor in union.transformer_list:
        assert vektor.min_df == 2
    kata = train.bangun_tfidf_kata().fit(["aaa bbb", "aaa ccc", "ddd eee"])
    assert set(kata.vocabulary_) == {"aaa"}  # kata yang hanya muncul di satu pesan dibuang


def test_near_duplikat_dilaporkan():
    latih = [
        Contoh("transfer pulsa sekarang juga ya", "penipuan"),
        Contoh("transfer pulsa sekarang juga ya bu", "penipuan"),
        Contoh("rapat besok pagi di ruang kuliah", "normal"),
        Contoh("rapat besok pagi di ruang dosen", "normal"),
    ]
    uji = [
        Contoh("TRANSFER pulsa sekarang juga ya", "penipuan"),
        Contoh("diskon makan siang", "promo"),
    ]
    hasil = train.hitung_near_duplikat(latih, uji)
    assert hasil["ambang"] == train.AMBANG_NEAR_DUPLIKAT == 0.9
    assert (hasil["jumlah"], hasil["jumlah_uji"], hasil["persen"]) == (1, 2, 50.0)
    kosong = train.hitung_near_duplikat(latih, [])
    assert (kosong["jumlah"], kosong["persen"]) == (0, 0.0)


def test_pelatihan_menghasilkan_berkas_dan_metrics_lengkap(pelatihan):
    assert pelatihan["model"].is_file() and pelatihan["metrics"].is_file()
    assert not list(pelatihan["dir_model"].glob("*.tmp"))
    m = pelatihan["metrics_isi"]
    for kunci_wajib in [
        "versi", "tanggal", "algoritma", "kriteria_pemilihan", "seed", "kelas", "jumlah_data",
        "duplikat_dibuang", "konflik_dibuang", "cv", "test", "hash_dataset", "hash_test_set",
        "seed_pembagian", "versi_kunci", "rasio_uji", "rasio_uji_aktual", "versi_python",
        "versi_sklearn", "versi_numpy", "versi_praproses", "near_duplikat_uji",
        "jumlah_evaluasi_test", "konflik_dengan_uji_dibuang",
    ]:  # fmt: skip
        assert kunci_wajib in m
    assert m["seed"] == m["seed_pembagian"] == dataset.SEED_DEFAULT
    assert m["versi_kunci"] == 1
    assert m["versi_praproses"] == VERSI_PRAPROSES
    assert m["jumlah_evaluasi_test"] == 1
    assert m["konflik_dengan_uji_dibuang"] == 0
    assert m["rasio_uji"] == dataset.RASIO_UJI_DEFAULT
    n_uji, n_latih = m["jumlah_data"]["uji"]["total"], m["jumlah_data"]["latih"]["total"]
    assert m["rasio_uji_aktual"] == pytest.approx(n_uji / (n_uji + n_latih))
    nd = m["near_duplikat_uji"]
    assert nd["ambang"] == 0.9 and 0.0 <= nd["persen"] <= 100.0 and nd["jumlah_uji"] == n_uji
    assert m["algoritma"] in train.ALGORITMA
    assert m["kelas"] == list(dataset.LABEL_VALID)
    assert m["duplikat_dibuang"] == JUMLAH_DUPLIKAT
    assert m["konflik_dibuang"] == {"teks": JUMLAH_KONFLIK_TEKS, "baris": JUMLAH_KONFLIK_BARIS}
    assert m["cv"]["hanya_data_latih"] is True
    assert set(m["cv"]["hasil"]) == set(train.ALGORITMA)
    for hasil in m["cv"]["hasil"].values():
        assert set(hasil) == {
            "f1_macro_mean", "f1_macro_std", "recall_penipuan_mean", "recall_penipuan_std",
        }  # fmt: skip


def test_pelatihan_jumlah_dan_confusion_matrix_konsisten(pelatihan):
    m = pelatihan["metrics_isi"]
    n_uji = m["jumlah_data"]["uji"]["total"]
    n_latih = m["jumlah_data"]["latih"]["total"]
    assert n_latih + n_uji == 30 + 30 + 29
    cm = m["test"]["confusion_matrix"]
    assert cm["urutan_label"] == list(dataset.LABEL_VALID)
    assert len(cm["matriks"]) == 3 and all(len(baris) == 3 for baris in cm["matriks"])
    assert sum(map(sum, cm["matriks"])) == n_uji
    for i, kelas in enumerate(dataset.LABEL_VALID):
        assert sum(cm["matriks"][i]) == m["jumlah_data"]["uji"][kelas]
        assert m["test"]["per_kelas"][kelas]["dukungan"] == m["jumlah_data"]["uji"][kelas]
        assert set(m["test"]["per_kelas"][kelas]) == {"presisi", "recall", "f1", "dukungan"}
    assert 0.0 <= m["test"]["accuracy"] <= 1.0
    assert 0.0 <= m["test"]["f1_macro"] <= 1.0


def test_tidak_ada_kebocoran_latih_uji_pada_model_dan_pembagian(pelatihan):
    bundle = joblib.load(pelatihan["model"])
    pembagian = dataset.muat_pembagian(pelatihan["pembagian"])
    assert set(bundle["hash_latih"]).isdisjoint(pembagian.hash_uji)
    assert len(bundle["hash_latih"]) == pelatihan["metrics_isi"]["jumlah_data"]["latih"]["total"]
    assert set(bundle["hash_latih"]) <= set(pembagian.hash_latih)
    assert bundle["hash_test_set"] == pembagian.hash_test_set
    assert pelatihan["metrics_isi"]["hash_test_set"] == pembagian.hash_test_set
    for kunci_wajib in ["versi", "pipeline", "algoritma", "kelas", "dilatih_pada"]:
        assert kunci_wajib in bundle
    assert bundle["versi_praproses"] == VERSI_PRAPROSES
    assert bundle["versi_sklearn"] == sklearn.__version__


def test_pelatihan_deterministik_dan_memakai_pembagian_terkunci(pelatihan, tmp_path):
    sebelum = dataset.muat_pembagian(pelatihan["pembagian"])
    baru = tmp_path / "model_baru"
    kode = train.main(
        [
            *argumen_data(pelatihan["csv"]),
            "--keluaran-model", str(baru),
            "--pembagian", str(pelatihan["pembagian"]),
        ]
    )  # fmt: skip
    assert kode == 0
    lama = pelatihan["metrics_isi"]
    baru_isi = json.loads((baru / "metrics.json").read_text(encoding="utf-8"))
    for bagian in ["cv", "test", "jumlah_data", "hash_dataset", "hash_test_set", "algoritma"]:
        assert baru_isi[bagian] == lama[bagian]
    # Penghitung evaluasi test naik 1 dan tercatat di metrics; selebihnya kunci tidak berubah.
    sesudah = dataset.muat_pembagian(pelatihan["pembagian"])
    assert sesudah.jumlah_evaluasi_test == sebelum.jumlah_evaluasi_test + 1
    assert baru_isi["jumlah_evaluasi_test"] == sesudah.jumlah_evaluasi_test
    assert sesudah.uji == sebelum.uji and sesudah.versi_kunci == sebelum.versi_kunci


def test_pelatihan_seed_lain_tetap_memakai_test_set_terkunci(pelatihan, tmp_path):
    baru = tmp_path / "model_seed_lain"
    kode = train.main(
        [
            *argumen_data(pelatihan["csv"]),
            "--keluaran-model", str(baru),
            "--pembagian", str(pelatihan["pembagian"]),
            "--seed", "7", "--rasio-uji", "0.5",
        ]
    )  # fmt: skip
    assert kode == 0
    isi = json.loads((baru / "metrics.json").read_text(encoding="utf-8"))
    assert isi["hash_test_set"] == pelatihan["metrics_isi"]["hash_test_set"]
    assert isi["jumlah_data"]["uji"] == pelatihan["metrics_isi"]["jumlah_data"]["uji"]
    assert isi["seed"] == 7 and isi["seed_pembagian"] == dataset.SEED_DEFAULT


def test_train_tanpa_buat_pembagian_dan_tanpa_berkas_gagal(csv_sintetis, tmp_path, capsys):
    kode = train.main(
        [
            *argumen_data(csv_sintetis),
            "--keluaran-model", str(tmp_path / "m"), "--pembagian", str(tmp_path / "p.json"),
        ]
    )  # fmt: skip
    assert kode == 2
    assert "--buat-pembagian" in capsys.readouterr().err
    assert not (tmp_path / "p.json").exists() and not (tmp_path / "m").exists()


def test_train_buat_pembagian_ketika_sudah_ada_gagal(pelatihan, tmp_path, capsys):
    sebelum = pelatihan["pembagian"].read_bytes()
    kode = train.main(
        [
            *argumen_data(pelatihan["csv"]),
            "--keluaran-model", str(tmp_path / "m"),
            "--pembagian", str(pelatihan["pembagian"]), "--buat-pembagian",
        ]
    )  # fmt: skip
    assert kode == 2
    assert "sudah ada" in capsys.readouterr().err
    assert pelatihan["pembagian"].read_bytes() == sebelum


def test_train_main_peta_label_tidak_lengkap_gagal(csv_sintetis, tmp_path, capsys):
    kode = train.main(
        [
            "--csv", str(csv_sintetis), "--kolom-teks", KOLOM_TEKS, "--kolom-label", KOLOM_LABEL,
            "--peta-label", json.dumps({"a": "normal", "b": "penipuan"}),
            "--keluaran-model", str(tmp_path / "m"), "--pembagian", str(tmp_path / "p.json"),
            "--buat-pembagian",
        ]
    )  # fmt: skip
    assert kode == 2
    assert "GAGAL" in capsys.readouterr().err
    assert not (tmp_path / "m").exists()  # tidak ada model setengah jadi
    assert not (tmp_path / "p.json").exists()


def test_train_versi_praproses_berubah_pesan_tepat(pelatihan, tmp_path, capsys):
    salinan = tmp_path / "p.json"
    mentah = json.loads(pelatihan["pembagian"].read_text(encoding="utf-8"))
    mentah["versi_praproses"] = VERSI_PRAPROSES + 1
    salinan.write_text(json.dumps(mentah), encoding="utf-8")
    kode = train.main(
        [
            *argumen_data(pelatihan["csv"]),
            "--keluaran-model", str(tmp_path / "m"), "--pembagian", str(salinan),
        ]
    )  # fmt: skip
    assert kode == 2
    galat = capsys.readouterr().err
    assert "versi praproses berubah" in galat and "tidak ditemukan" not in galat


def test_tanpa_test_hanya_cv_dan_tidak_menyentuh_test_set(
    csv_sintetis, tmp_path, monkeypatch, capsys
):
    path = tmp_path / "pembagian.json"
    awal = [
        *argumen_data(csv_sintetis),
        "--keluaran-model", str(tmp_path / "m"), "--pembagian", str(path),
    ]  # fmt: skip

    def terlarang(*a, **k):
        raise AssertionError("test set tidak boleh dievaluasi pada --tanpa-test")

    monkeypatch.setattr(train, "hitung_metrik", terlarang)
    monkeypatch.setattr(train, "hitung_near_duplikat", terlarang)
    # Membuat kunci sekaligus eksperimen: berkas pembagian dibuat, test set tidak dievaluasi.
    assert train.main([*awal, "--buat-pembagian", "--tanpa-test"]) == 0
    hasil = json.loads(capsys.readouterr().out)
    assert hasil["algoritma"] in train.ALGORITMA and hasil["cv"]["hanya_data_latih"] is True
    assert "test" not in hasil
    assert not (tmp_path / "m").exists()  # tidak ada model aktif
    kunci_awal = path.read_bytes()
    assert dataset.muat_pembagian(path).jumlah_evaluasi_test == 0
    # Dijalankan lagi: berkas pembagian tidak berubah satu byte pun.
    assert train.main([*awal, "--tanpa-test"]) == 0
    assert path.read_bytes() == kunci_awal
    assert not (tmp_path / "m").exists()
    # Tidak boleh bersama --perluas-uji.
    assert train.main([*awal, "--tanpa-test", "--perluas-uji"]) == 2


def test_perluasan_dan_konflik_lewat_train(csv_sintetis, tmp_path, capsys):
    """Alur penuh: kunci -> data bertambah -> konflik dengan test set -> perluasan."""
    path = tmp_path / "pembagian.json"
    awal = tmp_path / "model_awal"
    dasar = [
        *argumen_data(csv_sintetis),
        "--pembagian", str(path),
    ]  # fmt: skip
    assert train.main([*dasar, "--keluaran-model", str(awal), "--buat-pembagian"]) == 0
    kunci1 = dataset.muat_pembagian(path)
    metrics1 = json.loads((awal / "metrics.json").read_text(encoding="utf-8"))
    assert metrics1["versi_kunci"] == 1

    # CSV baru: data lama + contoh baru + satu baris yang berkonflik dengan contoh test set.
    teks_uji = next(t for t, _ in baris_sintetis() if dataset.hash_teks(t) in kunci1.uji)
    label_uji = kunci1.uji[dataset.hash_teks(teks_uji)]
    lain = next(k for k in dataset.LABEL_VALID if k != label_uji)
    baris = [*baris_sintetis(), (teks_uji, lain), *[(c.teks, c.label) for c in contoh_baru(12)]]
    csv_baru = tulis_csv(tmp_path / "bertambah.csv", baris)
    args_baru = [*argumen_data(csv_baru), "--pembagian", str(path)]

    # Tanpa --perluas-uji: contoh baru masuk latih, konflik dibuang dengan peringatan.
    biasa = tmp_path / "model_biasa"
    with pytest.warns(UserWarning, match="test set"):
        assert train.main([*args_baru, "--keluaran-model", str(biasa)]) == 0
    m2 = json.loads((biasa / "metrics.json").read_text(encoding="utf-8"))
    assert m2["konflik_dengan_uji_dibuang"] == 1
    assert m2["versi_kunci"] == 1 and m2["uji_ditambahkan_run_ini"] == 0
    assert m2["jumlah_data"]["uji"] == metrics1["jumlah_data"]["uji"]
    assert m2["jumlah_data"]["latih"]["total"] == metrics1["jumlah_data"]["latih"]["total"] + 36
    assert m2["hash_test_set"] == metrics1["hash_test_set"]

    # Dengan --perluas-uji: hanya contoh yang belum dikenal yang bisa masuk test set.
    # Contoh baru tadi sudah dicatat sebagai latih, jadi tambah gelombang yang benar-benar baru.
    gelombang = [(c.teks + " susulan", c.label) for c in contoh_baru(12)]
    csv_susulan = tulis_csv(tmp_path / "susulan.csv", [*baris, *gelombang])
    diperluas = tmp_path / "model_diperluas"
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        kode = train.main(
            [*argumen_data(csv_susulan), "--pembagian", str(path),
             "--keluaran-model", str(diperluas), "--perluas-uji"]
        )  # fmt: skip
    assert kode == 0
    m3 = json.loads((diperluas / "metrics.json").read_text(encoding="utf-8"))
    kunci3 = dataset.muat_pembagian(path)
    assert m3["versi_kunci"] == kunci3.versi_kunci == 2
    assert m3["uji_ditambahkan_run_ini"] == 6
    assert kunci1.uji.items() <= kunci3.uji.items()
    assert kunci3.jumlah_evaluasi_test == 3
    uji_baru = set(kunci3.uji) - set(kunci1.uji)
    assert uji_baru <= {dataset.hash_teks(t) for t, _ in gelombang}

    # Model lama tidak lagi sebanding dengan test set yang sudah diperluas.
    kode = evaluate.main(
        [*argumen_data(csv_susulan), "--model", str(awal / "model.joblib"),
         "--metrics", str(awal / "metrics.json"), "--pembagian", str(path)]
    )  # fmt: skip
    assert kode == evaluate.KELUAR_DATA
    assert "diperluas" in capsys.readouterr().out


# --- evaluasi ---------------------------------------------------------------------------


def _args_evaluasi(pelatihan: dict, **ganti: Path) -> list[str]:
    return [
        *argumen_data(ganti.get("csv", pelatihan["csv"])),
        "--model", str(ganti.get("model", pelatihan["model"])),
        "--metrics", str(ganti.get("metrics", pelatihan["metrics"])),
        "--pembagian", str(ganti.get("pembagian", pelatihan["pembagian"])),
    ]  # fmt: skip


def _salin_keluaran(pelatihan: dict, tujuan: Path) -> dict[str, Path]:
    shutil.copytree(pelatihan["dir_model"], tujuan)
    return {"model": tujuan / "model.joblib", "metrics": tujuan / "metrics.json"}


def _jumlah_evaluasi(pelatihan: dict) -> int:
    return dataset.muat_pembagian(pelatihan["pembagian"]).jumlah_evaluasi_test


def test_evaluate_cocok_dengan_metrics_dan_menaikkan_penghitung(pelatihan, capsys):
    sebelum = _jumlah_evaluasi(pelatihan)
    assert evaluate.main(_args_evaluasi(pelatihan)) == 0
    assert "sama dengan metrics.json" in capsys.readouterr().out
    assert _jumlah_evaluasi(pelatihan) == sebelum + 1


def test_evaluate_hitung_ulang_sama_persis(pelatihan):
    bundle = joblib.load(pelatihan["model"])
    pembagian = dataset.muat_pembagian(pelatihan["pembagian"])
    data = dataset.hapus_duplikat(muat(pelatihan["csv"])).contoh
    _, uji = dataset.terapkan_pembagian(data, pembagian)
    assert evaluate.hitung_metrik(bundle["pipeline"], uji) == pelatihan["metrics_isi"]["test"]


def test_evaluate_min_f1_terlalu_tinggi_gagal(pelatihan):
    assert evaluate.main([*_args_evaluasi(pelatihan), "--min-f1", "1.01"]) != 0
    assert evaluate.main([*_args_evaluasi(pelatihan), "--min-f1", "0"]) == 0


def test_evaluate_metrics_diubah_terdeteksi(pelatihan, tmp_path):
    salinan = _salin_keluaran(pelatihan, tmp_path / "salinan")
    isi = json.loads(salinan["metrics"].read_text(encoding="utf-8"))
    isi["test"]["accuracy"] = 0.123456
    salinan["metrics"].write_text(json.dumps(isi), encoding="utf-8")
    assert evaluate.main(_args_evaluasi(pelatihan, **salinan)) == evaluate.KELUAR_METRIK


def test_evaluate_hash_test_set_tidak_cocok_tidak_menaikkan_penghitung(pelatihan, tmp_path):
    salinan = _salin_keluaran(pelatihan, tmp_path / "salinan")
    isi = json.loads(salinan["metrics"].read_text(encoding="utf-8"))
    isi["hash_test_set"] = "0" * 64
    salinan["metrics"].write_text(json.dumps(isi), encoding="utf-8")
    sebelum = _jumlah_evaluasi(pelatihan)
    assert evaluate.main(_args_evaluasi(pelatihan, **salinan)) == evaluate.KELUAR_DATA
    assert _jumlah_evaluasi(pelatihan) == sebelum  # test set tidak dievaluasi


def test_evaluate_data_test_hilang_gagal(pelatihan, tmp_path):
    pembagian = dataset.muat_pembagian(pelatihan["pembagian"])
    baris = [(t, k) for t, k in baris_sintetis() if dataset.hash_teks(t) not in pembagian.uji]
    csv_lain = tulis_csv(tmp_path / "kurang.csv", baris)
    assert evaluate.main(_args_evaluasi(pelatihan, csv=csv_lain)) == evaluate.KELUAR_DATA


def test_evaluate_mendeteksi_kebocoran_di_model(pelatihan, tmp_path):
    salinan = _salin_keluaran(pelatihan, tmp_path / "salinan")
    bundle = joblib.load(salinan["model"])
    pembagian = dataset.muat_pembagian(pelatihan["pembagian"])
    bundle["hash_latih"] = [*bundle["hash_latih"], pembagian.hash_uji[0]]
    joblib.dump(bundle, salinan["model"])
    assert evaluate.main(_args_evaluasi(pelatihan, **salinan)) == evaluate.KELUAR_DATA


def test_evaluate_tanpa_hash_latih_gagal(pelatihan, tmp_path):
    salinan = _salin_keluaran(pelatihan, tmp_path / "salinan")
    bundle = joblib.load(salinan["model"])
    del bundle["hash_latih"]
    joblib.dump(bundle, salinan["model"])
    assert evaluate.main(_args_evaluasi(pelatihan, **salinan)) == evaluate.KELUAR_DATA


def test_evaluate_versi_praproses_model_berubah(pelatihan, tmp_path, capsys):
    salinan = _salin_keluaran(pelatihan, tmp_path / "salinan")
    bundle = joblib.load(salinan["model"])
    bundle["versi_praproses"] = VERSI_PRAPROSES + 1
    joblib.dump(bundle, salinan["model"])
    assert evaluate.main(_args_evaluasi(pelatihan, **salinan)) == evaluate.KELUAR_DATA
    assert "versi praproses berubah" in capsys.readouterr().err


def test_evaluate_versi_praproses_pembagian_berubah(pelatihan, tmp_path, capsys):
    salinan = tmp_path / "p.json"
    mentah = json.loads(pelatihan["pembagian"].read_text(encoding="utf-8"))
    mentah["versi_praproses"] = VERSI_PRAPROSES + 1
    salinan.write_text(json.dumps(mentah), encoding="utf-8")
    assert evaluate.main(_args_evaluasi(pelatihan, pembagian=salinan)) == evaluate.KELUAR_DATA
    assert "versi praproses berubah" in capsys.readouterr().err


def test_evaluate_model_tidak_ada(pelatihan, tmp_path, capsys):
    kode = evaluate.main(_args_evaluasi(pelatihan, model=tmp_path / "tidak_ada.joblib"))
    assert kode == evaluate.KELUAR_DATA
    assert "GAGAL" in capsys.readouterr().err


def test_evaluate_tanpa_pembagian_gagal(pelatihan, tmp_path, capsys):
    kode = evaluate.main(_args_evaluasi(pelatihan, pembagian=tmp_path / "tidak_ada.json"))
    assert kode == evaluate.KELUAR_DATA
    assert "--buat-pembagian" in capsys.readouterr().err


def test_evaluate_konflik_dengan_test_set_dibuang(pelatihan, tmp_path, capsys):
    pembagian = dataset.muat_pembagian(pelatihan["pembagian"])
    teks, label = next((t, k) for t, k in baris_sintetis() if dataset.hash_teks(t) in pembagian.uji)
    lain = next(k for k in dataset.LABEL_VALID if k != label)
    csv_lain = tulis_csv(tmp_path / "konflik.csv", [*baris_sintetis(), (teks, lain)])
    assert evaluate.main(_args_evaluasi(pelatihan, csv=csv_lain)) == 0
    assert "PERINGATAN: 1 baris" in capsys.readouterr().out
