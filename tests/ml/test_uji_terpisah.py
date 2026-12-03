"""Test set uji terpisah: isolasi, tumpang tindih, metrik, penghitung. Data sintetis.

Fokus: contoh set terpisah tidak boleh memengaruhi model, CV, TF-IDF, kalibrasi, maupun
`pembagian.json`; tumpang tindih dengan latih/test utama menghentikan proses; penghitung dan
riwayat SHA mencatat setiap evaluasi dan setiap perubahan berkas.
"""

import csv
import hashlib
import io
import json
from dataclasses import dataclass
from pathlib import Path

import joblib
import numpy as np
import pytest
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.pipeline import Pipeline

from app.ml.model import NAMA_FITUR_KATA, NAMA_LANGKAH_FITUR
from ml import dataset, evaluate, train, uji_terpisah
from ml.dataset import Contoh, ErrorData, ErrorLabel, SetUjiTerpisah
from ml.uji_terpisah import (
    EntriJejak,
    Jejak,
    RiwayatSha,
    TumpangTindihUjiTerpisah,
)
from tests.ml.conftest import (
    KOLOM_LABEL,
    KOLOM_TEKS,
    PETA_LABEL,
    baris_sintetis,
    tulis_csv,
)

PETA_UJI = {"0": "normal", "1": "penipuan", "2": "promo"}
KODE_UJI = {v: k for k, v in PETA_UJI.items()}

# (teks, label, modus). Ditulis sendiri; "waralaba" sengaja muncul dua kali agar masuk
# vocabulary (min_df=2) seandainya set ini ikut dilatih. Tidak ada kelas promo.
BARIS_UJI = [
    ("Pasang aplikasi kurir waralaba resi.apk agar paket Anda bisa dilacak", "penipuan", "apk"),
    ("Undangan hajatan digital, unduh waralaba undangan.apk untuk denah", "penipuan", "apk"),
    ("Lowongan admin online waralaba, setor biaya seragam ke panitia", "penipuan", "lowongan"),
    ("Lowongan pramuniaga resmi, kirim lamaran lewat kantor pos terdekat", "normal", "lowongan"),
    ("Investasi koin waralaba untung dua kali lipat, setor ke penampung", "penipuan", "koin"),
    ("Main slot gacor hari ini, deposit pertama langsung diganda oleh admin", "penipuan", "judi"),
]  # fmt: skip
KATA_PENANDA = "waralaba"


def tulis_csv_uji(path: Path, baris: list[tuple[str, str, str]]) -> Path:
    """CSV set terpisah dengan kolom tambahan `sumber` yang harus diabaikan."""
    with open(path, "w", newline="", encoding="utf-8") as berkas:
        penulis = csv.writer(berkas)
        penulis.writerow(["teks", "label", "modus", "sumber"])
        for teks, label, modus in baris:
            penulis.writerow([teks, KODE_UJI[label], modus, "ditulis sendiri"])
    return path


def spek_uji(path: Path, nama: str = "modus_baru", kelompok: str | None = "modus"):
    return {
        "nama": nama,
        "path": str(path),
        "kolom_teks": "teks",
        "kolom_label": "label",
        **({"kolom_kelompok": kelompok} if kelompok else {}),
        "peta_label": PETA_UJI,
    }


@dataclass
class Lingk:
    dasar: Path
    csv_utama: Path
    csv_uji: Path
    konfigurasi: Path
    dir_model: Path
    pembagian: Path
    jejak: Path

    # `ml.train` tidak menimpa folder yang sudah berisi model (juga lewat --keluaran-model), jadi
    # setiap pelatihan berikutnya memakai folder generasi baru: model, model-1, model-2, ...
    def _generasi(self) -> list[Path]:
        return [self.dir_model, *(self.dir_model.with_name(f"model-{i}") for i in range(1, 20))]

    def _terbaru(self) -> Path:
        ada = [d for d in self._generasi() if (d / "model.joblib").exists()]
        return ada[-1] if ada else self.dir_model

    def _keluaran_baru(self) -> Path:
        ada = [d for d in self._generasi() if (d / "model.joblib").exists()]
        return self._generasi()[len(ada)] if ada else self.dir_model

    @property
    def model(self) -> Path:
        return self._terbaru() / "model.joblib"

    @property
    def metrics(self) -> Path:
        return self._terbaru() / "metrics.json"

    def tulis_konfigurasi(self, *, dengan_uji: bool = True, sumber_tambahan=(), uji=None) -> None:
        sumber = [
            {
                "path": str(self.csv_utama),
                "kolom_teks": KOLOM_TEKS,
                "kolom_label": KOLOM_LABEL,
                "peta_label": PETA_LABEL,
            },
            *sumber_tambahan,
        ]
        isi: dict = {"sumber": sumber}
        if dengan_uji:
            isi["uji_terpisah"] = uji if uji is not None else [spek_uji(self.csv_uji)]
        self.konfigurasi.write_text(json.dumps(isi), encoding="utf-8")

    def args_train(self, *tambahan: str) -> list[str]:
        return [
            "--konfigurasi", str(self.konfigurasi),
            "--keluaran-model", str(self._keluaran_baru()),
            "--pembagian", str(self.pembagian),
            "--jejak-uji-terpisah", str(self.jejak),
            *tambahan,
        ]  # fmt: skip

    def args_evaluate(self, *tambahan: str) -> list[str]:
        return [
            "--konfigurasi", str(self.konfigurasi),
            "--model", str(self.model),
            "--metrics", str(self.metrics),
            "--pembagian", str(self.pembagian),
            "--jejak-uji-terpisah", str(self.jejak),
            *tambahan,
        ]  # fmt: skip

    def metrics_isi(self) -> dict:
        return json.loads(self.metrics.read_text(encoding="utf-8"))

    def jejak_isi(self) -> dict:
        return json.loads(self.jejak.read_text(encoding="utf-8"))


def buat_lingk(dasar: Path, nama: str = "l", dengan_uji: bool = True) -> Lingk:
    akar = dasar / nama
    akar.mkdir()
    lingk = Lingk(
        dasar=akar,
        csv_utama=tulis_csv(akar / "utama.csv", baris_sintetis()),
        csv_uji=tulis_csv_uji(akar / "uji_modus_baru.csv", BARIS_UJI),
        konfigurasi=akar / "konfigurasi.json",
        dir_model=akar / "versi" / "model",  # folder induk bernama `versi`, seperti di repo
        pembagian=akar / "pembagian.json",
        jejak=akar / "uji_terpisah.json",
    )
    lingk.tulis_konfigurasi(dengan_uji=dengan_uji)
    return lingk


@pytest.fixture
def lingk(tmp_path: Path) -> Lingk:
    return buat_lingk(tmp_path)


