"""Sumber `hanya_latih` (laporan pengguna, contoh tulisan sendiri) tidak pernah masuk test set.

Memakai data sintetis dari `conftest.py`; tidak menyentuh `ml/data/` di repo kecuali untuk
membaca konfigurasi dan `pembagian.json` yang sudah di-commit.
"""

import csv
import json
from dataclasses import replace
from pathlib import Path

import pytest

from ml import dataset, train
from ml.dataset import Contoh
from tests.ml.conftest import PETA_LABEL, baris_sintetis

PETA_SAMA = {"normal": "normal", "penipuan": "penipuan", "promo": "promo"}
KATA_JENIS = [
    "kurir", "undangan", "tagihan", "lowongan", "investasi", "pinjaman", "beasiswa", "hadiah",
    "paket",
]  # fmt: skip
KATA_WAKTU = ["segera", "hari ini", "besok", "sekarang", "malam ini", "lusa", "pekan depan"]


def baris_laporan(jumlah: int, awalan: str = "laporan pengguna") -> list[tuple[str, str]]:
    """`jumlah` pesan unik (tanpa angka, karena praproses menyeragamkan angka) berlabel bergilir."""
    hasil = []
    for jenis in KATA_JENIS:
        for waktu in KATA_WAKTU:
            teks = f"{awalan} {jenis} wajib dicek {waktu} oleh pengurus"
            hasil.append((teks, dataset.LABEL_VALID[len(hasil) % 3]))
    assert len({dataset.hash_teks(t) for t, _ in hasil}) == len(hasil) >= jumlah
    return hasil[:jumlah]


def tulis_laporan(path: Path, baris: list[tuple[str, str]]) -> Path:
    with open(path, "w", newline="", encoding="utf-8") as berkas:
        penulis = csv.writer(berkas)
        penulis.writerow(["teks", "label", "id"])
        for i, (teks, label) in enumerate(baris, start=1):
            penulis.writerow([teks, label, i])
    return path


def tulis_konfigurasi(path: Path, csv_utama: Path, tambahan: dict[Path, bool | None]) -> Path:
    """Sumber utama + sumber opsional; nilai dict = `hanya_latih` (None: kunci tidak ditulis)."""
    sumber = [
        {
            "path": str(csv_utama),
            "kolom_teks": "pesan",
            "kolom_label": "kode",
            "peta_label": PETA_LABEL,
        }
    ]
    for lokasi, hanya_latih in tambahan.items():
        butir = {
            "path": str(lokasi),
            "kolom_teks": "teks",
            "kolom_label": "label",
            "peta_label": PETA_SAMA,
            "opsional": True,
        }
        if hanya_latih is not None:
            butir["hanya_latih"] = hanya_latih
        sumber.append(butir)
    path.write_text(json.dumps({"sumber": sumber}), encoding="utf-8")
    return path


def latih(konf: Path, dasar: Path, pembagian: Path, versi: str, *ekstra: str) -> int:
    return train.main(
        [
            "--konfigurasi", str(konf),
            "--dir-versi", str(dasar),
            "--pembagian", str(pembagian),
            "--versi", versi,
            *ekstra,
        ]
    )  # fmt: skip


def metrics_versi(dasar: Path, versi: str) -> dict:
    return json.loads((dasar / versi / "metrics.json").read_text(encoding="utf-8"))


@pytest.fixture
def terkunci(csv_sintetis, tmp_path):
    """Test set sudah dikunci dari data sintetis saja; berkas laporan belum ada."""
    laporan = tmp_path / "laporan.csv"
    konf = tulis_konfigurasi(tmp_path / "konf.json", csv_sintetis, {laporan: True})
    dasar, p = tmp_path / "versi", tmp_path / "p.json"
    assert latih(konf, dasar, p, "v0", "--buat-pembagian") == 0
    return {
        "dasar": dasar,
        "pembagian": p,
        "awal": dataset.muat_pembagian(p),
        "awal_byte": p.read_bytes(),
        "laporan": laporan,
        "konf": konf,
        "utama": csv_sintetis,
    }


# --- KRITIS: --perluas-uji tidak memindahkan laporan ke test set terkunci ----------------------


