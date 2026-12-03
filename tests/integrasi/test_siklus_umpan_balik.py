"""Siklus umpan balik P3: `ml.ekspor_laporan` dan `app.tugas.daftarkan_model --tandai-laporan`."""

from __future__ import annotations

import csv
import json
import os
import stat
from collections.abc import AsyncIterator
from pathlib import Path

import joblib
import pytest
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.ml.model import hash_teks_model
from app.models import DataLatihTambahan, VersiModel
from app.services.privasi import saring_data_pribadi
from app.services.versi_model import BarisLaporan
from app.tugas import daftarkan_model
from app.tugas.daftarkan_model import CsvTidakValid, baca_laporan_csv
from ml import dataset, ekspor_laporan
from ml.dataset import Contoh, ErrorData, muat_csv
from tests.ml.conftest import baris_sintetis, tulis_csv
from tests.ml.test_hanya_latih import baris_laporan, tulis_konfigurasi
from tests.ml.test_hanya_latih import latih as latih_cli
from tests.unit.test_versi_model import metrics, tulis_versi

PETA = {"normal": "normal", "penipuan": "penipuan", "promo": "promo"}


def _baca(path: Path) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ------------------------------------------------------------------ ekspor (Session sinkron)


def _versi(sesi, nama="v1") -> int:
    v = VersiModel(nama=nama, algoritma="linear_svc")
    sesi.add(v)
    sesi.flush()
    return v.id


def _data(sesi, teks: str, label: str = "penipuan", dipakai: int | None = None) -> int:
    d = DataLatihTambahan(teks=teks, label=label, dipakai_di_versi=dipakai)
    sesi.add(d)
    sesi.flush()
    return d.id


@pytest.fixture
def _kosongkan_data(sesi):
    sesi.execute(delete(DataLatihTambahan))


def test_ekspor_hanya_yang_belum_dipakai(sesi, _kosongkan_data, tmp_path):
    id_versi = _versi(sesi)
    sudah = _data(sesi, "sudah dipakai versi sebelumnya", dipakai=id_versi)
    a = _data(sesi, "Menang undian, transfer biaya admin sekarang", "penipuan")
    b = _data(sesi, "Diskon akhir pekan di toko kami", "promo")
    keluaran = tmp_path / "laporan.csv"
    hasil = ekspor_laporan.ekspor(sesi, keluaran)
    baris = _baca(keluaran)
    assert list(baris[0]) == ["teks", "label", "id"]
    assert [int(r["id"]) for r in baris] == [a, b]
    assert str(sudah) not in {r["id"] for r in baris}
    assert (hasil.baru, hasil.dipertahankan, hasil.dilewati_kosong) == (2, 0, 0)
    # Berkasnya terbaca oleh pemuat data latih (kolom teks dan label).
    assert len(muat_csv(keluaran, "teks", "label", PETA)) == 2


def test_ekspor_menyaring_ulang_data_pribadi(sesi, _kosongkan_data, tmp_path):
    _data(sesi, "Hubungi 081234567890 atau budi@contoh.id, lihat https://hadiah.example/klaim")
    keluaran = tmp_path / "laporan.csv"
    ekspor_laporan.ekspor(sesi, keluaran)
    (r,) = _baca(keluaran)
    for bocor in ("081234567890", "budi@contoh.id", "hadiah.example"):
        assert bocor not in r["teks"]
    # Penanda tampilan diubah ke bentuk yang dikenal model (ke_teks_model), bukan "[...]".
    assert "[" not in r["teks"]
    assert r["teks"] == "Hubungi phonetoken atau user@mail.com , lihat urltoken"


def test_ekspor_melewati_teks_yang_kosong_setelah_disaring(sesi, _kosongkan_data, tmp_path):
    _data(sesi, "​​  ")
    ok = _data(sesi, "Pesan yang wajar")
    keluaran = tmp_path / "laporan.csv"
    hasil = ekspor_laporan.ekspor(sesi, keluaran)
    assert hasil.dilewati_kosong == 1 and [int(r["id"]) for r in _baca(keluaran)] == [ok]