@pytest.fixture
def terlatih(lingk: Lingk) -> Lingk:
    """Pelatihan pertama dengan set terpisah (membuat pembagian)."""
    assert train.main(lingk.args_train("--buat-pembagian")) == 0
    return lingk


def hash_teks_uji(baris=BARIS_UJI) -> set[str]:
    return {dataset.hash_teks(t) for t, _, _ in baris}


def latih_dan_uji_utama(lingk: Lingk) -> tuple[list[Contoh], list[Contoh]]:
    data = dataset.hapus_duplikat(
        dataset.muat_csv(lingk.csv_utama, KOLOM_TEKS, KOLOM_LABEL, PETA_LABEL)
    ).contoh
    return dataset.terapkan_pembagian(data, dataset.muat_pembagian(lingk.pembagian))


# --- konfigurasi dan pembacaan CSV --------------------------------------------------------


def test_tanpa_kunci_uji_terpisah_perilaku_lama_tetap(tmp_path):
    lingk = buat_lingk(tmp_path, dengan_uji=False)
    assert dataset.muat_uji_terpisah_konfigurasi(lingk.konfigurasi) == []
    assert train.main(lingk.args_train("--buat-pembagian")) == 0
    assert "uji_terpisah" not in lingk.metrics_isi()
    assert not lingk.jejak.exists()
    assert evaluate.main(lingk.args_evaluate()) == 0
    assert not lingk.jejak.exists()


def test_konfigurasi_uji_terpisah_dimuat_dan_kelompok_opsional(lingk):
    lingk.tulis_konfigurasi(
        uji=[spek_uji(lingk.csv_uji), spek_uji(lingk.csv_uji, nama="lain", kelompok=None)]
    )
    hasil = dataset.muat_uji_terpisah_konfigurasi(lingk.konfigurasi)
    assert [h.nama for h in hasil] == ["modus_baru", "lain"]
    assert hasil[0].kolom_kelompok == "modus" and hasil[1].kolom_kelompok is None
    assert hasil[0].peta_label == PETA_UJI and hasil[0].path == lingk.csv_uji


def test_konfigurasi_uji_terpisah_tidak_valid(lingk):
    lingk.tulis_konfigurasi(uji=[spek_uji(lingk.csv_uji), spek_uji(lingk.csv_uji)])
    with pytest.raises(ErrorData, match="unik"):
        dataset.muat_uji_terpisah_konfigurasi(lingk.konfigurasi)
    lingk.tulis_konfigurasi(uji=[{"nama": "x", "path": "p.csv"}])
    with pytest.raises(ErrorData, match="tidak valid"):
        dataset.muat_uji_terpisah_konfigurasi(lingk.konfigurasi)
    lingk.tulis_konfigurasi(uji=[{**spek_uji(lingk.csv_uji), "peta_label": {"1": "spam"}}])
    with pytest.raises(ErrorLabel, match="tidak dikenal"):
        dataset.muat_uji_terpisah_konfigurasi(lingk.konfigurasi)


def test_mode_csv_tunggal_tidak_punya_set_terpisah(csv_sintetis):
    import argparse

    parser = argparse.ArgumentParser()
    dataset.tambah_argumen_data(parser)
    args = parser.parse_args(["--csv", str(csv_sintetis)])
    assert dataset.uji_terpisah_dari_args(args) == []
    assert args.jejak_uji_terpisah == dataset.PATH_JEJAK_UJI_TERPISAH_DEFAULT


def test_sumber_latih_menerima_kolom_tambahan(lingk):
    """CSV latih berkolom `modus` dan `sumber` dibaca tanpa error; kolom itu diabaikan."""
    lingk.tulis_konfigurasi(
        dengan_uji=False,
        sumber_tambahan=[
            {
                "path": str(lingk.csv_uji),
                "kolom_teks": "teks",
                "kolom_label": "label",
                "peta_label": PETA_UJI,
            }
        ],
    )
    contoh = dataset.muat_semua(dataset.muat_konfigurasi(lingk.konfigurasi))
    assert len(contoh) == len(baris_sintetis()) + len(BARIS_UJI)
    assert Contoh(BARIS_UJI[0][0], "penipuan") in contoh


def test_nomor_baris_fisik_dengan_baris_kosong_dan_teks_multibaris():
    isi = 'teks,label,modus\nsatu,1,a\n\n"dua\nbaris",1,b\ntiga,0,c\n'
    baris = dataset.urai_csv(
        io.StringIO(isi, newline=""), "x.csv", "teks", "label", PETA_UJI, "modus"
    )
    assert [b.nomor for b in baris] == [2, 4, 6]  # baris kosong dan teks multi-baris dihitung
    assert [b.kelompok for b in baris] == ["a", "b", "c"]
    assert baris[1].contoh.teks == "dua\nbaris"


def test_teks_kosong_melaporkan_nomor_baris_fisik():
    isi = 'teks,label\nsatu,1\n\n"  ",1\n'
    with pytest.raises(ErrorData, match=r"baris: \[4\]"):
        dataset.urai_csv(io.StringIO(isi, newline=""), "x.csv", "teks", "label", PETA_UJI)


# --- isolasi -------------------------------------------------------------------------------


def _vocab_kata(pipeline) -> set[str]:
    fitur = pipeline.named_steps[NAMA_LANGKAH_FITUR]
    return set(dict(fitur.transformer_list)[NAMA_FITUR_KATA].vocabulary_)


def test_set_terpisah_tidak_memengaruhi_model_cv_test_maupun_pembagian(tmp_path):
    """Latih dengan dan tanpa set terpisah pada data utama yang sama: hasilnya identik."""
    tanpa = buat_lingk(tmp_path, "tanpa", dengan_uji=False)
    dengan = buat_lingk(tmp_path, "dengan")
    assert train.main(tanpa.args_train("--buat-pembagian")) == 0
    assert train.main(dengan.args_train("--buat-pembagian")) == 0

    a, b = tanpa.metrics_isi(), dengan.metrics_isi()
    for bagian in [
        "algoritma", "cv", "test", "jumlah_data", "near_duplikat_uji", "hash_dataset",
        "hash_test_set", "jumlah_evaluasi_test", "versi_kunci", "duplikat_dibuang",
        "konflik_dibuang", "rasio_uji_aktual",
    ]:  # fmt: skip
        assert a[bagian] == b[bagian], bagian
    assert "uji_terpisah" not in a and set(b["uji_terpisah"]) == {"modus_baru"}
    assert tanpa.pembagian.read_bytes() == dengan.pembagian.read_bytes()

    bundle_a, bundle_b = joblib.load(tanpa.model), joblib.load(dengan.model)
    assert bundle_a["hash_latih"] == bundle_b["hash_latih"]
    assert set(bundle_b["hash_latih"]).isdisjoint(hash_teks_uji())
    assert _vocab_kata(bundle_a["pipeline"]) == _vocab_kata(bundle_b["pipeline"])
    assert KATA_PENANDA not in _vocab_kata(bundle_b["pipeline"])
    teks_cek = [t for t, _, _ in BARIS_UJI] + [t for t, _ in baris_sintetis()]
    assert np.array_equal(
        bundle_a["pipeline"].predict_proba(teks_cek), bundle_b["pipeline"].predict_proba(teks_cek)
    )

    pembagian = dataset.muat_pembagian(dengan.pembagian)
    assert hash_teks_uji().isdisjoint(pembagian.uji)
    assert hash_teks_uji().isdisjoint(pembagian.hash_latih)