def test_perluas_uji_dengan_laporan_tidak_mengubah_test_set_dan_sama_dengan_tanpa_perluas(
    terkunci, tmp_path
):
    dasar, awal = terkunci["dasar"], terkunci["awal"]
    laporan = baris_laporan(60)
    tulis_laporan(terkunci["laporan"], laporan)
    p_perluas, p_biasa = tmp_path / "p-perluas.json", tmp_path / "p-biasa.json"
    for salinan in (p_perluas, p_biasa):
        salinan.write_bytes(terkunci["awal_byte"])

    assert latih(terkunci["konf"], dasar, p_perluas, "perluas", "--perluas-uji") == 0
    assert latih(terkunci["konf"], dasar, p_biasa, "biasa") == 0

    m = metrics_versi(dasar, "perluas")
    assert m["uji_ditambahkan_run_ini"] == 0
    assert m["hash_test_set"] == awal.hash_test_set
    assert m["versi_kunci"] == awal.versi_kunci
    assert m["jumlah_data"]["uji"]["total"] == len(awal.uji)
    assert m["jumlah_data"]["latih"]["total"] == len(awal.hash_latih) + 60
    # Hasilnya byte-identik dengan pelatihan biasa: --perluas-uji tidak mengubah apa pun di sini.
    assert p_perluas.read_bytes() == p_biasa.read_bytes()
    sesudah = dataset.muat_pembagian(p_perluas)
    assert sesudah.uji == awal.uji
    # Hash laporan tercatat sebagai latih.
    hash_laporan = {dataset.hash_teks(t) for t, _ in laporan}
    assert hash_laporan <= set(sesudah.hash_latih) and hash_laporan.isdisjoint(sesudah.uji)
    assert sesudah.jumlah_evaluasi_test == awal.jumlah_evaluasi_test + 1


def test_kontrol_tanpa_tanda_hanya_latih_perluas_uji_memang_memindahkan_laporan(
    terkunci, csv_sintetis, tmp_path
):
    """Tanpa tanda, `--perluas-uji` mengambil sebagian contoh baru: tandalah yang mencegahnya."""
    laporan = terkunci["laporan"]
    tulis_laporan(laporan, baris_laporan(60))
    konf = tulis_konfigurasi(tmp_path / "tanpa-tanda.json", csv_sintetis, {laporan: None})
    p = tmp_path / "p-kontrol.json"
    p.write_bytes(terkunci["awal_byte"])
    assert latih(konf, terkunci["dasar"], p, "kontrol", "--perluas-uji") == 0
    m = metrics_versi(terkunci["dasar"], "kontrol")
    assert m["uji_ditambahkan_run_ini"] == 12
    assert m["hash_test_set"] != terkunci["awal"].hash_test_set


def test_perluas_uji_hanya_menambah_dari_sumber_biasa_dan_tidak_menyentuh_laporan(
    terkunci, tmp_path
):
    dasar, awal = terkunci["dasar"], terkunci["awal"]
    laporan = baris_laporan(60)
    tulis_laporan(terkunci["laporan"], laporan)
    biasa = tmp_path / "tambahan_biasa.csv"
    tulis_laporan(biasa, baris_laporan(60, awalan="catatan pengurus")[:30])
    konf = tulis_konfigurasi(
        tmp_path / "campur.json", terkunci["utama"], {terkunci["laporan"]: True, biasa: False}
    )
    p = tmp_path / "p-campur.json"
    p.write_bytes(terkunci["awal_byte"])
    assert latih(konf, dasar, p, "campur", "--perluas-uji") == 0
    sesudah = dataset.muat_pembagian(p)
    hash_laporan = {dataset.hash_teks(t) for t, _ in laporan}
    hash_biasa = {
        dataset.hash_teks(t) for t, _ in baris_laporan(60, awalan="catatan pengurus")[:30]
    }
    uji_baru = set(sesudah.uji) - set(awal.uji)
    assert uji_baru and uji_baru <= hash_biasa  # hanya sumber biasa yang boleh masuk uji
    assert hash_laporan.isdisjoint(sesudah.uji) and hash_laporan <= set(sesudah.hash_latih)
    assert awal.uji.items() <= sesudah.uji.items()  # test set hanya bertambah
    assert metrics_versi(dasar, "campur")["uji_ditambahkan_run_ini"] == len(uji_baru)


def test_buat_pembagian_tidak_menaruh_laporan_di_test_set(csv_sintetis, tmp_path):
    laporan = tulis_laporan(tmp_path / "laporan.csv", baris_laporan(60))
    konf = tulis_konfigurasi(tmp_path / "konf.json", csv_sintetis, {laporan: True})
    p = tmp_path / "p.json"
    assert latih(konf, tmp_path / "versi", p, "v0", "--buat-pembagian") == 0
    terkunci = dataset.muat_pembagian(p)
    hash_laporan = {dataset.hash_teks(t) for t, _ in baris_laporan(60)}
    assert hash_laporan.isdisjoint(terkunci.uji) and hash_laporan <= set(terkunci.hash_latih)
    # Test set tetap berasal dari data utama saja: sama dengan penguncian tanpa laporan.
    kontrol = tmp_path / "kontrol"
    kontrol.mkdir()
    tanpa = tulis_konfigurasi(kontrol / "konf.json", csv_sintetis, {})
    assert latih(tanpa, kontrol / "versi", kontrol / "p.json", "v0", "--buat-pembagian") == 0
    assert dataset.muat_pembagian(kontrol / "p.json").uji == terkunci.uji


# --- tingkat fungsi -----------------------------------------------------------------------------