def test_ekspor_berkas_hanya_bisa_dibaca_pemilik(sesi, _kosongkan_data, tmp_path):
    _data(sesi, "pesan")
    keluaran = tmp_path / "laporan.csv"
    ekspor_laporan.ekspor(sesi, keluaran)
    assert stat.S_IMODE(os.stat(keluaran).st_mode) == 0o600
    assert not list(tmp_path.glob("*.tmp"))


def test_ekspor_kumulatif_menjaga_baris_lama_dan_menambah_yang_baru(
    sesi, _kosongkan_data, tmp_path
):
    id_versi = _versi(sesi)
    a = _data(sesi, "pesan pertama yang disetujui")
    keluaran = tmp_path / "laporan.csv"
    ekspor_laporan.ekspor(sesi, keluaran)
    # Pelatihan memakai `a` lalu menandainya; ekspor berikutnya tetap menyimpan `a` di berkas
    # supaya pelatihan berikutnya tidak kehilangan data yang dipakai versi sebelumnya.
    sesi.execute(
        DataLatihTambahan.__table__.update()
        .where(DataLatihTambahan.id == a)
        .values(dipakai_di_versi=id_versi)
    )
    b = _data(sesi, "pesan kedua yang disetujui", "promo")
    hasil = ekspor_laporan.ekspor(sesi, keluaran)
    assert [int(r["id"]) for r in _baca(keluaran)] == [a, b]
    assert (hasil.baru, hasil.dipertahankan) == (1, 1)
    # Diulang tanpa data baru: tidak ada perubahan.
    isi = keluaran.read_bytes()
    assert ekspor_laporan.ekspor(sesi, keluaran).baru == 0
    assert keluaran.read_bytes() == isi


def test_ekspor_tanpa_data_menulis_berkas_hanya_berisi_header(sesi, _kosongkan_data, tmp_path):
    keluaran = tmp_path / "laporan.csv"
    ekspor_laporan.ekspor(sesi, keluaran)
    assert keluaran.read_text(encoding="utf-8") == "teks,label,id\n"


@pytest.mark.parametrize(
    "isi",
    ["a,b\n1,2\n", "teks,label,id\nx,penipuan,bukan-angka\n", "teks,label,id\nx,aneh,1\n"],
)
def test_ekspor_berkas_lama_rusak_menghentikan_proses_tanpa_menimpa(
    sesi, _kosongkan_data, tmp_path, isi
):
    keluaran = tmp_path / "laporan.csv"
    keluaran.write_text(isi, encoding="utf-8")
    _data(sesi, "pesan baru")
    with pytest.raises(ErrorData):
        ekspor_laporan.ekspor(sesi, keluaran)
    assert keluaran.read_text(encoding="utf-8") == isi