def test_uji_kepekaan_set_di_sumber_latih_memang_mengubah_model(tmp_path):
    """Kontrol: bila set yang sama dimasukkan lewat `sumber`, vocabulary berubah. Ini yang
    membuat test isolasi di atas bermakna (bukan lulus karena data terlalu kecil)."""
    lingk = buat_lingk(tmp_path, "kontrol", dengan_uji=False)
    lingk.tulis_konfigurasi(
        dengan_uji=False,
        sumber_tambahan=[
            {
                "path": str(lingk.csv_uji),
                "kolom_teks": "teks",
                "kolom_label": "label",
                "peta_label": PETA_UJI,
            }
        ],
    )
    assert train.main(lingk.args_train("--buat-pembagian")) == 0
    assert KATA_PENANDA in _vocab_kata(joblib.load(lingk.model)["pipeline"])


def test_set_terpisah_tidak_pernah_dilihat_proses_fit(lingk, monkeypatch):
    """Semua dokumen yang masuk Pipeline.fit dan TF-IDF (CV, model akhir, near-duplikat) bebas
    dari contoh set terpisah."""
    terlihat: list[str] = []
    asli_fit = Pipeline.fit
    asli_tfidf_fit = TfidfVectorizer.fit
    asli_tfidf_ft = TfidfVectorizer.fit_transform

    def fit_pipeline(self, X, y=None, **kw):  # noqa: N803
        terlihat.extend(X)
        return asli_fit(self, X, y, **kw)

    def fit_tfidf(self, raw_documents, y=None):
        terlihat.extend(raw_documents)
        return asli_tfidf_fit(self, raw_documents, y)

    def fit_transform_tfidf(self, raw_documents, y=None):
        terlihat.extend(raw_documents)
        return asli_tfidf_ft(self, raw_documents, y)

    monkeypatch.setattr(Pipeline, "fit", fit_pipeline)
    monkeypatch.setattr(TfidfVectorizer, "fit", fit_tfidf)
    monkeypatch.setattr(TfidfVectorizer, "fit_transform", fit_transform_tfidf)
    assert train.main(lingk.args_train("--buat-pembagian")) == 0
    assert terlihat  # spy memang terpasang
    assert {dataset.hash_teks(t) for t in terlihat}.isdisjoint(hash_teks_uji())


def test_set_terpisah_tidak_terpengaruh_perluas_uji(lingk, tmp_path):
    assert train.main(lingk.args_train("--buat-pembagian")) == 0
    tambahan = tulis_csv(
        tmp_path / "tambahan.csv",
        [
            (f"transfer biaya admin agar hadiah cair kode{c}{d}", "penipuan")
            for c in "abc"
            for d in "xyz"
        ]
        + [(f"sampai jumpa di rumah kode{c}{d}", "normal") for c in "abc" for d in "xyz"]
        + [(f"diskon belanja akhir pekan kode{c}{d}", "promo") for c in "abc" for d in "xyz"],
    )
    lingk.tulis_konfigurasi(
        sumber_tambahan=[
            {
                "path": str(tambahan),
                "kolom_teks": KOLOM_TEKS,
                "kolom_label": KOLOM_LABEL,
                "peta_label": PETA_LABEL,
            }
        ]
    )
    sebelum = dataset.muat_pembagian(lingk.pembagian)
    assert train.main(lingk.args_train("--perluas-uji")) == 0
    sesudah = dataset.muat_pembagian(lingk.pembagian)
    assert sesudah.versi_kunci == sebelum.versi_kunci + 1  # perluasan memang terjadi
    assert hash_teks_uji().isdisjoint(sesudah.uji)
    assert hash_teks_uji().isdisjoint(sesudah.hash_latih)


# --- tumpang tindih -------------------------------------------------------------------------


def _tulis_uji_dengan(lingk: Lingk, *teks_label: tuple[str, str]) -> None:
    """Set terpisah = baris asli + contoh bocor di akhir (baris CSV: 2 + jumlah baris asli)."""
    baris = [*BARIS_UJI, *[(t, lb, "bocor") for t, lb in teks_label]]
    tulis_csv_uji(lingk.csv_uji, baris)


def _snapshot(lingk: Lingk) -> dict[str, bytes]:
    return {
        n: p.read_bytes() for n, p in [("pembagian", lingk.pembagian), ("metrics", lingk.metrics)]
    }


def test_tumpang_tindih_dengan_test_set_utama_menghentikan_proses(terlatih, capsys):
    _, uji = latih_dan_uji_utama(terlatih)
    bocor = uji[0]
    _tulis_uji_dengan(terlatih, ("  " + bocor.teks.upper() + "  ", bocor.label))  # beda huruf
    sebelum = _snapshot(terlatih)
    jejak_sebelum = terlatih.jejak.read_bytes()
    capsys.readouterr()

    assert train.main(terlatih.args_train()) == 2
    galat = capsys.readouterr().err
    baris_bocor = 2 + len(BARIS_UJI)
    assert "modus_baru" in galat and "test set utama" in galat
    assert "1 contoh" in galat and f"baris CSV: {baris_bocor}" in galat
    # Tidak ada evaluasi, model, atau penghitung yang berubah.
    assert _snapshot(terlatih) == sebelum
    assert terlatih.jejak.read_bytes() == jejak_sebelum


def test_tumpang_tindih_dengan_latih_menghentikan_proses(terlatih, capsys):
    latih, _ = latih_dan_uji_utama(terlatih)
    _tulis_uji_dengan(terlatih, (latih[0].teks, latih[0].label), (latih[1].teks, latih[1].label))
    capsys.readouterr()
    assert train.main(terlatih.args_train()) == 2
    galat = capsys.readouterr().err
    n = 2 + len(BARIS_UJI)
    assert "2 contoh" in galat and "data latih/sumber" in galat
    assert f"baris CSV: {n}, {n + 1}" in galat