def test_perluas_uji_semua_contoh_baru_hanya_latih_hanya_mencatat_hash_latih(terkunci):
    awal = terkunci["awal"]
    utama = dataset.hapus_duplikat([Contoh(t, k) for t, k in baris_sintetis()]).contoh
    laporan = [Contoh(t, k, hanya_latih=True) for t, k in baris_laporan(30)]
    hasil = dataset.perluas_uji([*utama, *laporan], awal)
    assert hasil.uji == awal.uji
    assert hasil.versi_kunci == awal.versi_kunci
    assert hasil.hash_dataset == awal.hash_dataset  # test set tidak diperluas
    assert hasil.hash_test_set == awal.hash_test_set
    assert set(hasil.hash_latih) == set(awal.hash_latih) | {
        dataset.hash_teks(c.teks) for c in laporan
    }


def test_hapus_duplikat_mempertahankan_tanda_hanya_latih():
    sama_biasa_dulu = [
        Contoh("Pesan yang sama", "normal"),
        Contoh("pesan yang  sama", "normal", True),
    ]
    (satu,) = dataset.hapus_duplikat(sama_biasa_dulu).contoh
    assert satu.hanya_latih is True
    (dua,) = dataset.hapus_duplikat(list(reversed(sama_biasa_dulu))).contoh
    assert dua.hanya_latih is True
    (tiga,) = dataset.hapus_duplikat([Contoh("lain", "promo"), Contoh("lain", "promo")]).contoh
    assert tiga.hanya_latih is False


def test_jaring_pengaman_menolak_laporan_yang_lolos_ke_test_set(terkunci, monkeypatch):
    """Jika `perluas_uji` suatu hari salah, `siapkan_pembagian` tetap menolak."""
    laporan = [Contoh(t, k, hanya_latih=True) for t, k in baris_laporan(30)]
    utama = [Contoh(t, k) for t, k in baris_sintetis()]

    def jahat(contoh, pembagian):
        curang = {**pembagian.uji, dataset.hash_teks(laporan[0].teks): laporan[0].label}
        return replace(pembagian, uji=dict(sorted(curang.items())))

    monkeypatch.setattr(dataset, "perluas_uji", jahat)
    with pytest.raises(dataset.PembagianTidakCocok, match="hanya-latih"):
        dataset.siapkan_pembagian([*utama, *laporan], terkunci["pembagian"], perluas=True)
    assert terkunci["pembagian"].read_bytes() == terkunci["awal_byte"]


# --- konfigurasi ---------------------------------------------------------------------------------


def test_muat_konfigurasi_membaca_hanya_latih_dan_menolak_bukan_boolean(tmp_path, csv_sintetis):
    laporan = tmp_path / "laporan.csv"
    konf = tulis_konfigurasi(tmp_path / "k.json", csv_sintetis, {laporan: True})
    utama, tambahan = dataset.muat_konfigurasi(konf)
    assert (utama.hanya_latih, tambahan.hanya_latih) == (False, True)
    for buruk in ("ya", 1, None):
        isi = json.loads(konf.read_text(encoding="utf-8"))
        isi["sumber"][1]["hanya_latih"] = buruk
        konf.write_text(json.dumps(isi), encoding="utf-8")
        with pytest.raises(dataset.ErrorData, match="hanya_latih"):
            dataset.muat_konfigurasi(konf)


def test_muat_semua_menandai_contoh_dari_sumber_hanya_latih(tmp_path, csv_sintetis):
    laporan = tulis_laporan(tmp_path / "laporan.csv", baris_laporan(5))
    konf = tulis_konfigurasi(tmp_path / "k.json", csv_sintetis, {laporan: True})
    contoh = dataset.muat_semua(dataset.muat_konfigurasi(konf))
    assert sum(c.hanya_latih for c in contoh) == 5
    assert len(contoh) == len(baris_sintetis()) + 5


def test_konfigurasi_repo_menandai_laporan_dan_contoh_tambahan_hanya_latih():
    sumber = {s.path.name: s for s in dataset.muat_konfigurasi(dataset.PATH_KONFIGURASI_DEFAULT)}
    assert sumber["laporan_disetujui.csv"].hanya_latih is True
    assert sumber["contoh_tambahan.csv"].hanya_latih is True
    assert sumber["dataset_sms_spam_v1.csv"].hanya_latih is False


def test_contoh_tambahan_di_repo_memang_tidak_ada_di_test_set_terkunci():
    """Bukti data untuk tanda di atas: 200 contoh tulisan sendiri hanya dipakai melatih."""
    terkunci = dataset.muat_pembagian(dataset.PATH_PEMBAGIAN_DEFAULT)
    sumber = next(
        s
        for s in dataset.muat_konfigurasi(dataset.PATH_KONFIGURASI_DEFAULT)
        if s.path.name == "contoh_tambahan.csv"
    )
    contoh = dataset.muat_csv(sumber.path, sumber.kolom_teks, sumber.kolom_label, sumber.peta_label)
    hash_tambahan = {dataset.hash_teks(c.teks) for c in contoh}
    assert len(hash_tambahan) >= 100  # bukan berkas kosong
    assert hash_tambahan.isdisjoint(terkunci.uji)
    assert hash_tambahan <= set(terkunci.hash_latih)