def test_laporan_disetujui_tidak_ikut_commit():
    """Berkas teks pengguna yang sudah disamarkan harus tertutup `.gitignore`."""
    akar = Path(__file__).resolve().parents[2]
    isi = (akar / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "ml/data/laporan_disetujui.csv" in isi


# ------------------------------------------------------------------ penandaan (CLI)


@pytest.fixture(autouse=True)
async def _bersih(fabrik) -> AsyncIterator[None]:
    async def hapus():
        async with fabrik() as s:
            await s.execute(delete(DataLatihTambahan))
            await s.execute(delete(VersiModel))
            await s.commit()

    await hapus()
    yield
    await hapus()


@pytest.fixture
def _cli(fabrik, monkeypatch):
    """Arahkan CLI ke DB uji (bukan `pabrik_sesi()` bawaan yang terikat satu event loop)."""

    class MesinPalsu:
        async def dispose(self) -> None:
            return None

    monkeypatch.setattr(daftarkan_model, "pabrik_sesi", lambda: fabrik)
    monkeypatch.setattr(daftarkan_model, "ambil_engine", lambda: MesinPalsu())


async def _tambah(fabrik, jumlah: int, awalan: str = "laporan") -> list[tuple[int, str]]:
    """Baris `data_latih_tambahan` dengan teks berbeda-beda; mengembalikan (id, teks)."""
    async with fabrik() as s:
        baris = [
            DataLatihTambahan(teks=f"{awalan} {chr(97 + i) * 4}", label="promo")
            for i in range(jumlah)
        ]
        s.add_all(baris)
        await s.commit()
        return [(b.id, b.teks) for b in baris]


def _csv_laporan(path: Path, baris: list[tuple[int, str]], **kolom_tambahan: str) -> Path:
    """CSV seperti hasil `ml.ekspor_laporan` (teks,label,id), dengan kolom tambahan opsional."""
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["teks", "label", "id", *kolom_tambahan])
        for i, teks in baris:
            w.writerow([teks, "promo", i, *kolom_tambahan.values()])
    return path


def _tulis_bundle(dasar: Path, nama: str, teks: list[str]) -> None:
    joblib.dump(
        {"versi": nama, "hash_latih": sorted(hash_teks_model(t) for t in teks)},
        dasar / nama / "model.joblib",
    )


async def test_cli_tandai_laporan_mendaftarkan_versi_tanpa_mengaktifkan(fabrik, tmp_path, _cli):
    tulis_versi(tmp_path, "v-baru", metrics("v-baru"))
    laporan = await _tambah(fabrik, 3)
    (lain,) = await _tambah(fabrik, 1, awalan="lain")
    _tulis_bundle(tmp_path, "v-baru", [t for _, t in laporan])
    csv_path = _csv_laporan(tmp_path / "laporan.csv", laporan)
    keluaran = await daftarkan_model.jalankan(tmp_path, tandai_csv=csv_path, versi="v-baru")
    assert any("tidak diaktifkan" in k for k in keluaran)
    assert any("3 dari 3" in k for k in keluaran)
    assert any("tidak dipakai versi ini" in k and k.endswith(": 0") for k in keluaran)
    async with fabrik() as s:
        versi = (await s.scalars(select(VersiModel))).one()
        assert versi.nama == "v-baru" and versi.aktif is False  # didaftarkan, tidak diaktifkan
        dipakai = {
            d.id: d.dipakai_di_versi for d in (await s.scalars(select(DataLatihTambahan))).all()
        }
    assert all(dipakai[i] == versi.id for i, _ in laporan)
    assert dipakai[lain[0]] is None


async def test_cli_melaporkan_jumlah_yang_tidak_dipakai(fabrik, tmp_path, _cli):
    tulis_versi(tmp_path, "v1", metrics("v1"))
    laporan = await _tambah(fabrik, 5)
    _tulis_bundle(tmp_path, "v1", [t for _, t in laporan[:2]])
    csv_path = _csv_laporan(tmp_path / "l.csv", laporan)
    keluaran = await daftarkan_model.jalankan(tmp_path, tandai_csv=csv_path, versi="v1")
    assert any("2 dari 5" in k for k in keluaran)
    assert any("tidak dipakai versi ini" in k and k.endswith(": 3") for k in keluaran)


async def test_cli_tidak_percaya_kolom_hash_di_csv(fabrik, tmp_path, _cli):
    """Kolom `hash` di CSV (dipalsukan seolah dari `hash_latih`) diabaikan sepenuhnya."""
    tulis_versi(tmp_path, "v1", metrics("v1"))
    laporan = await _tambah(fabrik, 2)
    _tulis_bundle(tmp_path, "v1", ["pesan lain yang dilatihkan"])
    palsu = hash_teks_model("pesan lain yang dilatihkan")
    csv_path = _csv_laporan(tmp_path / "l.csv", laporan, hash=palsu, hash_latih=palsu)
    keluaran = await daftarkan_model.jalankan(tmp_path, tandai_csv=csv_path, versi="v1")
    assert any("0 dari 2" in k for k in keluaran)
    async with fabrik() as s:
        assert set((await s.scalars(select(DataLatihTambahan.dipakai_di_versi))).all()) == {None}