def test_tumpang_tindih_dengan_baris_sumber_yang_dibuang_dedup_juga_ditolak(lingk, capsys):
    """Teks yang dibuang saat dedup (konflik label di data utama) tetap dianggap data sumber."""
    konflik = baris_sintetis()[-1][0]  # PROMO[0] berlabel penipuan dan promo
    _tulis_uji_dengan(lingk, (konflik, "promo"))
    assert train.main(lingk.args_train("--buat-pembagian")) == 2
    galat = capsys.readouterr().err
    assert "data latih/sumber" in galat and "modus_baru" in galat
    assert not lingk.model.exists() and not lingk.jejak.exists()


def test_pesan_tumpang_tindih_membatasi_baris_dan_menyebut_sisanya(lingk):
    siap = uji_terpisah.muat_set(dataset.muat_uji_terpisah_konfigurasi(lingk.konfigurasi)[0])
    semua = {d.hash for d in siap.data}
    with pytest.raises(TumpangTindihUjiTerpisah, match=r"6 contoh.*baris CSV: 2, 3, 4, 5, 6, 7"):
        uji_terpisah.periksa_tumpang_tindih(siap, hash_latih=semua, hash_uji_utama=set())
    banyak = [(f"pesan palsu nomor huruf{chr(97 + i)}{chr(97 + i * 3 % 26)}", "penipuan", "m")
              for i in range(15)]  # fmt: skip
    tulis_csv_uji(lingk.csv_uji, banyak)
    siap = uji_terpisah.muat_set(dataset.muat_uji_terpisah_konfigurasi(lingk.konfigurasi)[0])
    with pytest.raises(
        TumpangTindihUjiTerpisah, match=r"2, 3, 4, 5, 6, 7, 8, 9, 10, 11 dan 5 lainnya"
    ):
        uji_terpisah.periksa_tumpang_tindih(
            siap, hash_latih={d.hash for d in siap.data}, hash_uji_utama=set()
        )


def test_evaluate_menolak_tumpang_tindih_tanpa_menaikkan_penghitung(terlatih, capsys):
    _, uji = latih_dan_uji_utama(terlatih)
    _tulis_uji_dengan(terlatih, (uji[1].teks, uji[1].label))
    pembagian_sebelum = terlatih.pembagian.read_bytes()
    jejak_sebelum = terlatih.jejak.read_bytes()
    assert evaluate.main(terlatih.args_evaluate()) == evaluate.KELUAR_DATA
    assert "test set utama" in capsys.readouterr().err
    assert terlatih.pembagian.read_bytes() == pembagian_sebelum
    assert terlatih.jejak.read_bytes() == jejak_sebelum


def test_dedup_dalam_set_dan_konflik_label(lingk, capsys):
    tulis_csv_uji(
        lingk.csv_uji,
        [*BARIS_UJI, (" " + BARIS_UJI[0][0].upper(), "penipuan", "apk")],  # duplikat, label sama
    )
    spek = dataset.muat_uji_terpisah_konfigurasi(lingk.konfigurasi)[0]
    siap = uji_terpisah.muat_set(spek)
    assert siap.duplikat_dibuang == 1 and len(siap.data) == len(BARIS_UJI)
    assert siap.data[0].nomor == 2  # yang pertama dipertahankan

    tulis_csv_uji(lingk.csv_uji, [*BARIS_UJI, (BARIS_UJI[0][0], "normal", "apk")])  # label konflik
    with pytest.raises(ErrorData, match=r"modus_baru.*bertentangan.*baris CSV: 2, 8"):
        uji_terpisah.muat_set(spek)
    assert train.main(lingk.args_train("--buat-pembagian")) == 2
    assert "bertentangan" in capsys.readouterr().err


def test_berkas_hilang_kolom_hilang_dan_set_kosong(lingk, capsys):
    spek = dataset.muat_uji_terpisah_konfigurasi(lingk.konfigurasi)[0]
    lingk.csv_uji.unlink()
    with pytest.raises(ErrorData, match="modus_baru.*tidak bisa dibaca"):
        uji_terpisah.muat_set(spek)
    tulis_csv_uji(lingk.csv_uji, BARIS_UJI)
    lingk.tulis_konfigurasi(uji=[{**spek_uji(lingk.csv_uji), "kolom_kelompok": "tidak_ada"}])
    assert train.main(lingk.args_train("--buat-pembagian")) == 2
    assert "kolom 'tidak_ada'" in capsys.readouterr().err
    lingk.csv_uji.write_text("teks,label,modus\n", encoding="utf-8")
    with pytest.raises(ErrorData, match="kosong"):
        uji_terpisah.muat_set(spek)


# --- evaluasi dan metrik --------------------------------------------------------------------


class PenebakAturan:
    """Pipeline tiruan: 'apk' -> penipuan, 'diskon' -> promo, lainnya normal."""

    def predict(self, teks: list[str]) -> list[str]:
        return ["penipuan" if "apk" in t else "promo" if "diskon" in t else "normal" for t in teks]


def _siap_tangan(baris, kelompok="modus"):
    spek = SetUjiTerpisah(
        "uji", Path("uji.csv"), "teks", "label", PETA_UJI, kolom_kelompok=kelompok
    )
    data = tuple(
        uji_terpisah.ContohTerpisah(
            Contoh(t, lb), n + 2, m if kelompok else None, dataset.hash_teks(t)
        )
        for n, (t, lb, m) in enumerate(baris)
    )
    return uji_terpisah.SetSiap(spek, data, "a" * 64, duplikat_dibuang=2)


LATIH_KECIL = [
    Contoh("transfer pulsa sekarang juga ya", "penipuan"),
    Contoh("transfer pulsa sekarang juga ya bu", "penipuan"),
    Contoh("rapat besok pagi di ruang kuliah", "normal"),
    Contoh("rapat besok pagi di ruang dosen", "normal"),
]


