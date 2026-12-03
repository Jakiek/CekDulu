"""Nama versi, path anti-traversal, pemindaian folder versi, dan perbandingan antarversi.

Murni tanpa DB dan tanpa jaringan.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from app.ml.model import (
    NamaVersiTidakValid,
    daftar_versi_disk,
    dir_versi,
    hash_teks_model,
    muat_metrics_versi,
    nama_versi_valid,
    path_berkas_versi,
)
from app.services.versi_model import (
    ARAH_LEBIH_BAIK,
    ARAH_LEBIH_BURUK,
    ARAH_SAMA,
    bandingkan,
    ringkas_metrics,
)

HASH_A = "a" * 64
HASH_B = "b" * 64


def metrics(
    nama: str = "v",
    *,
    f1: float | None = 0.9,
    recall: float | None = 0.9,
    hash_uji: str | None = HASH_A,
    tanggal: str = "2026-12-03T00:00:00+00:00",
    modus_baru: tuple[float, str] | None = None,
    algoritma: str = "linear_svc",
    latih: int = 100,
    evaluasi: int | None = None,
) -> dict:
    m: dict = {
        "versi": nama,
        "tanggal": tanggal,
        "algoritma": algoritma,
        "jumlah_data": {"latih": {"total": latih}},
        "test": {"f1_macro": f1, "per_kelas": {"penipuan": {"recall": recall}}},
    }
    if hash_uji is not None:
        m["hash_test_set"] = hash_uji
    if evaluasi is not None:
        m["jumlah_evaluasi_test"] = evaluasi
    if modus_baru is not None:
        m["uji_terpisah"] = {
            "modus_baru": {"recall_penipuan": modus_baru[0], "sha256_berkas": modus_baru[1]}
        }
    return m


def tulis_versi(dasar: Path, nama: str, isi: dict | None = None, model: bool = True) -> Path:
    folder = dasar / nama
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "metrics.json").write_text(json.dumps(isi or metrics(nama)), encoding="utf-8")
    if model:
        (folder / "model.joblib").write_bytes(b"bukan-model-asli")
    return folder


# --- nama dan path ----------------------------------------------------------------------------


@pytest.mark.parametrize("nama", ["20261203-4fc3f148", "v1", "A_b-9", "x" * 64])
def test_nama_versi_sah(nama):
    assert nama_versi_valid(nama)


@pytest.mark.parametrize(
    "nama",
    [
        "", ".", "..", "../x", "..\\x", "a/b", "a\\b", "/etc/passwd", ".tersembunyi", "a.b",
        "a b", "a\n", "\na", "a\x00b", "x" * 65, "é", "ａｂ", "-awal-minus", "_awal",
        None, 5, b"v1",
    ],
)  # fmt: skip
def test_nama_versi_tidak_sah(nama):
    # "-awal-minus" dan "_awal": nama harus diawali huruf atau angka (bukan opsi CLI).
    assert not nama_versi_valid(nama)


def test_dir_versi_di_dalam_dasar(tmp_path):
    assert dir_versi(tmp_path, "v1") == (tmp_path / "v1").resolve()


@pytest.mark.parametrize("nama", ["../x", "a/b", "..", "", "/abs"])
def test_dir_versi_menolak_traversal(tmp_path, nama):
    with pytest.raises(NamaVersiTidakValid):
        dir_versi(tmp_path, nama)


def test_dir_versi_menolak_symlink_keluar(tmp_path):
    luar = tmp_path / "luar"
    luar.mkdir()
    dasar = tmp_path / "dasar"
    dasar.mkdir()
    (dasar / "licik").symlink_to(luar, target_is_directory=True)
    with pytest.raises(NamaVersiTidakValid):
        dir_versi(dasar, "licik")


def test_dir_versi_menolak_symlink_ke_folder_lain_di_dalam_dasar(tmp_path):
    # Alias `x` -> `asli` di dalam dasar yang sama juga ditolak: nama harus sama dengan foldernya.
    (tmp_path / "asli").mkdir()
    (tmp_path / "x").symlink_to(tmp_path / "asli", target_is_directory=True)
    with pytest.raises(NamaVersiTidakValid):
        dir_versi(tmp_path, "x")


def test_path_berkas_versi_berkas_biasa_dan_yang_belum_ada(tmp_path):
    tulis_versi(tmp_path, "v1")
    assert (
        path_berkas_versi(tmp_path, "v1", "model.joblib")
        == (tmp_path / "v1" / "model.joblib").resolve()
    )
    assert path_berkas_versi(tmp_path, "v1", "metrics.json").name == "metrics.json"
    assert not path_berkas_versi(tmp_path, "tidak-ada", "model.joblib").exists()  # boleh belum ada


@pytest.mark.parametrize("berkas", ["../model.joblib", "lain.joblib", "", "model.joblib/.."])
def test_path_berkas_versi_menolak_nama_berkas_selain_dua_yang_dikenal(tmp_path, berkas):
    tulis_versi(tmp_path, "v1")
    with pytest.raises(NamaVersiTidakValid):
        path_berkas_versi(tmp_path, "v1", berkas)


def test_path_berkas_versi_menolak_symlink_berkas_keluar_folder(tmp_path):
    luar = tmp_path / "luar"
    luar.mkdir()
    (luar / "rahasia.joblib").write_bytes(b"x")
    dasar = tmp_path / "dasar"
    tulis_versi(dasar, "v1", model=False)
    (dasar / "v1" / "model.joblib").symlink_to(luar / "rahasia.joblib")
    with pytest.raises(NamaVersiTidakValid):
        path_berkas_versi(dasar, "v1", "model.joblib")
    (dasar / "v1" / "metrics.json").unlink()
    (dasar / "v1" / "metrics.json").symlink_to(luar / "rahasia.joblib")
    with pytest.raises(NamaVersiTidakValid):
        path_berkas_versi(dasar, "v1", "metrics.json")
    assert muat_metrics_versi(dasar, "v1") is None


def test_path_berkas_versi_menolak_symlink_ke_berkas_lain_di_folder_yang_sama(tmp_path):
    tulis_versi(tmp_path, "v1", model=False)
    (tmp_path / "v1" / "model.joblib").symlink_to(tmp_path / "v1" / "metrics.json")
    with pytest.raises(NamaVersiTidakValid):
        path_berkas_versi(tmp_path, "v1", "model.joblib")


def test_daftar_versi_disk_mengabaikan_model_joblib_yang_symlink_keluar(tmp_path):
    luar = tmp_path / "luar"
    luar.mkdir()
    (luar / "model.joblib").write_bytes(b"x")
    dasar = tmp_path / "dasar"
    tulis_versi(dasar, "baik")
    tulis_versi(dasar, "licik", model=False)
    (dasar / "licik" / "model.joblib").symlink_to(luar / "model.joblib")
    assert daftar_versi_disk(dasar) == ["baik"]


def test_hash_teks_model_sama_dengan_hash_latih_ml_dataset():
    # Satu definisi hash: yang dipakai `ml.train` untuk `hash_latih` dan oleh penanda laporan.
    from ml.dataset import hash_teks

    for teks in ("Menang undian, hubungi 0812 3456 7890", "  HALO  ", "urltoken dan phonetoken"):
        assert hash_teks_model(teks) == hash_teks(teks)
    assert hash_teks_model("Halo  Dunia") == hash_teks_model("halo dunia")  # lewat praproses


def test_ringkas_metrics_membaca_jumlah_evaluasi_test():
    assert ringkas_metrics(metrics(evaluasi=4)).jumlah_evaluasi_test == 4
    assert ringkas_metrics(metrics()).jumlah_evaluasi_test is None
    for buruk in (True, "4", 4.5, None):
        m = metrics()
        m["jumlah_evaluasi_test"] = buruk
        assert ringkas_metrics(m).jumlah_evaluasi_test is None


def test_muat_metrics_versi_nama_tidak_sah_atau_rusak_menjadi_none(tmp_path):
    tulis_versi(tmp_path, "ok")
    (tmp_path / "rusak").mkdir()
    (tmp_path / "rusak" / "metrics.json").write_text("{bukan json", encoding="utf-8")
    assert muat_metrics_versi(tmp_path, "ok")["versi"] == "ok"
    assert muat_metrics_versi(tmp_path, "rusak") is None
    assert muat_metrics_versi(tmp_path, "tidak-ada") is None
    assert muat_metrics_versi(tmp_path, "../ok") is None


# --- pemindaian folder ------------------------------------------------------------------------


def test_daftar_versi_disk_terbaru_dulu_dan_mengabaikan_yang_tidak_sah(tmp_path):
    tulis_versi(tmp_path, "lama", metrics("lama", tanggal="2026-12-01T00:00:00+00:00"))
    tulis_versi(tmp_path, "baru", metrics("baru", tanggal="2026-12-03T00:00:00+00:00"))
    tulis_versi(tmp_path, "tanpa-model", model=False)
    (tmp_path / "tanpa-metrics").mkdir()
    (tmp_path / "tanpa-metrics" / "model.joblib").write_bytes(b"x")
    tulis_versi(tmp_path, "bad name")
    tulis_versi(tmp_path, ".git")
    (tmp_path / "berkas-biasa").write_text("x")
    luar = tmp_path.parent / (tmp_path.name + "-luar")
    tulis_versi(luar, "korban")
    (tmp_path / "licik").symlink_to(luar / "korban", target_is_directory=True)
    assert daftar_versi_disk(tmp_path) == ["baru", "lama"]


def test_daftar_versi_disk_folder_tidak_ada(tmp_path):
    assert daftar_versi_disk(tmp_path / "tidak-ada") == []


# --- ringkas_metrics --------------------------------------------------------------------------


def test_ringkas_metrics_membaca_bagian_yang_dipakai():
    r = ringkas_metrics(metrics("v1", f1=0.8, recall=0.7, modus_baru=(0.6, "sha")))
    assert (r.versi, r.algoritma, r.f1_macro, r.recall_penipuan) == ("v1", "linear_svc", 0.8, 0.7)
    assert r.jumlah_data == 100 and r.hash_test_set == HASH_A
    assert r.dilatih_pada is not None and r.dilatih_pada.tzinfo is not None
    assert r.uji_terpisah == {"modus_baru": (0.6, "sha")}


@pytest.mark.parametrize("buruk", [True, "0.9", None, math.nan, math.inf, [0.9], {"a": 1}])
def test_ringkas_metrics_menolak_angka_tidak_wajar(buruk):
    r = ringkas_metrics(metrics(f1=buruk, recall=buruk))  # type: ignore[arg-type]
    assert r.f1_macro is None and r.recall_penipuan is None


def test_ringkas_metrics_isi_asal_asalan_tidak_melempar():
    for isi in ({}, {"test": 5, "jumlah_data": [], "uji_terpisah": "x", "tanggal": 7}):
        r = ringkas_metrics(isi)
        assert r.f1_macro is None and r.jumlah_data is None and r.dilatih_pada is None


def test_ringkas_metrics_tanggal_tanpa_zona_dianggap_utc():
    r = ringkas_metrics(metrics(tanggal="2026-12-03T01:10:43"))
    assert r.dilatih_pada is not None and r.dilatih_pada.utcoffset().total_seconds() == 0


# --- bandingkan -------------------------------------------------------------------------------


def banding(kandidat: dict | None, aktif: dict | None):
    return bandingkan(
        ringkas_metrics(kandidat) if kandidat is not None else None,
        ringkas_metrics(aktif) if aktif is not None else None,
    )


def test_f1_lebih_rendah_adalah_lebih_buruk():
    b = banding(metrics(f1=0.92, recall=0.9), metrics(f1=0.93, recall=0.9))
    assert b.sebanding and b.lebih_buruk and b.perlu_konfirmasi
    assert b.f1_macro.arah == ARAH_LEBIH_BURUK and b.f1_macro.selisih == pytest.approx(-0.01)
    assert b.recall_penipuan.arah == ARAH_SAMA


def test_recall_lebih_rendah_walau_f1_lebih_tinggi_adalah_lebih_buruk():
    b = banding(metrics(f1=0.95, recall=0.8), metrics(f1=0.90, recall=0.9))
    assert b.lebih_buruk and b.perlu_konfirmasi
    assert b.f1_macro.arah == ARAH_LEBIH_BAIK and b.recall_penipuan.arah == ARAH_LEBIH_BURUK


def test_lebih_baik_atau_sama_tidak_perlu_konfirmasi():
    assert not banding(metrics(f1=0.95, recall=0.95), metrics(f1=0.9, recall=0.9)).perlu_konfirmasi
    sama = banding(metrics(f1=0.9, recall=0.9), metrics(f1=0.9, recall=0.9))
    assert sama.sebanding and not sama.lebih_buruk and not sama.perlu_konfirmasi


def test_selisih_di_bawah_toleransi_dianggap_sama():
    b = banding(metrics(f1=0.9 - 1e-12, recall=0.9), metrics(f1=0.9, recall=0.9))
    assert b.f1_macro.arah == ARAH_SAMA and not b.lebih_buruk


def test_hash_test_set_berbeda_tidak_sebanding_dan_butuh_konfirmasi():
    b = banding(metrics(hash_uji=HASH_B, f1=0.99, recall=0.99), metrics(hash_uji=HASH_A))
    assert not b.sebanding and b.perlu_konfirmasi and not b.lebih_buruk
    assert "berbeda" in b.alasan_tidak_sebanding
    # Selisih tidak dihitung walau angkanya tersedia: bukan perbandingan yang sah.
    assert b.f1_macro.selisih is None and b.f1_macro.arah is None


def test_hash_hilang_atau_metrics_tak_terbaca_tidak_sebanding():
    assert not banding(metrics(hash_uji=None), metrics()).sebanding
    assert not banding(metrics(), metrics(hash_uji=None)).sebanding
    assert not banding(None, metrics()).sebanding
    assert not banding(metrics(), None).sebanding
    assert banding(None, None).perlu_konfirmasi


def test_metrik_test_tidak_lengkap_tidak_sebanding():
    b = banding(metrics(f1=None), metrics())
    assert not b.sebanding and b.perlu_konfirmasi


def test_modus_baru_sebanding_hanya_jika_berkas_set_ujinya_sama():
    sama = banding(metrics(modus_baru=(0.95, "sha1")), metrics(modus_baru=(0.35, "sha1")))
    assert sama.recall_modus_baru.arah == ARAH_LEBIH_BAIK
    assert sama.recall_modus_baru.selisih == pytest.approx(0.60)
    beda = banding(metrics(modus_baru=(0.95, "sha1")), metrics(modus_baru=(0.35, "sha2")))
    assert beda.recall_modus_baru.selisih is None and beda.recall_modus_baru.arah is None
    tanpa = banding(metrics(modus_baru=(0.95, "sha1")), metrics())
    assert tanpa.recall_modus_baru.selisih is None
    # Set modus baru tidak ikut menentukan "lebih buruk" (aturan hanya F1 dan recall test utama).
    turun = banding(metrics(modus_baru=(0.1, "sha1")), metrics(modus_baru=(0.9, "sha1")))
    assert turun.recall_modus_baru.arah == ARAH_LEBIH_BURUK and not turun.lebih_buruk