async def test_cli_bundle_tanpa_hash_latih_ditolak_dan_tidak_menandai(fabrik, tmp_path, _cli):
    tulis_versi(tmp_path, "v1", metrics("v1"))
    laporan = await _tambah(fabrik, 1)
    joblib.dump({"versi": "v1"}, tmp_path / "v1" / "model.joblib")
    csv_path = _csv_laporan(tmp_path / "l.csv", laporan)
    with pytest.raises(daftarkan_model.ModelTidakValid):
        await daftarkan_model.jalankan(tmp_path, tandai_csv=csv_path, versi="v1")
    async with fabrik() as s:
        assert await s.scalar(select(DataLatihTambahan.dipakai_di_versi)) is None


def test_main_mengubah_galat_bundle_menjadi_pesan_dan_kode_2(tmp_path, monkeypatch, capsys):
    async def jalankan_palsu(*a, **k):
        raise daftarkan_model.ModelTidakValid("bundle tidak memuat hash_latih")

    monkeypatch.setattr(daftarkan_model, "jalankan", jalankan_palsu)
    csv_path = _csv_laporan(tmp_path / "l.csv", [(1, "x")])
    assert daftarkan_model.main(["--tandai-laporan", str(csv_path), "--versi", "v1"]) == 2
    assert "hash_latih" in capsys.readouterr().err


async def test_cli_tandai_laporan_tidak_menimpa_versi_aktif_yang_sudah_ada(fabrik, tmp_path, _cli):
    tulis_versi(tmp_path, "v1", metrics("v1", tanggal="2026-12-01T00:00:00+00:00"))
    await daftarkan_model.jalankan(tmp_path)  # v1 menjadi aktif
    tulis_versi(tmp_path, "v2", metrics("v2", tanggal="2026-12-03T00:00:00+00:00"))
    laporan = await _tambah(fabrik, 1)
    _tulis_bundle(tmp_path, "v2", [t for _, t in laporan])
    await daftarkan_model.jalankan(
        tmp_path, tandai_csv=_csv_laporan(tmp_path / "l.csv", laporan), versi="v2"
    )
    async with fabrik() as s:
        aktif = (await s.scalars(select(VersiModel.nama).where(VersiModel.aktif))).all()
    assert list(aktif) == ["v1"]


async def test_cli_tanpa_argumen_mendaftarkan_semua_dan_idempoten(fabrik, tmp_path, _cli):
    tulis_versi(tmp_path, "lama", metrics("lama", tanggal="2026-12-01T00:00:00+00:00"))
    tulis_versi(tmp_path, "baru", metrics("baru", tanggal="2026-12-03T00:00:00+00:00"))
    k1 = await daftarkan_model.jalankan(tmp_path)
    k2 = await daftarkan_model.jalankan(tmp_path)
    assert any("diaktifkan: baru" in k for k in k1)
    assert not any("diaktifkan" in k for k in k2)
    async with fabrik() as s:
        assert len((await s.scalars(select(VersiModel))).all()) == 2


async def test_cli_versi_tidak_ada_di_disk_ditolak_tanpa_mengubah_apa_apa(fabrik, tmp_path, _cli):
    laporan = await _tambah(fabrik, 1)
    csv_path = _csv_laporan(tmp_path / "l.csv", laporan)
    for nama in ("tidak-ada", "../x"):
        with pytest.raises(daftarkan_model.VersiTidakDitemukan):
            await daftarkan_model.jalankan(tmp_path, tandai_csv=csv_path, versi=nama)
    async with fabrik() as s:
        assert await s.scalar(select(DataLatihTambahan.dipakai_di_versi)) is None


