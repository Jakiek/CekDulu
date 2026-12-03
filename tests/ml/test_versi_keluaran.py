"""Keluaran per versi (`ml/model/versi/<versi>/`), sumber data opsional, dan `ml.evaluate --versi`.

Memakai data sintetis dari `conftest.py`. Tidak menyentuh `ml/model/` di repo.
"""

import csv
import json
import re
from pathlib import Path

import joblib
import pytest

from app.ml.model import POLA_NAMA_VERSI, muat_model
from ml import dataset, evaluate, train
from tests.ml.conftest import PETA_LABEL, argumen_data, baris_sintetis, tulis_csv

# --- keluaran bawaan: ml/model/versi/<versi>/ -------------------------------------------------


def _latih(csv_path: Path, dasar: Path, pembagian: Path, *ekstra: str) -> int:
    return train.main(
        [
            *argumen_data(csv_path),
            "--dir-versi", str(dasar),
            "--pembagian", str(pembagian),
            *ekstra,
        ]
    )  # fmt: skip


def test_keluaran_bawaan_ke_folder_versi(csv_sintetis, tmp_path):
    dasar = tmp_path / "versi"
    assert _latih(csv_sintetis, dasar, tmp_path / "p.json", "--buat-pembagian") == 0
    (folder,) = list(dasar.iterdir())
    assert re.fullmatch(r"\d{8}-[0-9a-f]{8}", folder.name)
    assert POLA_NAMA_VERSI.fullmatch(folder.name)
    assert sorted(p.name for p in folder.iterdir()) == ["metrics.json", "model.joblib"]
    metrics = json.loads((folder / "metrics.json").read_text(encoding="utf-8"))
    assert metrics["versi"] == folder.name
    assert muat_model(folder / "model.joblib").versi == folder.name


def test_versi_eksplisit_dipakai_sebagai_nama_folder(csv_sintetis, tmp_path):
    dasar = tmp_path / "versi"
    assert (
        _latih(csv_sintetis, dasar, tmp_path / "p.json", "--buat-pembagian", "--versi", "v1") == 0
    )
    assert (dasar / "v1" / "model.joblib").is_file()


def test_versi_yang_sudah_ada_tidak_ditimpa_dan_test_set_tidak_disentuh(
    csv_sintetis, tmp_path, capsys
):
    dasar, p = tmp_path / "versi", tmp_path / "p.json"
    assert _latih(csv_sintetis, dasar, p, "--buat-pembagian", "--versi", "v1") == 0
    model_awal = (dasar / "v1" / "model.joblib").read_bytes()
    metrics_awal = (dasar / "v1" / "metrics.json").read_bytes()
    evaluasi_awal = dataset.muat_pembagian(p).jumlah_evaluasi_test
    capsys.readouterr()
    assert _latih(csv_sintetis, dasar, p, "--versi", "v1") == 2
    assert "sudah ada" in capsys.readouterr().err
    assert (dasar / "v1" / "model.joblib").read_bytes() == model_awal
    assert (dasar / "v1" / "metrics.json").read_bytes() == metrics_awal
    # Gagal sebelum evaluasi: penghitung evaluasi test set tidak naik.
    assert dataset.muat_pembagian(p).jumlah_evaluasi_test == evaluasi_awal


@pytest.mark.parametrize(
    "nama",
    ["../x", "a/b", "..", ".", "a b", ".tersembunyi", "x" * 65, "a\\b", "/abs", "v1\n", "é"],
)
def test_nama_versi_berbahaya_ditolak_sebelum_menyentuh_disk(csv_sintetis, tmp_path, nama, capsys):
    dasar, p = tmp_path / "versi", tmp_path / "p.json"
    kode = train.main(
        [
            *argumen_data(csv_sintetis),
            "--dir-versi", str(dasar),
            "--pembagian", str(p),
            "--buat-pembagian",
            f"--versi={nama}",
        ]
    )  # fmt: skip
    assert kode == 2 and "tidak valid" in capsys.readouterr().err
    assert not dasar.exists()
    assert not list(tmp_path.glob("**/model.joblib"))


def test_keluaran_model_eksplisit_tetap_berlaku(csv_sintetis, tmp_path):
    keluar = tmp_path / "bebas"
    kode = train.main(
        [
            *argumen_data(csv_sintetis),
            "--keluaran-model", str(keluar),
            "--dir-versi", str(tmp_path / "versi"),
            "--pembagian", str(tmp_path / "p.json"),
            "--buat-pembagian",
        ]
    )  # fmt: skip
    assert kode == 0
    assert (keluar / "model.joblib").is_file()
    assert not (tmp_path / "versi").exists()