def test_metrik_dan_per_kelompok_dihitung_tangan():
    baris = [
        ("pasang resi apk sekarang", "penipuan", "apk"),  # penipuan -> penipuan
        ("unduh undangan apk segera", "penipuan", "apk"),  # penipuan -> penipuan
        ("lowongan bayar biaya daftar dulu", "penipuan", "lowongan"),  # -> normal (salah)
        ("lowongan resmi kirim lamaran", "normal", "lowongan"),  # normal -> normal
        ("lowongan setor seragam dulu", "penipuan", "lowongan"),  # -> normal (salah)
        ("diskon belanja akhir pekan", "promo", "promosi"),  # promo -> promo
    ]
    hasil = uji_terpisah.evaluasi_set(_siap_tangan(baris), PenebakAturan(), LATIH_KECIL, 7, 9)
    assert hasil["jumlah_evaluasi"] == 7 and hasil["sha256_berkas"] == "a" * 64
    assert hasil["total_evaluasi_semua_versi"] == 9
    assert hasil["jumlah_per_kelas"] == {"normal": 1, "penipuan": 4, "promo": 1, "total": 6}
    assert hasil["duplikat_dibuang"] == 2
    assert hasil["accuracy"] == pytest.approx(4 / 6)
    assert hasil["recall_penipuan"] == pytest.approx(0.5)
    assert hasil["f1_macro"] == pytest.approx((0.5 + 2 / 3 + 1.0) / 3)
    assert hasil["kelas_tanpa_dukungan"] == []
    assert hasil["confusion_matrix"]["matriks"] == [[1, 0, 0], [2, 2, 0], [0, 0, 1]]
    assert hasil["confusion_matrix"]["urutan_label"] == list(dataset.LABEL_VALID)
    assert hasil["per_kelas"]["penipuan"] == {
        "presisi": 1.0, "recall": 0.5, "f1": pytest.approx(2 / 3), "dukungan": 4,
    }  # fmt: skip
    assert hasil["per_kelompok"] == {
        "apk": {"jumlah": 2, "benar": 2, "label_mayoritas": "penipuan",
                "prediksi": {"penipuan": 2}},
        "lowongan": {"jumlah": 3, "benar": 1, "label_mayoritas": "penipuan",
                     "prediksi": {"normal": 3}},
        "promosi": {"jumlah": 1, "benar": 1, "label_mayoritas": "promo",
                    "prediksi": {"promo": 1}},
    }  # fmt: skip
    # Format `per_kelas` dan `confusion_matrix` identik dengan `test` (hitung_metrik).
    kontrol = evaluate.hitung_metrik(PenebakAturan(), [Contoh(t, lb) for t, lb, _ in baris])
    assert hasil["per_kelas"] == kontrol["per_kelas"]
    assert hasil["confusion_matrix"] == kontrol["confusion_matrix"]
    assert set(hasil["near_duplikat_latih"]) >= {"ambang", "jumlah", "jumlah_uji", "persen"}
    assert hasil["near_duplikat_latih"]["ambang"] == 0.9
    assert hasil["near_duplikat_latih"]["jumlah_uji"] == 6


def test_tanpa_penipuan_recall_none_dan_kelas_tanpa_dukungan():
    baris = [("rapat apk", "normal", "x"), ("diskon besar", "promo", "y")]
    hasil = uji_terpisah.evaluasi_set(_siap_tangan(baris), PenebakAturan(), LATIH_KECIL, 1, 1)
    assert hasil["recall_penipuan"] is None
    assert hasil["kelas_tanpa_dukungan"] == ["penipuan"]
    # F1 macro memakai tiga kelas (seperti `test`); versi berdukungan hanya kelas yang ada.
    assert hasil["f1_macro"] < hasil["f1_macro_kelas_berdukungan"]


def test_tanpa_kolom_kelompok_per_kelompok_kosong_dan_kelompok_kosong_diberi_nama():
    baris = [("pasang apk", "penipuan", "")]
    hasil = uji_terpisah.evaluasi_set(
        _siap_tangan(baris, kelompok=None), PenebakAturan(), LATIH_KECIL, 1, 1
    )
    assert hasil["per_kelompok"] == {}
    hasil = uji_terpisah.evaluasi_set(_siap_tangan(baris), PenebakAturan(), LATIH_KECIL, 1, 1)
    assert list(hasil["per_kelompok"]) == [uji_terpisah.KELOMPOK_KOSONG]


def test_metrics_json_uji_terpisah_lengkap_dan_test_utama_tidak_berubah(terlatih):
    m = terlatih.metrics_isi()
    hasil = m["uji_terpisah"]["modus_baru"]
    assert set(hasil) == {
        "berkas", "sha256_berkas", "jumlah_evaluasi", "total_evaluasi_semua_versi",
        "jumlah_per_kelas", "duplikat_dibuang",
        "accuracy", "f1_macro", "f1_macro_kelas_berdukungan", "kelas_tanpa_dukungan",
        "recall_penipuan", "per_kelas", "confusion_matrix", "per_kelompok", "near_duplikat_latih",
    }  # fmt: skip
    assert hasil["jumlah_evaluasi"] == 1
    assert hasil["jumlah_per_kelas"] == {"normal": 1, "penipuan": 5, "promo": 0, "total": 6}
    assert hasil["kelas_tanpa_dukungan"] == ["promo"]
    assert hasil["sha256_berkas"] == hashlib.sha256(terlatih.csv_uji.read_bytes()).hexdigest()
    assert set(hasil["per_kelompok"]) == {"apk", "lowongan", "koin", "judi"}
    assert hasil["per_kelompok"]["apk"]["jumlah"] == 2
    assert sum(k["jumlah"] for k in hasil["per_kelompok"].values()) == 6
    assert sum(sum(b) for b in hasil["confusion_matrix"]["matriks"]) == 6
    # Bentuk kunci `test` tidak berubah.
    assert set(m["test"]) == {"accuracy", "f1_macro", "per_kelas", "confusion_matrix"}
    assert m["jumlah_evaluasi_test"] == 1
    assert m["near_duplikat_uji"]["jumlah_uji"] == m["jumlah_data"]["uji"]["total"]


# --- penghitung dan jejak --------------------------------------------------------------------


def test_penghitung_naik_setiap_evaluasi_dan_sha_baru_memindahkan_ke_riwayat(terlatih):
    sha_awal = terlatih.jejak_isi()["set"]["modus_baru"]["sha256_berkas"]
    assert terlatih.jejak_isi() == {
        "versi_skema": 1,
        "set": {
            "modus_baru": {
                "sha256_berkas": sha_awal,
                "jumlah_evaluasi": 1,
                "total_evaluasi_semua_versi": 1,
                "riwayat": [],
            }
        },
    }
    assert evaluate.main(terlatih.args_evaluate()) == 0
    assert terlatih.jejak_isi()["set"]["modus_baru"]["jumlah_evaluasi"] == 2
    assert train.main(terlatih.args_train()) == 0
    assert terlatih.jejak_isi()["set"]["modus_baru"]["jumlah_evaluasi"] == 3
    assert terlatih.metrics_isi()["uji_terpisah"]["modus_baru"]["jumlah_evaluasi"] == 3

    # Berkas set diubah (contoh baru yang tidak bocor): entri lama pindah ke riwayat.
    tulis_csv_uji(
        terlatih.csv_uji,
        [*BARIS_UJI, ("Hadiah pulsa gratis lewat tautan arisan palsu", "penipuan", "koin")],
    )
    sha_baru = hashlib.sha256(terlatih.csv_uji.read_bytes()).hexdigest()
    assert sha_baru != sha_awal
    assert train.main(terlatih.args_train()) == 0
    entri = terlatih.jejak_isi()["set"]["modus_baru"]
    assert entri == {
        "sha256_berkas": sha_baru,
        "jumlah_evaluasi": 1,  # mulai dari 0, naik satu untuk evaluasi ini
        "total_evaluasi_semua_versi": 4,
        "riwayat": [{"sha256_berkas": sha_awal, "jumlah_evaluasi": 3}],
    }
    assert terlatih.metrics_isi()["uji_terpisah"]["modus_baru"]["jumlah_evaluasi"] == 1
    assert evaluate.main(terlatih.args_evaluate()) == 0
    assert terlatih.jejak_isi()["set"]["modus_baru"]["jumlah_evaluasi"] == 2
    assert terlatih.jejak_isi()["set"]["modus_baru"]["riwayat"] == entri["riwayat"]