async def test_siklus_lengkap_latih_nyata_lalu_tandai_hanya_yang_benar_dipakai(
    fabrik, tmp_path, _cli
):
    """`ml.train` sungguhan, lalu penandaan: hash yang dipakai harus sama dengan `hash_latih`."""
    utama = tulis_csv(tmp_path / "utama.csv", baris_sintetis())
    laporan_csv = tmp_path / "laporan.csv"
    konf = tulis_konfigurasi(tmp_path / "konf.json", utama, {laporan_csv: True})
    dasar, pembagian = tmp_path / "versi", tmp_path / "p.json"
    assert latih_cli(konf, dasar, pembagian, "v-lama", "--buat-pembagian") == 0  # tanpa laporan

    kunci = dataset.muat_pembagian(pembagian)
    utama_dedup = dataset.hapus_duplikat([Contoh(t, k) for t, k in baris_sintetis()]).contoh
    di_uji = next(c for c in utama_dedup if dataset.hash_teks(c.teks) in kunci.uji)
    label_lain = next(k for k in dataset.LABEL_VALID if k != di_uji.label)
    isi = [(t, k) for t, k in baris_laporan(12)]  # pesan baru: dipakai
    isi += [(di_uji.teks, label_lain)]  # berlawanan dengan test set: dibuang (test set menang)
    isi += [
        ("pesan pasangan konflik", "normal"),
        ("pesan pasangan konflik", "promo"),
    ]  # saling bertentangan
    async with fabrik() as s:
        baris_db = [DataLatihTambahan(teks=t, label=k) for t, k in isi]
        s.add_all(baris_db)
        await s.commit()
        ids = [b.id for b in baris_db]
    with open(laporan_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["teks", "label", "id"])
        w.writerows((t, k, i) for (t, k), i in zip(isi, ids, strict=True))

    with pytest.warns(UserWarning, match="berkonflik dengan contoh di test set"):
        assert latih_cli(konf, dasar, pembagian, "v-baru") == 0
    baru = json.loads((dasar / "v-baru" / "metrics.json").read_text(encoding="utf-8"))
    lama = json.loads((dasar / "v-lama" / "metrics.json").read_text(encoding="utf-8"))
    assert baru["konflik_dengan_uji_dibuang"] == 1
    assert baru["konflik_dibuang"]["teks"] == lama["konflik_dibuang"]["teks"] + 1  # pasangan

    # Versi lama tidak pernah melihat laporan: 0 baris. Versi baru: tepat yang dilatihkan.
    k_lama = await daftarkan_model.jalankan(dasar, tandai_csv=laporan_csv, versi="v-lama")
    assert any("0 dari 15" in k for k in k_lama)
    async with fabrik() as s:
        assert set((await s.scalars(select(DataLatihTambahan.dipakai_di_versi))).all()) == {None}
    k_baru = await daftarkan_model.jalankan(dasar, tandai_csv=laporan_csv, versi="v-baru")
    assert any("12 dari 15" in k for k in k_baru)
    assert any("tidak dipakai versi ini" in k and k.endswith(": 3") for k in k_baru)
    async with fabrik() as s:
        id_baru = await s.scalar(select(VersiModel.id).where(VersiModel.nama == "v-baru"))
        ditandai = {
            d.id for d in (await s.scalars(select(DataLatihTambahan))).all()
            if d.dipakai_di_versi == id_baru
        }  # fmt: skip
    assert ditandai == set(ids[:12])  # hanya 12 pesan baru
    assert set(ids[12:]).isdisjoint(ditandai)  # konflik tidak ditandai