def test_versi_sudah_ada_ditolak_sebelum_pembagian_json_ditulis(csv_sintetis, tmp_path, capsys):
    dasar, p = tmp_path / "versi", tmp_path / "p.json"
    (dasar / "v1").mkdir(parents=True)
    (dasar / "v1" / "model.joblib").write_bytes(b"lama")
    assert _latih(csv_sintetis, dasar, p, "--buat-pembagian", "--versi", "v1") == 2
    assert "sudah ada" in capsys.readouterr().err
    assert not p.exists()  # test set tidak terkunci oleh pelatihan yang ditolak
    assert (dasar / "v1" / "model.joblib").read_bytes() == b"lama"
    # Setelah dibuat lewat nama lain, pembagian.json ada dan pelatihan ke v1 tetap ditolak.
    assert _latih(csv_sintetis, dasar, p, "--buat-pembagian", "--versi", "v2") == 0
    isi = p.read_bytes()
    assert _latih(csv_sintetis, dasar, p, "--versi", "v1") == 2
    assert p.read_bytes() == isi


@pytest.mark.parametrize("berkas", ["model.joblib", "metrics.json"])
def test_keluaran_model_ke_folder_yang_sudah_berisi_versi_ditolak(
    csv_sintetis, tmp_path, capsys, berkas
):
    keluar, p = tmp_path / "bebas", tmp_path / "p.json"
    keluar.mkdir()
    (keluar / berkas).write_bytes(b"lama")
    kode = train.main(
        [
            *argumen_data(csv_sintetis),
            "--keluaran-model", str(keluar),
            "--pembagian", str(p),
            "--buat-pembagian",
        ]
    )  # fmt: skip
    assert kode == 2 and "sudah ada" in capsys.readouterr().err
    assert (keluar / berkas).read_bytes() == b"lama"
    assert sorted(x.name for x in keluar.iterdir()) == [berkas]
    assert not p.exists()


def test_keluaran_model_dua_kali_ke_folder_yang_sama_tidak_menimpa_dan_tidak_menyentuh_test_set(
    csv_sintetis, tmp_path, capsys
):
    keluar, p = tmp_path / "bebas", tmp_path / "p.json"
    argumen = [
        *argumen_data(csv_sintetis),
        "--keluaran-model", str(keluar),
        "--pembagian", str(p),
    ]  # fmt: skip
    assert train.main([*argumen, "--buat-pembagian"]) == 0
    model, metrics = (keluar / "model.joblib").read_bytes(), (keluar / "metrics.json").read_bytes()
    evaluasi = dataset.muat_pembagian(p).jumlah_evaluasi_test
    capsys.readouterr()
    assert train.main(argumen) == 2
    assert "sudah ada" in capsys.readouterr().err
    assert (keluar / "model.joblib").read_bytes() == model
    assert (keluar / "metrics.json").read_bytes() == metrics
    assert dataset.muat_pembagian(p).jumlah_evaluasi_test == evaluasi


def test_keluaran_model_folder_kosong_yang_sudah_ada_diterima(csv_sintetis, tmp_path):
    keluar = tmp_path / "kosong"
    keluar.mkdir()
    kode = train.main(
        [
            *argumen_data(csv_sintetis),
            "--keluaran-model", str(keluar),
            "--pembagian", str(tmp_path / "p.json"),
            "--buat-pembagian",
        ]
    )  # fmt: skip
    assert kode == 0 and (keluar / "model.joblib").is_file()


# --- jejak evaluasi lintas versi -------------------------------------------------------------


def test_metrics_lama_gabungan_membaca_versi_saudara(tmp_path):
    versi = tmp_path / "versi"
    (versi / "a").mkdir(parents=True)
    (versi / "a" / "metrics.json").write_text(
        json.dumps({"uji_terpisah": {"modus_baru": {"jumlah_evaluasi": 2}}}), encoding="utf-8"
    )
    (versi / "b").mkdir()
    gabungan = train._metrics_lama_gabungan(versi / "b")
    assert gabungan == {"uji_terpisah": {"modus_baru": {"jumlah_evaluasi": 2}}}