def test_jejak_tidak_memuat_teks(terlatih):
    mentah = terlatih.jejak.read_text(encoding="utf-8")
    for teks, _, modus in BARIS_UJI:
        assert teks not in mentah and (modus not in mentah)


def test_evaluate_berkas_set_berubah_sejak_pelatihan_gagal_tetapi_tercatat(terlatih, capsys):
    tulis_csv_uji(
        terlatih.csv_uji,
        [*BARIS_UJI, ("Hadiah pulsa gratis lewat tautan arisan palsu", "penipuan", "koin")],
    )
    capsys.readouterr()
    assert evaluate.main(terlatih.args_evaluate()) == evaluate.KELUAR_METRIK
    assert "berubah sejak model dilatih" in capsys.readouterr().out
    entri = terlatih.jejak_isi()["set"]["modus_baru"]
    assert entri["jumlah_evaluasi"] == 1 and len(entri["riwayat"]) == 1


def test_evaluate_metrik_set_terpisah_diubah_terdeteksi(terlatih, capsys):
    isi = terlatih.metrics_isi()
    isi["uji_terpisah"]["modus_baru"]["accuracy"] = 0.123456
    terlatih.metrics.write_text(json.dumps(isi), encoding="utf-8")
    assert evaluate.main(terlatih.args_evaluate()) == evaluate.KELUAR_METRIK
    assert "berbeda dari metrics.json" in capsys.readouterr().out


def test_evaluate_set_belum_ada_di_metrics_hanya_dilaporkan(tmp_path, capsys):
    lingk = buat_lingk(tmp_path, dengan_uji=False)
    assert train.main(lingk.args_train("--buat-pembagian")) == 0
    lingk.tulis_konfigurasi()  # set ditambahkan setelah model dilatih
    assert evaluate.main(lingk.args_evaluate()) == 0
    keluar = capsys.readouterr().out
    assert "hanya dilaporkan" in keluar and "modus_baru" in keluar
    assert lingk.jejak_isi()["set"]["modus_baru"]["jumlah_evaluasi"] == 1


def test_tanpa_test_tidak_memuat_atau_mengevaluasi_set_terpisah(lingk, monkeypatch, capsys):
    def terlarang(*a, **k):
        raise AssertionError("set terpisah tidak boleh dimuat atau dievaluasi pada --tanpa-test")

    monkeypatch.setattr(train, "siapkan_uji_terpisah", terlarang)
    monkeypatch.setattr(train, "evaluasi_semua", terlarang)
    monkeypatch.setattr(train, "simpan_jejak", terlarang)
    monkeypatch.setattr(uji_terpisah, "muat_set", terlarang)
    monkeypatch.setattr(uji_terpisah, "evaluasi_set", terlarang)
    assert train.main(lingk.args_train("--buat-pembagian", "--tanpa-test")) == 0
    hasil = json.loads(capsys.readouterr().out)
    assert "uji_terpisah" not in hasil and "test" not in hasil
    assert not lingk.jejak.exists() and not lingk.dir_model.exists()
    # Berkas set bahkan tidak perlu ada.
    lingk.csv_uji.unlink()
    assert train.main(lingk.args_train("--tanpa-test")) == 0
    assert not lingk.jejak.exists()


def test_jejak_diperlukan_jika_set_dikonfigurasi(lingk):
    spek = dataset.muat_uji_terpisah_konfigurasi(lingk.konfigurasi)
    mentah = [Contoh(t, k) for t, k in baris_sintetis()]
    with pytest.raises(ErrorData, match="path_jejak_uji_terpisah"):
        train.jalankan_pelatihan(
            mentah,
            dir_model=lingk.dir_model,
            path_pembagian=lingk.pembagian,
            buat_pembagian=True,
            uji_terpisah=spek,
        )


# --- unit jejak ------------------------------------------------------------------------------


def test_catat_evaluasi_terpisah_unit():
    j0 = Jejak()
    j1 = uji_terpisah.catat_evaluasi_terpisah(j0, "a", "s1")
    j2 = uji_terpisah.catat_evaluasi_terpisah(j1, "a", "s1")
    j3 = uji_terpisah.catat_evaluasi_terpisah(j2, "a", "s2")
    j4 = uji_terpisah.catat_evaluasi_terpisah(j3, "b", "t1")
    assert j0 == Jejak()  # tidak mengubah masukan
    assert j2.entri["a"] == EntriJejak("s1", 2)
    assert j3.entri["a"] == EntriJejak("s2", 1, (RiwayatSha("s1", 2),))
    assert j4.entri["b"] == EntriJejak("t1", 1) and j4.entri["a"] == j3.entri["a"]


def test_simpan_jejak_menolak_pengurangan_dan_perubahan_diam_diam(tmp_path):
    path = tmp_path / "j.json"
    kosong = Jejak()
    satu = uji_terpisah.catat_evaluasi_terpisah(kosong, "a", "s1")
    uji_terpisah.simpan_jejak(path, kosong, satu)
    dua = uji_terpisah.catat_evaluasi_terpisah(satu, "a", "s1")
    with pytest.raises(ErrorData, match="berubah di disk"):
        uji_terpisah.simpan_jejak(path, kosong, dua)  # `lama` bukan keadaan di disk
    with pytest.raises(ErrorData, match="ditolak"):
        uji_terpisah.simpan_jejak(path, satu, kosong)  # set hilang
    mundur = Jejak({"a": EntriJejak("s1", 0)})
    with pytest.raises(ErrorData, match="ditolak"):
        uji_terpisah.simpan_jejak(path, satu, mundur)  # penghitung turun
    tanpa_riwayat = Jejak({"a": EntriJejak("s2", 1)})
    with pytest.raises(ErrorData, match="ditolak"):
        uji_terpisah.simpan_jejak(path, satu, tanpa_riwayat)  # SHA ganti tanpa riwayat
    uji_terpisah.simpan_jejak(path, satu, dua)
    assert uji_terpisah.muat_jejak(path) == dua
    assert not list(tmp_path.glob("*.tmp"))