async def test_siklus_ujung_ke_ujung_dari_db_lewat_ekspor_sampai_tandai(
    fabrik, engine, tmp_path, _cli
):
    """DB -> `ekspor_laporan.ekspor` -> `ml.train` -> penandaan, dengan data pribadi di teks.

    Berbeda dari test di atas yang menulis CSV berteks polos: di sini CSV dibuat oleh ekspor
    sungguhan, jadi teksnya sudah berupa `phonetoken`/`numtoken`/`urltoken`, dan penandaan
    harus tetap menemukan tepat baris yang dilatihkan.
    """
    utama = tulis_csv(tmp_path / "utama.csv", baris_sintetis())
    laporan_csv = tmp_path / "laporan.csv"
    konf = tulis_konfigurasi(tmp_path / "konf.json", utama, {laporan_csv: True})
    dasar, pembagian = tmp_path / "versi", tmp_path / "p.json"
    assert latih_cli(konf, dasar, pembagian, "v-lama", "--buat-pembagian") == 0  # sebelum ekspor

    polos = baris_laporan(12)
    bersih_dua = saring_data_pribadi(  # sudah disamarkan saat disetujui: "[angka]", "[nomor HP]"
        "Tagihan listrik bulan ini Rp 15.000.000 harap transfer ke rekening 1234567890 "
        "dan konfirmasi ke +62 813 9876 5432"
    )
    pribadi = [
        (  # teks mentah: ekspor harus menyamarkannya sendiri (jaring pengaman kedua)
            "Selamat anda menang undian hadiah, hubungi 0812-3456-7890 atau budi@contoh.id, "
            "klaim di https://hadiah-bri.example/klaim sebelum Rp 25.000.000 hangus",
            "penipuan",
        ),
        (bersih_dua, "penipuan"),
        (
            "Promo cashback akhir pekan, info lengkap di www.tokoku.example "
            "atau hubungi 0857 1111 2222",
            "promo",
        ),
    ]
    # Setelah disamarkan kedua teks ini sama persis tetapi berlabel beda: konflik, dibuang.
    konflik = [
        ("Segera hubungi 0812-3456-7890 untuk klaim hadiah", "penipuan"),
        ("Segera hubungi 0813 9999 8888 untuk klaim hadiah", "promo"),
    ]
    isi = [*polos, *pribadi, *konflik]
    async with fabrik() as s:
        baris_db = [DataLatihTambahan(teks=t, label=k) for t, k in isi]
        s.add_all(baris_db)
        await s.commit()
        ids = [b.id for b in baris_db]
    id_dipakai = set(ids[: len(polos) + len(pribadi)])
    id_konflik = set(ids[len(polos) + len(pribadi) :])

    with Session(engine) as sesi_ekspor:
        hasil = ekspor_laporan.ekspor(sesi_ekspor, laporan_csv)
    assert hasil.baru == len(isi)
    baris_csv = _baca(laporan_csv)
    gabungan = "\n".join(r["teks"] for r in baris_csv)
    for token in ("phonetoken", "numtoken", "urltoken", "user@mail.com"):
        assert token in gabungan
    for bocor in (
        "0812", "3456", "9876", "1111 2222", "budi", "contoh.id", "hadiah-bri", "tokoku",
        "25.000.000", "15.000.000", "1234567890", "[",
    ):  # fmt: skip
        assert bocor not in gabungan

    assert latih_cli(konf, dasar, pembagian, "v-baru") == 0
    baru = json.loads((dasar / "v-baru" / "metrics.json").read_text(encoding="utf-8"))
    lama = json.loads((dasar / "v-lama" / "metrics.json").read_text(encoding="utf-8"))
    assert baru["konflik_dibuang"]["teks"] == lama["konflik_dibuang"]["teks"] + 1  # pasangan

    # Versi yang tidak pernah melihat laporan: tidak ada baris yang ditandai.
    k_lama = await daftarkan_model.jalankan(dasar, tandai_csv=laporan_csv, versi="v-lama")
    assert any(f"0 dari {len(isi)}" in k for k in k_lama)
    async with fabrik() as s:
        assert set((await s.scalars(select(DataLatihTambahan.dipakai_di_versi))).all()) == {None}

    # Versi yang melatihnya: tepat baris yang masuk `hash_latih`, bukan pasangan konflik.
    k_baru = await daftarkan_model.jalankan(dasar, tandai_csv=laporan_csv, versi="v-baru")
    assert any(f"{len(id_dipakai)} dari {len(isi)}" in k for k in k_baru)
    assert any("tidak dipakai versi ini" in k and k.endswith(": 2") for k in k_baru)
    async with fabrik() as s:
        id_baru = await s.scalar(select(VersiModel.id).where(VersiModel.nama == "v-baru"))
        ditandai = {
            d.id for d in (await s.scalars(select(DataLatihTambahan))).all()
            if d.dipakai_di_versi == id_baru
        }  # fmt: skip
    assert ditandai == id_dipakai
    assert ditandai.isdisjoint(id_konflik)