def test_metrics_lama_gabungan_hanya_folder_sendiri_jika_bukan_di_folder_versi(tmp_path):
    (tmp_path / "lain" / "a").mkdir(parents=True)
    (tmp_path / "lain" / "a" / "metrics.json").write_text(
        json.dumps({"uji_terpisah": {"x": {}}}), encoding="utf-8"
    )
    (tmp_path / "lain" / "b").mkdir()
    assert train._metrics_lama_gabungan(tmp_path / "lain" / "b") is None


# --- sumber opsional --------------------------------------------------------------------------


def _konfigurasi(tmp_path: Path, csv_utama: Path, csv_opsional: Path) -> Path:
    peta = {"normal": "normal", "penipuan": "penipuan", "promo": "promo"}
    path = tmp_path / "konf.json"
    path.write_text(
        json.dumps(
            {
                "sumber": [
                    {
                        "path": str(csv_utama),
                        "kolom_teks": "pesan",
                        "kolom_label": "kode",
                        "peta_label": PETA_LABEL,
                    },
                    {
                        "path": str(csv_opsional),
                        "kolom_teks": "teks",
                        "kolom_label": "label",
                        "peta_label": peta,
                        "opsional": True,
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    return path


def test_sumber_opsional_dilewati_jika_berkas_tidak_ada(csv_sintetis, tmp_path):
    konf = _konfigurasi(tmp_path, csv_sintetis, tmp_path / "tidak-ada.csv")
    sumber = dataset.muat_konfigurasi(konf)
    assert [s.opsional for s in sumber] == [False, True]
    assert len(dataset.muat_semua(sumber)) == len(baris_sintetis())


def test_sumber_wajib_yang_hilang_tetap_error(tmp_path):
    peta = {"normal": "normal"}
    wajib = dataset.SumberData(tmp_path / "tidak-ada.csv", "teks", "label", peta)
    with pytest.raises(OSError):
        dataset.muat_semua([wajib])


def test_semua_sumber_opsional_dan_hilang_adalah_error(tmp_path):
    opsional = dataset.SumberData(tmp_path / "tidak-ada.csv", "t", "l", {"a": "normal"}, True)
    with pytest.raises(dataset.ErrorData, match="opsional"):
        dataset.muat_semua([opsional])


def test_opsional_harus_boolean(tmp_path):
    path = tmp_path / "konf.json"
    path.write_text(
        json.dumps(
            {
                "sumber": [
                    {
                        "path": "x.csv",
                        "kolom_teks": "t",
                        "kolom_label": "l",
                        "peta_label": {"a": "normal"},
                        "opsional": "ya",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(dataset.ErrorData, match="konfigurasi tidak valid"):
        dataset.muat_konfigurasi(path)


def test_konfigurasi_repo_memuat_laporan_disetujui_sebagai_opsional():
    sumber = dataset.muat_konfigurasi(dataset.PATH_KONFIGURASI_DEFAULT)
    laporan = [s for s in sumber if s.path.name == "laporan_disetujui.csv"]
    assert len(laporan) == 1 and laporan[0].opsional is True and laporan[0].hanya_latih is True
    assert [s.opsional for s in sumber if s is not laporan[0]] == [False] * (len(sumber) - 1)


def _tulis_laporan(path: Path, baris: list[tuple[str, str, int]]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["teks", "label", "id"])
        w.writerows(baris)


def test_pelatihan_dengan_laporan_menambah_latih_dan_tidak_menyentuh_test_set(
    csv_sintetis, tmp_path
):
    laporan = tmp_path / "laporan.csv"
    dasar, p = tmp_path / "versi", tmp_path / "p.json"
    konf = _konfigurasi(tmp_path, csv_sintetis, laporan)
    argumen = ["--konfigurasi", str(konf), "--dir-versi", str(dasar), "--pembagian", str(p)]

    assert train.main([*argumen, "--buat-pembagian", "--versi", "tanpa-laporan"]) == 0
    awal = json.loads((dasar / "tanpa-laporan" / "metrics.json").read_text(encoding="utf-8"))

    # Dua pesan baru (latih), satu salinan teks test set dengan label yang sama, satu dengan label
    # yang berlawanan dengan test set (konflik: test set menang).
    uji = dataset.muat_pembagian(p).uji
    contoh = dataset.hapus_duplikat(
        [dataset.Contoh(t, label) for t, label in baris_sintetis()]
    ).contoh
    di_uji = [c for c in contoh if dataset.hash_teks(c.teks) in uji]
    salinan, konflik = di_uji[0], di_uji[1]
    label_lain = next(k for k in dataset.LABEL_VALID if k != konflik.label)
    _tulis_laporan(
        laporan,
        [
            ("Kurir kami menunggu di depan gerbang kampus, tolong keluar sebentar", "normal", 1),
            (
                "Transfer biaya admin ke rekening ini agar pinjaman Anda cair hari ini",
                "penipuan",
                2,
            ),
            (salinan.teks, salinan.label, 3),
            (konflik.teks, label_lain, 4),
        ],
    )
    assert train.main([*argumen, "--versi", "dengan-laporan"]) == 0
    baru = json.loads((dasar / "dengan-laporan" / "metrics.json").read_text(encoding="utf-8"))

    assert baru["hash_test_set"] == awal["hash_test_set"]
    assert baru["jumlah_data"]["uji"] == awal["jumlah_data"]["uji"]
    assert baru["jumlah_data"]["latih"]["total"] == awal["jumlah_data"]["latih"]["total"] + 2
    assert baru["konflik_dengan_uji_dibuang"] == 1
    # Tidak ada teks test set di data latih model baru.
    bundel = joblib.load(dasar / "dengan-laporan" / "model.joblib")
    assert set(bundel["hash_latih"]).isdisjoint(uji)


# --- ml.evaluate: pemilihan path --------------------------------------------------------------


def _folder_versi(dasar: Path, nama: str, tanggal: str) -> None:
    (dasar / nama).mkdir(parents=True)
    (dasar / nama / "model.joblib").write_bytes(b"x")
    (dasar / nama / "metrics.json").write_text(json.dumps({"tanggal": tanggal}), encoding="utf-8")


def test_evaluate_tanpa_argumen_memakai_versi_terbaru(tmp_path):
    _folder_versi(tmp_path, "lama", "2026-12-01T00:00:00+00:00")
    _folder_versi(tmp_path, "baru", "2026-12-03T00:00:00+00:00")
    model, metrics = evaluate.tentukan_path(None, None, None, tmp_path)
    assert model == (tmp_path / "baru" / "model.joblib").resolve()
    assert metrics == (tmp_path / "baru" / "metrics.json").resolve()


def test_evaluate_versi_eksplisit_dan_model_eksplisit(tmp_path):
    _folder_versi(tmp_path, "lama", "2026-12-01T00:00:00+00:00")
    _folder_versi(tmp_path, "baru", "2026-12-03T00:00:00+00:00")
    model, _ = evaluate.tentukan_path("lama", None, None, tmp_path)
    assert model.parent.name == "lama"
    langsung = tmp_path / "bebas" / "m.joblib"
    model, metrics = evaluate.tentukan_path(None, langsung, None, tmp_path)
    assert model == langsung and metrics == langsung.parent / "metrics.json"


@pytest.mark.parametrize("nama", ["../lama", "a/b", "..", ""])
def test_evaluate_nama_versi_berbahaya_ditolak(tmp_path, nama):
    _folder_versi(tmp_path, "lama", "2026-12-01T00:00:00+00:00")
    with pytest.raises(dataset.ErrorData, match="tidak valid"):
        evaluate.tentukan_path(nama, None, None, tmp_path)


def test_evaluate_tanpa_versi_di_disk_gagal_jelas(tmp_path):
    with pytest.raises(dataset.ErrorData, match="tidak ada versi"):
        evaluate.tentukan_path(None, None, None, tmp_path)


def test_evaluate_main_dengan_versi_hasil_pelatihan(csv_sintetis, tmp_path, capsys):
    dasar, p = tmp_path / "versi", tmp_path / "p.json"
    assert _latih(csv_sintetis, dasar, p, "--buat-pembagian", "--versi", "v1") == 0
    kode = evaluate.main(
        [
            *argumen_data(csv_sintetis),
            "--dir-versi", str(dasar),
            "--versi", "v1",
            "--pembagian", str(p),
        ]
    )  # fmt: skip
    assert kode == 0
    assert "sama dengan metrics.json" in capsys.readouterr().out


def test_tulis_csv_bantu_tidak_berubah(tmp_path):
    # Penjaga kecil: helper bersama memakai kolom yang diharapkan `argumen_data`.
    path = tulis_csv(tmp_path / "x.csv", [("halo", "normal")])
    assert path.read_text(encoding="utf-8").splitlines()[0] == "pesan,kode"