def test_muat_jejak_rusak_error(tmp_path):
    assert uji_terpisah.muat_jejak(tmp_path / "tidak_ada.json") == Jejak()
    for isi in ["{", "[]", '{"versi_skema": 2, "set": {}}', '{"versi_skema": 1}',
                '{"versi_skema": 1, "set": {"a": {"sha256_berkas": "x", "jumlah_evaluasi": -1,'
                ' "riwayat": []}}}']:  # fmt: skip
        path = tmp_path / "rusak.json"
        path.write_text(isi, encoding="utf-8")
        with pytest.raises(ErrorData):
            uji_terpisah.muat_jejak(path)


def test_jejak_rusak_menghentikan_pelatihan_sebelum_cv(terlatih, monkeypatch, capsys):
    terlatih.jejak.write_text("{rusak", encoding="utf-8")

    def terlarang(*a, **k):
        raise AssertionError("CV tidak boleh jalan bila jejak rusak")

    monkeypatch.setattr(train, "bandingkan_algoritma", terlarang)
    assert train.main(terlatih.args_train()) == 2
    assert "jejak uji terpisah tidak valid" in capsys.readouterr().err


# --- A -> B -> A -----------------------------------------------------------------------------


def test_catat_a_b_a_melanjutkan_hitungan_lama_unit():
    j = Jejak()
    for sha in ["A", "A", "B", "A"]:
        j = uji_terpisah.catat_evaluasi_terpisah(j, "x", sha)
    e = j.entri["x"]
    assert e == EntriJejak("A", 3, (RiwayatSha("B", 1),))  # A dilanjutkan dari 2, bukan 0
    assert e.total_evaluasi_semua_versi == 4
    j = uji_terpisah.catat_evaluasi_terpisah(j, "x", "B")
    assert j.entri["x"] == EntriJejak("B", 2, (RiwayatSha("A", 3),))
    assert j.entri["x"].total_evaluasi_semua_versi == 5


def test_a_b_a_lewat_train_dan_total_di_metrics(terlatih):
    ubah = [*BARIS_UJI, ("Hadiah pulsa gratis lewat tautan arisan palsu", "penipuan", "koin")]
    sha_a = hashlib.sha256(terlatih.csv_uji.read_bytes()).hexdigest()
    tulis_csv_uji(terlatih.csv_uji, ubah)  # B
    sha_b = hashlib.sha256(terlatih.csv_uji.read_bytes()).hexdigest()
    assert train.main(terlatih.args_train()) == 0
    tulis_csv_uji(terlatih.csv_uji, BARIS_UJI)  # kembali ke A (byte sama)
    assert hashlib.sha256(terlatih.csv_uji.read_bytes()).hexdigest() == sha_a
    assert train.main(terlatih.args_train()) == 0
    entri = terlatih.jejak_isi()["set"]["modus_baru"]
    assert entri == {
        "sha256_berkas": sha_a,
        "jumlah_evaluasi": 2,  # dilanjutkan dari 1, bukan mulai dari 0
        "total_evaluasi_semua_versi": 3,
        "riwayat": [{"sha256_berkas": sha_b, "jumlah_evaluasi": 1}],
    }
    hasil = terlatih.metrics_isi()["uji_terpisah"]["modus_baru"]
    assert (hasil["jumlah_evaluasi"], hasil["total_evaluasi_semua_versi"]) == (2, 3)
    # evaluate (A aktif, cocok dengan metrics) tetap lulus; penghitung tidak dibandingkan.
    assert evaluate.main(terlatih.args_evaluate()) == 0
    assert terlatih.jejak_isi()["set"]["modus_baru"]["total_evaluasi_semua_versi"] == 4


def test_simpan_jejak_menerima_a_b_a_dan_menolak_riwayat_yang_dihapus(tmp_path):
    path = tmp_path / "j.json"
    j = Jejak()
    for sha in ["A", "B"]:
        baru = uji_terpisah.catat_evaluasi_terpisah(j, "x", sha)
        uji_terpisah.simpan_jejak(path, j, baru)
        j = baru
    kembali = uji_terpisah.catat_evaluasi_terpisah(j, "x", "A")
    uji_terpisah.simpan_jejak(path, j, kembali)  # A -> B -> A sah
    hilang = Jejak({"x": EntriJejak("A", 5)})  # riwayat B dihapus
    with pytest.raises(ErrorData, match="ditolak"):
        uji_terpisah.simpan_jejak(path, kembali, hilang)


def test_total_di_jejak_yang_diubah_tangan_ditolak(terlatih):
    isi = terlatih.jejak_isi()
    isi["set"]["modus_baru"]["total_evaluasi_semua_versi"] = 0
    terlatih.jejak.write_text(json.dumps(isi), encoding="utf-8")
    with pytest.raises(ErrorData, match="tidak cocok"):
        uji_terpisah.muat_jejak(terlatih.jejak)


# --- jejak hilang ----------------------------------------------------------------------------


def test_jejak_hilang_padahal_metrics_punya_hasil_menghentikan_train(terlatih, capsys):
    terlatih.jejak.unlink()
    metrics_sebelum = terlatih.metrics.read_bytes()
    pembagian_sebelum = terlatih.pembagian.read_bytes()
    capsys.readouterr()
    assert train.main(terlatih.args_train()) == 2
    galat = capsys.readouterr().err
    assert "modus_baru" in galat and "git restore" in galat and "git checkout" in galat
    assert not terlatih.jejak.exists()  # tidak dibuat ulang dari nol
    assert terlatih.metrics.read_bytes() == metrics_sebelum
    assert terlatih.pembagian.read_bytes() == pembagian_sebelum


def test_jejak_tanpa_nama_set_padahal_metrics_punya_hasil_menghentikan_train_dan_evaluate(
    terlatih, capsys
):
    terlatih.jejak.write_text(json.dumps(Jejak().ke_dict()), encoding="utf-8")
    pembagian_sebelum = terlatih.pembagian.read_bytes()
    capsys.readouterr()
    assert train.main(terlatih.args_train()) == 2
    assert "git restore" in capsys.readouterr().err
    assert evaluate.main(terlatih.args_evaluate()) == evaluate.KELUAR_DATA
    assert "git restore" in capsys.readouterr().err
    assert terlatih.pembagian.read_bytes() == pembagian_sebelum  # penghitung test tidak naik
    assert uji_terpisah.muat_jejak(terlatih.jejak) == Jejak()


def test_jejak_hilang_tanpa_metrics_lama_diizinkan(lingk):
    """Evaluasi pertama set: belum ada hasil di metrics.json, jejak dibuat baru."""
    assert not lingk.jejak.exists() and not lingk.metrics.exists()
    assert train.main(lingk.args_train("--buat-pembagian")) == 0
    assert lingk.jejak.exists()