def test_baca_laporan_csv_menolak_berkas_tidak_sah(tmp_path):
    with pytest.raises(CsvTidakValid):
        baca_laporan_csv(tmp_path / "tidak-ada.csv")
    kasus = {
        "tanpa_id.csv": "teks,label\nx,promo\n",
        "tanpa_teks.csv": "label,id\npromo,3\n",
        "bukan_angka.csv": "teks,label,id\nx,promo,abc\n",
        "nol.csv": "teks,label,id\nx,promo,0\n",
        "negatif.csv": "teks,label,id\nx,promo,-3\n",
        "kosong.csv": "",
        "id_ganda_teks_beda.csv": "teks,label,id\nx,promo,4\ny,promo,4\n",
    }
    for nama, isi in kasus.items():
        path = tmp_path / nama
        path.write_text(isi, encoding="utf-8")
        with pytest.raises(CsvTidakValid):
            baca_laporan_csv(path)
    ok = tmp_path / "ok.csv"
    ok.write_text('teks,label,id\n"halo, dunia",promo,7\ny,promo,9\ny,promo,9\n', encoding="utf-8")
    assert baca_laporan_csv(ok) == [BarisLaporan(7, "halo, dunia"), BarisLaporan(9, "y")]


def test_main_mensyaratkan_tandai_laporan_dan_versi_bersama(tmp_path, capsys):
    with pytest.raises(SystemExit) as e:
        daftarkan_model.main(["--versi", "v1"])
    assert e.value.code == 2
    with pytest.raises(SystemExit):
        daftarkan_model.main(["--tandai-laporan", str(tmp_path / "x.csv")])
    assert "harus dipakai bersama" in capsys.readouterr().err


# ------------------------------------------------------------------ ekspor ulang (berkas lama)


def _tulis_csv_lama(path: Path, baris: list[tuple[str, str, int]]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(("teks", "label", "id"))
        w.writerows(baris)


def test_ekspor_ulang_menyamarkan_nomor_yang_lolos_pada_aturan_lama(
    sesi, _kosongkan_data, tmp_path
):
    mentah = "Hubungi 0812 - 3456 - 7890 atau telp (021) 5551234 sekarang"
    a = _data(sesi, mentah)
    b = _data(sesi, "Rek 4111  1111  1111  1111 atas nama CS", "promo")
    keluaran = tmp_path / "laporan.csv"
    # Ekspor lama: CSV memuat teks mentah (aturan lama tidak mengenal pemisah lebar).
    _tulis_csv_lama(keluaran, [(mentah, "penipuan", a), ("Rek 4111  1111  1111  1111", "promo", b)])
    hasil = ekspor_laporan.ekspor(sesi, keluaran)
    isi = keluaran.read_text(encoding="utf-8")
    for bocor in ("0812", "3456", "7890", "5551234", "4111", "1111"):
        assert bocor not in isi
    baris = {int(r["id"]): r for r in _baca(keluaran)}
    assert baris[a]["teks"] == "Hubungi phonetoken atau telp numtoken sekarang"
    assert baris[b]["teks"] == "Rek numtoken atas nama CS"
    assert (hasil.baru, hasil.dipertahankan, hasil.diperbarui) == (0, 2, 2)


def test_ekspor_ulang_membuang_id_yang_hilang_dari_db(sesi, _kosongkan_data, tmp_path):
    ada = _data(sesi, "pesan yang masih ada")
    keluaran = tmp_path / "laporan.csv"
    _tulis_csv_lama(keluaran, [("pesan yang dihapus", "penipuan", ada + 1000), ("x", "promo", ada)])
    hasil = ekspor_laporan.ekspor(sesi, keluaran)
    assert [int(r["id"]) for r in _baca(keluaran)] == [ada]
    assert _baca(keluaran)[0]["teks"] == "pesan yang masih ada"
    assert hasil.dibuang == 1


def test_ekspor_ulang_mengikuti_label_terbaru_dari_db(sesi, _kosongkan_data, tmp_path):
    id_versi = _versi(sesi)
    a = _data(sesi, "pesan diskon", "promo", dipakai=id_versi)  # sudah dipakai, ada di CSV lama
    sudah_dipakai_tak_ada_di_csv = _data(sesi, "pesan lain", "normal", dipakai=id_versi)
    keluaran = tmp_path / "laporan.csv"
    _tulis_csv_lama(keluaran, [("pesan diskon", "penipuan", a)])
    hasil = ekspor_laporan.ekspor(sesi, keluaran)
    (r,) = _baca(keluaran)
    assert (int(r["id"]), r["label"]) == (a, "promo")
    assert str(sudah_dipakai_tak_ada_di_csv) not in {x["id"] for x in _baca(keluaran)}
    assert hasil.diperbarui == 1 and hasil.dibuang == 0


def test_ekspor_ulang_idempoten_dan_tidak_merusak_token_model(sesi, _kosongkan_data, tmp_path):
    _data(sesi, "Klik https://a.co/x telp 0812-3456-7890 rek 1234567890 a@b.co")
    keluaran = tmp_path / "laporan.csv"
    ekspor_laporan.ekspor(sesi, keluaran)
    pertama = keluaran.read_bytes()
    hasil = ekspor_laporan.ekspor(sesi, keluaran)
    assert keluaran.read_bytes() == pertama
    assert (hasil.baru, hasil.dipertahankan, hasil.diperbarui, hasil.dibuang) == (0, 1, 0, 0)
    (r,) = _baca(keluaran)
    assert r["teks"] == "Klik urltoken telp phonetoken rek numtoken user@mail.com"


def test_ekspor_ulang_membuang_baris_lama_yang_kini_kosong(sesi, _kosongkan_data, tmp_path):
    a = _data(sesi, "​​  ")  # kosong setelah disaring
    ok = _data(sesi, "pesan wajar")
    keluaran = tmp_path / "laporan.csv"
    _tulis_csv_lama(keluaran, [("lama", "penipuan", a), ("pesan wajar", "penipuan", ok)])
    hasil = ekspor_laporan.ekspor(sesi, keluaran)
    assert [int(r["id"]) for r in _baca(keluaran)] == [ok]
    assert hasil.dibuang == 1 and hasil.dilewati_kosong == 0


def test_main_db_mati_pesan_singkat_dan_kode_tidak_nol(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://x:y@127.0.0.1:1/z?connect_timeout=2")
    keluaran = tmp_path / "laporan.csv"
    kode = ekspor_laporan.main(["--keluaran", str(keluaran)])
    galat = capsys.readouterr().err
    assert kode == 2
    assert "GAGAL: database tidak bisa dipakai (OperationalError)" in galat
    assert "Traceback" not in galat and len(galat.splitlines()) <= 2
    assert not keluaran.exists()