# --- tumpang tindih: kasus tambahan ----------------------------------------------------------


def test_tumpang_tindih_lewat_perluas_uji_dengan_contoh_yang_masuk_test_set(
    lingk, tmp_path, capsys
):
    assert train.main(lingk.args_train("--buat-pembagian")) == 0
    baris_baru = [
        (f"{awal} kode{c}{d}", label)
        for c in "abcd"
        for d in "xyz"
        for awal, label in [
            ("transfer biaya admin agar hadiah cair", "penipuan"),
            ("sampai jumpa di rumah", "normal"),
            ("diskon belanja akhir pekan", "promo"),
        ]
    ]
    tambahan = tulis_csv(tmp_path / "tambahan.csv", baris_baru)
    sumber_tambahan = [
        {
            "path": str(tambahan),
            "kolom_teks": KOLOM_TEKS,
            "kolom_label": KOLOM_LABEL,
            "peta_label": PETA_LABEL,
        }
    ]
    lingk.tulis_konfigurasi(sumber_tambahan=sumber_tambahan)
    # Cari contoh baru yang menurut `perluas_uji` akan masuk test set.
    mentah = dataset.muat_semua(dataset.muat_konfigurasi(lingk.konfigurasi))
    data = dataset.hapus_duplikat(mentah).contoh
    lama = dataset.muat_pembagian(lingk.pembagian)
    luas = dataset.perluas_uji(data, lama)
    hash_ke_contoh = {dataset.hash_teks(c.teks): c for c in data}
    masuk_uji = hash_ke_contoh[sorted(set(luas.uji) - set(lama.uji))[0]]
    _tulis_uji_dengan(lingk, (masuk_uji.teks, masuk_uji.label))
    pembagian_sebelum = lingk.pembagian.read_bytes()
    jejak_sebelum = lingk.jejak.read_bytes()
    metrics_sebelum = lingk.metrics.read_bytes()
    capsys.readouterr()

    assert train.main(lingk.args_train("--perluas-uji")) == 2
    galat = capsys.readouterr().err
    assert "test set utama" in galat and f"baris CSV: {2 + len(BARIS_UJI)}" in galat
    assert lingk.pembagian.read_bytes() == pembagian_sebelum  # perluasan tidak tertulis
    assert lingk.jejak.read_bytes() == jejak_sebelum
    assert lingk.metrics.read_bytes() == metrics_sebelum


def test_tumpang_tindih_yang_hanya_cocok_dengan_hash_latih_tercatat(terlatih, capsys):
    """Contoh latih yang sudah dihapus dari data masih tercatat di `pembagian.hash_latih`."""
    latih, _ = latih_dan_uji_utama(terlatih)
    dibuang = latih[0]
    sisa = [
        (t, lb)
        for t, lb in baris_sintetis()
        if dataset.hash_teks(t) != dataset.hash_teks(dibuang.teks)
    ]
    assert len(sisa) < len(baris_sintetis())
    tulis_csv(terlatih.csv_utama, sisa)
    assert dataset.hash_teks(dibuang.teks) in dataset.muat_pembagian(terlatih.pembagian).hash_latih
    _tulis_uji_dengan(terlatih, (dibuang.teks, dibuang.label))
    capsys.readouterr()
    assert train.main(terlatih.args_train()) == 2
    galat = capsys.readouterr().err
    assert "data latih/sumber" in galat and f"baris CSV: {2 + len(BARIS_UJI)}" in galat
    # Tanpa catatan itu (kontrol), set yang sama lolos: yang menolak memang hash_latih tercatat.
    uji_terpisah.periksa_tumpang_tindih(
        uji_terpisah.muat_set(dataset.muat_uji_terpisah_konfigurasi(terlatih.konfigurasi)[0]),
        hash_latih=set(),
        hash_uji_utama=set(),
    )
    siap = uji_terpisah.muat_set(dataset.muat_uji_terpisah_konfigurasi(terlatih.konfigurasi)[0])
    with pytest.raises(TumpangTindihUjiTerpisah):
        uji_terpisah.siapkan_uji_terpisah(
            [siap.spec],
            contoh_mentah=[],
            latih=[],
            hash_latih_tercatat={dataset.hash_teks(dibuang.teks)},
            hash_uji_utama=set(),
        )


def test_buat_pembagian_berhenti_karena_bocor_pembagian_tetap_ada_dan_bisa_dipulihkan(
    lingk, capsys
):
    konflik = baris_sintetis()[0][0]  # NORMAL[0], ada di data utama
    _tulis_uji_dengan(lingk, (konflik, "normal"))
    assert train.main(lingk.args_train("--buat-pembagian")) == 2
    galat = capsys.readouterr().err
    assert "TANPA --buat-pembagian" in galat and "tetap sah" in galat
    # pembagian.json sudah tertulis, valid, dan tidak pernah dievaluasi; tidak ada model/jejak.
    pembagian = dataset.muat_pembagian(lingk.pembagian)
    assert pembagian.jumlah_evaluasi_test == 0 and pembagian.versi_kunci == 1
    assert not lingk.model.exists() and not lingk.metrics.exists() and not lingk.jejak.exists()
    # --buat-pembagian lagi ditolak (berkas sudah ada).
    assert train.main(lingk.args_train("--buat-pembagian")) == 2
    assert "sudah ada" in capsys.readouterr().err
    # Pemulihan: perbaiki set, jalankan ulang tanpa --buat-pembagian.
    tulis_csv_uji(lingk.csv_uji, BARIS_UJI)
    assert train.main(lingk.args_train()) == 0
    assert dataset.muat_pembagian(lingk.pembagian).jumlah_evaluasi_test == 1
    assert lingk.jejak_isi()["set"]["modus_baru"]["jumlah_evaluasi"] == 1


def test_sha_dihitung_dari_byte_mentah_crlf_dan_bom_dianggap_berubah(terlatih, capsys):
    awal = terlatih.csv_uji.read_bytes()
    sha_awal = terlatih.jejak_isi()["set"]["modus_baru"]["sha256_berkas"]
    for varian in [awal.replace(b"\r\n", b"\n"), b"\xef\xbb\xbf" + awal]:
        assert varian != awal
        terlatih.csv_uji.write_bytes(varian)
        siap = uji_terpisah.muat_set(dataset.muat_uji_terpisah_konfigurasi(terlatih.konfigurasi)[0])
        assert siap.sha256_berkas != sha_awal
        assert evaluate.main(terlatih.args_evaluate()) == evaluate.KELUAR_METRIK  # gagal keras
        assert "berubah sejak model dilatih" in capsys.readouterr().out
