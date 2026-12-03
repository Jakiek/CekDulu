"""Registri versi model, aktivasi, dan model aktif di aplikasi (DB PostgreSQL sungguhan).

Dua versi bawaan di `ml/model/versi/` dipakai untuk uji yang butuh model sungguhan; versi buatan
di `tmp_path` (berkas model palsu) untuk uji yang hanya menyangkut registri dan aturan aktivasi.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from pathlib import Path

import joblib
import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import OperationalError

from app.main import app
from app.ml.model import (
    ModelTidakDitemukan,
    ModelTidakValid,
    daftar_versi_disk,
    dir_versi,
    hash_teks_model,
    muat_model,
)
from app.models import DataLatihTambahan, Pemeriksaan, VersiModel
from app.services.versi_model import (
    BarisLaporan,
    BerkasModelHilang,
    PenyediaModel,
    PerluKonfirmasi,
    VersiTidakDitemukan,
    aktifkan_versi,
    daftarkan_dari_disk,
    tandai_laporan,
)
from ml.dataset import DIR_VERSI_MODEL
from tests.integrasi.test_halaman import _semua_pemeriksaan
from tests.unit.test_versi_model import HASH_B, metrics, tulis_versi

PERTAMA = "20261202-f389b07b"
KEDUA = "20261203-4fc3f148"


@pytest.fixture(autouse=True)
async def _bersih(fabrik) -> AsyncIterator[None]:
    await _hapus(fabrik)
    yield
    await _hapus(fabrik)


async def _hapus(fabrik) -> None:
    async with fabrik() as s:
        await s.execute(delete(DataLatihTambahan))
        await s.execute(delete(Pemeriksaan))
        await s.execute(delete(VersiModel))
        await s.commit()


async def _daftar(fabrik, dasar: Path, **kw):
    async with fabrik() as s:
        return await daftarkan_dari_disk(s, dasar, **kw)


async def _baris(fabrik) -> dict[str, VersiModel]:
    async with fabrik() as s:
        return {b.nama: b for b in (await s.scalars(select(VersiModel))).all()}


async def _aktif(fabrik) -> list[str]:
    async with fabrik() as s:
        return sorted((await s.scalars(select(VersiModel.nama).where(VersiModel.aktif))).all())


async def _aktifkan(fabrik, nama: str, dasar: Path, *, konfirmasi: bool = False, oleh: int = 1):
    async with fabrik() as s:
        return await aktifkan_versi(s, nama, konfirmasi=konfirmasi, oleh=oleh, dasar=dasar)


def _tiga_versi(dasar: Path) -> None:
    for nama, hari in (("lama", 1), ("tengah", 2), ("baru", 3)):
        tulis_versi(dasar, nama, metrics(nama, tanggal=f"2026-12-0{hari}T00:00:00+00:00"))


# ------------------------------------------------------------------ registri


async def test_registri_idempoten_dan_mengisi_kolom_dari_metrics(fabrik, tmp_path):
    tulis_versi(
        tmp_path,
        "v1",
        metrics("v1", f1=0.91, recall=0.82, latih=1111, tanggal="2026-12-03T01:10:43+00:00"),
    )
    h1 = await _daftar(fabrik, tmp_path)
    h2 = await _daftar(fabrik, tmp_path)
    assert h1.terdaftar == h2.terdaftar == ["v1"]
    assert h1.diaktifkan == "v1" and h2.diaktifkan is None
    baris = await _baris(fabrik)
    assert list(baris) == ["v1"]
    v = baris["v1"]
    assert (v.algoritma, v.f1_macro, v.recall_penipuan, v.jumlah_data) == (
        "linear_svc",
        0.91,
        0.82,
        1111,
    )
    assert v.dilatih_pada.isoformat() == "2026-12-03T01:10:43+00:00"
    assert v.aktif is True


async def test_upsert_memperbarui_kolom_tetapi_tidak_mengubah_aktif(fabrik, tmp_path):
    tulis_versi(tmp_path, "v1", metrics("v1", f1=0.9))
    tulis_versi(tmp_path, "v2", metrics("v2", f1=0.8, tanggal="2026-12-01T00:00:00+00:00"))
    await _daftar(fabrik, tmp_path)
    assert await _aktif(fabrik) == ["v1"]
    tulis_versi(tmp_path, "v2", metrics("v2", f1=0.95, tanggal="2026-12-01T00:00:00+00:00"))
    await _daftar(fabrik, tmp_path)
    baris = await _baris(fabrik)
    assert baris["v2"].f1_macro == 0.95 and baris["v2"].aktif is False
    assert await _aktif(fabrik) == ["v1"]


async def test_aktivasi_pertama_memilih_yang_terbaru_dan_tidak_berubah_sesudahnya(fabrik, tmp_path):
    _tiga_versi(tmp_path)
    hasil = await _daftar(fabrik, tmp_path)
    assert hasil.diaktifkan == "baru"
    assert await _aktif(fabrik) == ["baru"]
    tulis_versi(tmp_path, "lebih-baru", metrics("lebih-baru", tanggal="2026-12-04T00:00:00+00:00"))
    assert (await _daftar(fabrik, tmp_path)).diaktifkan is None
    assert await _aktif(fabrik) == ["baru"]


async def test_dua_pendaftaran_paralel_tidak_melanggar_unique(fabrik, tmp_path):
    _tiga_versi(tmp_path)
    hasil = await asyncio.gather(*[_daftar(fabrik, tmp_path) for _ in range(6)])
    assert sum(h.diaktifkan is not None for h in hasil) == 1
    assert sorted(await _baris(fabrik)) == ["baru", "lama", "tengah"]
    assert await _aktif(fabrik) == ["baru"]


async def test_pendaftaran_paralel_dari_dua_isi_folder_berbeda_tetap_satu_aktif(fabrik, tmp_path):
    """Dua VM dengan image berbeda: yang satu belum punya versi terbaru."""
    a, b = tmp_path / "a", tmp_path / "b"
    for nama, hari in (("lama", 1), ("baru", 3)):
        tulis_versi(b, nama, metrics(nama, tanggal=f"2026-12-0{hari}T00:00:00+00:00"))
    tulis_versi(a, "lama", metrics("lama", tanggal="2026-12-01T00:00:00+00:00"))
    await asyncio.gather(_daftar(fabrik, a), _daftar(fabrik, b), _daftar(fabrik, a))
    assert len(await _aktif(fabrik)) == 1


async def test_nama_tidak_valid_dan_path_traversal_ditolak_registri(fabrik, tmp_path):
    tulis_versi(tmp_path, "ok")
    tulis_versi(tmp_path, "bad name")
    tulis_versi(tmp_path, "a.b")
    luar = tmp_path.parent / f"{tmp_path.name}-luar"
    tulis_versi(luar, "korban")
    (tmp_path / "licik").symlink_to(luar / "korban", target_is_directory=True)
    hasil = await _daftar(fabrik, tmp_path)
    assert hasil.terdaftar == ["ok"]
    assert sorted(await _baris(fabrik)) == ["ok"]
    for nama in ("../ok", "..", "a/b", "", "bad name", "licik", "tidak-ada"):
        with pytest.raises(VersiTidakDitemukan):
            await _daftar(fabrik, tmp_path, hanya=nama)
    assert sorted(await _baris(fabrik)) == ["ok"]


async def test_metrics_dengan_nama_berbeda_dari_folder_dilewati(fabrik, tmp_path):
    tulis_versi(tmp_path, "asli", metrics("palsu"))
    hasil = await _daftar(fabrik, tmp_path)
    assert hasil.terdaftar == [] and hasil.dilewati[0][0] == "asli"
    assert await _baris(fabrik) == {}


async def test_daftar_hanya_satu_versi_tanpa_mengaktifkan(fabrik, tmp_path):
    _tiga_versi(tmp_path)
    hasil = await _daftar(fabrik, tmp_path, hanya="lama", aktifkan_jika_kosong=False)
    assert hasil.terdaftar == ["lama"] and hasil.diaktifkan is None
    assert await _aktif(fabrik) == []


# ------------------------------------------------------------------ aktivasi


async def _dua_versi(fabrik, dasar: Path, **kw) -> None:
    """`lama` (aktif nanti: `baru`) dengan metrik yang bisa diatur lewat `kw` untuk `lama`."""
    tulis_versi(dasar, "baru", metrics("baru", tanggal="2026-12-03T00:00:00+00:00"))
    tulis_versi(dasar, "lama", metrics("lama", tanggal="2026-12-01T00:00:00+00:00", **kw))
    await _daftar(fabrik, dasar)
    assert await _aktif(fabrik) == ["baru"]


async def test_aktivasi_lebih_buruk_tanpa_konfirmasi_ditolak_server(fabrik, tmp_path):
    await _dua_versi(fabrik, tmp_path, f1=0.5)
    with pytest.raises(PerluKonfirmasi) as e:
        await _aktifkan(fabrik, "lama", tmp_path)
    assert e.value.perbandingan.lebih_buruk
    assert await _aktif(fabrik) == ["baru"]


async def test_aktivasi_recall_penipuan_lebih_rendah_juga_ditolak(fabrik, tmp_path):
    await _dua_versi(fabrik, tmp_path, f1=0.99, recall=0.5)
    with pytest.raises(PerluKonfirmasi):
        await _aktifkan(fabrik, "lama", tmp_path)
    assert await _aktif(fabrik) == ["baru"]


async def test_aktivasi_lebih_buruk_dengan_konfirmasi_berhasil_dan_dicatat(
    fabrik, tmp_path, caplog
):
    await _dua_versi(fabrik, tmp_path, f1=0.5)
    caplog.set_level(logging.INFO)
    hasil = await _aktifkan(fabrik, "lama", tmp_path, konfirmasi=True, oleh=42)
    assert (hasil.nama, hasil.sebelumnya, hasil.berubah) == ("lama", "baru", True)
    assert await _aktif(fabrik) == ["lama"]
    log = " ".join(r.getMessage() for r in caplog.records)
    assert "admin_id=42" in log and "baru -> lama" in log


async def test_aktivasi_tidak_lebih_buruk_tanpa_konfirmasi_berhasil(fabrik, tmp_path):
    await _dua_versi(fabrik, tmp_path, f1=0.99, recall=0.99)
    await _aktifkan(fabrik, "lama", tmp_path)
    assert await _aktif(fabrik) == ["lama"]


async def test_aktivasi_test_set_berbeda_butuh_konfirmasi(fabrik, tmp_path):
    await _dua_versi(fabrik, tmp_path, hash_uji=HASH_B, f1=0.99, recall=0.99)
    with pytest.raises(PerluKonfirmasi) as e:
        await _aktifkan(fabrik, "lama", tmp_path)
    assert not e.value.perbandingan.sebanding
    await _aktifkan(fabrik, "lama", tmp_path, konfirmasi=True)
    assert await _aktif(fabrik) == ["lama"]


async def test_aktivasi_tanpa_versi_aktif_tidak_butuh_pembanding(fabrik, tmp_path):
    tulis_versi(tmp_path, "v1")
    await _daftar(fabrik, tmp_path, aktifkan_jika_kosong=False)
    assert await _aktif(fabrik) == []
    hasil = await _aktifkan(fabrik, "v1", tmp_path)
    assert hasil.sebelumnya is None and await _aktif(fabrik) == ["v1"]


async def test_aktivasi_versi_yang_sudah_aktif_tidak_mengubah_apa_apa(fabrik, tmp_path):
    await _dua_versi(fabrik, tmp_path)
    hasil = await _aktifkan(fabrik, "baru", tmp_path)
    assert hasil.berubah is False and await _aktif(fabrik) == ["baru"]


async def test_aktivasi_versi_tidak_terdaftar_atau_nama_tidak_valid(fabrik, tmp_path):
    await _dua_versi(fabrik, tmp_path)
    for nama in ("tidak-ada", "../baru", "", "a/b", "baru\n", "x" * 100):
        with pytest.raises(VersiTidakDitemukan):
            await _aktifkan(fabrik, nama, tmp_path, konfirmasi=True)
    assert await _aktif(fabrik) == ["baru"]


async def test_aktivasi_baris_db_bernama_traversal_ditolak_walau_ada_di_tabel(fabrik, tmp_path):
    await _dua_versi(fabrik, tmp_path)
    async with fabrik() as s:
        s.add(VersiModel(nama="../baru", algoritma="x"))
        await s.commit()
    with pytest.raises(VersiTidakDitemukan):
        await _aktifkan(fabrik, "../baru", tmp_path, konfirmasi=True)
    assert await _aktif(fabrik) == ["baru"]


async def test_aktivasi_berkas_model_hilang_ditolak(fabrik, tmp_path):
    await _dua_versi(fabrik, tmp_path)
    (tmp_path / "lama" / "model.joblib").unlink()
    with pytest.raises(BerkasModelHilang):
        await _aktifkan(fabrik, "lama", tmp_path, konfirmasi=True)
    assert await _aktif(fabrik) == ["baru"]


async def test_aktivasi_paralel_ke_dua_versi_berbeda_tetap_satu_aktif(fabrik, tmp_path):
    _tiga_versi(tmp_path)
    await _daftar(fabrik, tmp_path)
    await asyncio.gather(
        _aktifkan(fabrik, "lama", tmp_path, konfirmasi=True),
        _aktifkan(fabrik, "tengah", tmp_path, konfirmasi=True),
        _aktifkan(fabrik, "lama", tmp_path, konfirmasi=True),
    )
    assert len(await _aktif(fabrik)) == 1


# ------------------------------------------------------------------ penandaan laporan


def _teks_unik(i: int, awalan: str = "contoh") -> str:
    """Teks yang hash-nya berbeda untuk tiap `i` (angka dilebur praproses, huruf tidak)."""
    return f"{awalan} {chr(97 + i % 26) * 4}{chr(97 + i // 26) * 3}"


def tulis_bundle(dasar: Path, nama: str, teks_dilatih: list[str], **tambahan) -> Path:
    """Ganti `model.joblib` versi `nama` dengan bundle minimal yang memuat `hash_latih` benar."""
    bundle = {
        "versi": nama,
        "hash_latih": sorted(hash_teks_model(t) for t in teks_dilatih),
        **tambahan,
    }
    path = dasar / nama / "model.joblib"
    joblib.dump(bundle, path)
    return path


def tulis_bundle_luar(path: Path, nama: str, teks: list[str]) -> Path:
    joblib.dump({"versi": nama, "hash_latih": [hash_teks_model(t) for t in teks]}, path)
    return path


async def _tambah_data(
    fabrik, jumlah: int, dipakai: str | None = None, awalan: str = "contoh"
) -> list[BarisLaporan]:
    async with fabrik() as s:
        id_versi = None
        if dipakai:
            id_versi = await s.scalar(select(VersiModel.id).where(VersiModel.nama == dipakai))
        baris = [
            DataLatihTambahan(
                teks=_teks_unik(i, awalan), label="penipuan", dipakai_di_versi=id_versi
            )
            for i in range(jumlah)
        ]
        s.add_all(baris)
        await s.commit()
        return [BarisLaporan(b.id, b.teks) for b in baris]


async def _pemakaian(fabrik) -> dict[int, int | None]:
    async with fabrik() as s:
        return {
            b.id: b.dipakai_di_versi for b in (await s.scalars(select(DataLatihTambahan))).all()
        }


async def _id_versi(fabrik, nama: str) -> int:
    async with fabrik() as s:
        return await s.scalar(select(VersiModel.id).where(VersiModel.nama == nama))


async def _tandai(fabrik, baris, nama: str, dasar: Path):
    async with fabrik() as s:
        return await tandai_laporan(s, baris, nama, dasar=dasar)


async def test_tandai_laporan_hanya_mengisi_yang_masih_null(fabrik, tmp_path):
    _tiga_versi(tmp_path)
    await _daftar(fabrik, tmp_path)
    sudah = await _tambah_data(fabrik, 2, dipakai="lama", awalan="lama")
    baru = await _tambah_data(fabrik, 3, awalan="baru")
    lain = await _tambah_data(fabrik, 1, awalan="lain")
    tulis_bundle(tmp_path, "baru", [b.teks for b in [*sudah, *baru]])
    hantu = BarisLaporan(999_999_999, sudah[0].teks)  # teks dilatihkan, tetapi id tidak ada di DB
    hasil = await _tandai(fabrik, [*sudah, *baru, hantu], "baru", tmp_path)
    assert (hasil.unik, hasil.dipakai, hasil.tidak_dipakai) == (6, 6, 0)
    assert (hasil.ditandai, hasil.sudah_ditandai, hasil.tidak_ada_di_db) == (3, 2, 1)
    pemakaian = await _pemakaian(fabrik)
    id_baru, id_lama = await _id_versi(fabrik, "baru"), await _id_versi(fabrik, "lama")
    assert all(pemakaian[b.id] == id_baru for b in baru)
    assert all(pemakaian[b.id] == id_lama for b in sudah)  # tidak ditimpa
    assert pemakaian[lain[0].id] is None  # tidak ada di daftar
    ulang = await _tandai(fabrik, baru, "baru", tmp_path)  # dipanggil ulang: idempoten
    assert (ulang.ditandai, ulang.sudah_ditandai) == (0, 3)


async def test_tandai_ke_versi_lama_yang_tidak_pernah_melihat_laporan_menandai_nol_baris(
    fabrik, tmp_path
):
    tulis_versi(tmp_path, "lama", metrics("lama", tanggal="2026-12-01T00:00:00+00:00"))
    tulis_versi(tmp_path, "baru", metrics("baru", tanggal="2026-12-03T00:00:00+00:00"))
    await _daftar(fabrik, tmp_path)
    laporan = await _tambah_data(fabrik, 5)
    tulis_bundle(tmp_path, "lama", [_teks_unik(i, "sms biasa") for i in range(20)])
    tulis_bundle(tmp_path, "baru", [b.teks for b in laporan])
    hasil = await _tandai(fabrik, laporan, "lama", tmp_path)
    assert (hasil.ditandai, hasil.tidak_dipakai, hasil.dipakai) == (0, 5, 0)
    assert set((await _pemakaian(fabrik)).values()) == {None}


async def test_tandai_ke_versi_baru_menandai_tepat_baris_yang_dipakai(fabrik, tmp_path):
    tulis_versi(tmp_path, "baru")
    await _daftar(fabrik, tmp_path)
    laporan = await _tambah_data(fabrik, 6)
    dipakai, dibuang = laporan[:4], laporan[4:]  # dibuang: konflik label atau ke test set
    tulis_bundle(tmp_path, "baru", [*(b.teks for b in dipakai), "pesan lain di data utama"])
    hasil = await _tandai(fabrik, laporan, "baru", tmp_path)
    assert (hasil.unik, hasil.dipakai, hasil.tidak_dipakai, hasil.ditandai) == (6, 4, 2, 4)
    pemakaian = await _pemakaian(fabrik)
    id_baru = await _id_versi(fabrik, "baru")
    assert {i for i, v in pemakaian.items() if v == id_baru} == {b.id for b in dipakai}
    assert all(pemakaian[b.id] is None for b in dibuang)


async def test_tandai_laporan_memakai_teks_csv_bukan_kolom_hash_atau_isi_db(fabrik, tmp_path):
    """Yang dicocokkan adalah teks yang dibaca dari CSV; teks yang diubah sejak pelatihan tidak."""
    tulis_versi(tmp_path, "baru")
    await _daftar(fabrik, tmp_path)
    (satu,) = await _tambah_data(fabrik, 1)
    tulis_bundle(tmp_path, "baru", [satu.teks])
    diubah = BarisLaporan(satu.id, satu.teks + " tambahan baru")
    hasil = await _tandai(fabrik, [diubah], "baru", tmp_path)
    assert (hasil.ditandai, hasil.tidak_dipakai) == (0, 1)
    # Sedikit beda huruf besar/spasi tetap dianggap teks yang sama (praproses yang sama).
    mirip = BarisLaporan(satu.id, "  " + satu.teks.upper() + "  ")
    assert (await _tandai(fabrik, [mirip], "baru", tmp_path)).ditandai == 1


async def test_tandai_laporan_bundle_tanpa_hash_latih_atau_versi_tidak_cocok_ditolak(
    fabrik, tmp_path
):
    tulis_versi(tmp_path, "baru")
    await _daftar(fabrik, tmp_path)
    laporan = await _tambah_data(fabrik, 2)
    path = tmp_path / "baru" / "model.joblib"
    for isi in (
        {"versi": "baru"},  # tanpa hash_latih
        {"versi": "baru", "hash_latih": "bukan-daftar"},
        {"versi": "baru", "hash_latih": [1, 2]},
        {"versi": "nama-lain", "hash_latih": [hash_teks_model(laporan[0].teks)]},
        [1, 2, 3],  # bukan dict
    ):
        joblib.dump(isi, path)
        with pytest.raises(ModelTidakValid):
            await _tandai(fabrik, laporan, "baru", tmp_path)
    path.write_bytes(b"bukan pickle")
    with pytest.raises(ModelTidakValid):
        await _tandai(fabrik, laporan, "baru", tmp_path)
    path.unlink()
    with pytest.raises(ModelTidakDitemukan):
        await _tandai(fabrik, laporan, "baru", tmp_path)
    assert set((await _pemakaian(fabrik)).values()) == {None}


async def test_tandai_laporan_versi_tidak_valid_atau_belum_terdaftar(fabrik, tmp_path):
    laporan = await _tambah_data(fabrik, 1)
    tulis_versi(tmp_path, "ada-di-disk")
    tulis_bundle(tmp_path, "ada-di-disk", [laporan[0].teks])
    # Nama tak valid, dan versi yang ada di disk tetapi belum didaftarkan: ditolak.
    for nama in ("../x", "", "ada-di-disk"):
        with pytest.raises(VersiTidakDitemukan):
            await _tandai(fabrik, laporan, nama, tmp_path)
    # Tidak ada di disk sama sekali: bundle-nya tidak ada, jadi pemakaian tidak bisa dibuktikan.
    with pytest.raises(ModelTidakDitemukan):
        await _tandai(fabrik, laporan, "belum-ada", tmp_path)
    assert set((await _pemakaian(fabrik)).values()) == {None}


async def test_tandai_laporan_menolak_model_joblib_symlink_ke_luar_folder(fabrik, tmp_path):
    tulis_versi(tmp_path / "versi", "baru", model=False)
    await _daftar(fabrik, tmp_path / "versi")
    laporan = await _tambah_data(fabrik, 1)
    luar = tulis_bundle_luar(tmp_path / "luar.joblib", "baru", [laporan[0].teks])
    (tmp_path / "versi" / "baru" / "model.joblib").symlink_to(luar)
    with pytest.raises(VersiTidakDitemukan):
        await _tandai(fabrik, laporan, "baru", tmp_path / "versi")
    assert set((await _pemakaian(fabrik)).values()) == {None}


async def test_tandai_laporan_dalam_jumlah_besar_dipecah_per_batch(fabrik, tmp_path, monkeypatch):
    tulis_versi(tmp_path, "v1")
    await _daftar(fabrik, tmp_path)
    laporan = await _tambah_data(fabrik, 7)
    tulis_bundle(tmp_path, "v1", [b.teks for b in laporan])
    monkeypatch.setattr("app.services.versi_model.UKURAN_BATCH_ID", 3)
    hasil = await _tandai(fabrik, laporan, "v1", tmp_path)
    assert (hasil.ditandai, hasil.dipakai) == (7, 7)


# ------------------------------------------------------------------ model aktif (PenyediaModel)


class Jam:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


class PabrikHitung:
    """Pembungkus `fabrik` yang menghitung pembukaan sesi dan bisa dimatikan."""

    def __init__(self, fabrik) -> None:
        self.fabrik, self.n, self.mati = fabrik, 0, False

    def __call__(self):
        self.n += 1
        if self.mati:
            raise OperationalError("SELECT 1", {}, ConnectionError("db mati"))
        return self.fabrik()


async def _daftar_bawaan(fabrik) -> dict[str, int]:
    await _daftar(fabrik, DIR_VERSI_MODEL)
    return {n: b.id for n, b in (await _baris(fabrik)).items()}


async def test_dua_versi_bawaan_terdaftar_dan_yang_terbaru_aktif(fabrik):
    id_ = await _daftar_bawaan(fabrik)
    assert {PERTAMA, KEDUA} <= set(id_)
    assert await _aktif(fabrik) == [KEDUA]  # keputusan pemilik: model kedua yang dipakai


async def test_aplikasi_mengikuti_versi_aktif_setelah_ttl(fabrik):
    id_ = await _daftar_bawaan(fabrik)
    jam, pabrik, berganti = Jam(), PabrikHitung(fabrik), []
    penyedia = PenyediaModel(
        pabrik, DIR_VERSI_MODEL, ttl=15, jam=jam, setelah_ganti=berganti.append
    )
    m1 = await penyedia.ambil()
    assert m1.versi == KEDUA and m1.versi_model_id == id_[KEDUA]
    assert penyedia.nama_aktif == KEDUA and berganti == [m1]
    n = pabrik.n

    await _aktifkan(fabrik, PERTAMA, DIR_VERSI_MODEL, konfirmasi=True)
    jam.t += 14.9
    assert await penyedia.ambil() is m1  # masih dalam TTL: tidak ada query, belum berganti
    assert pabrik.n == n

    jam.t += 0.2
    m2 = await penyedia.ambil()
    assert m2.versi == PERTAMA and m2.versi_model_id == id_[PERTAMA] and m2 is not m1
    assert pabrik.n == n + 1 and berganti == [m1, m2]
    assert penyedia.path_metrics == dir_versi(DIR_VERSI_MODEL, PERTAMA) / "metrics.json"

    # Kembali ke versi kedua memakai cache per proses (objek yang sama, tidak dimuat ulang).
    await _aktifkan(fabrik, KEDUA, DIR_VERSI_MODEL, konfirmasi=True)
    jam.t += 15.1
    assert await penyedia.ambil() is m1


async def test_tidak_ada_query_db_dalam_ttl_walau_banyak_request(fabrik):
    await _daftar_bawaan(fabrik)
    jam, pabrik = Jam(), PabrikHitung(fabrik)
    penyedia = PenyediaModel(pabrik, DIR_VERSI_MODEL, ttl=15, jam=jam)
    await asyncio.gather(*[penyedia.ambil() for _ in range(20)])
    for _ in range(50):
        await penyedia.ambil()
    assert pabrik.n == 1


async def test_db_mati_aplikasi_fallback_tanpa_crash_dan_log_tidak_berulang(fabrik, caplog):
    await _daftar_bawaan(fabrik)
    jam, pabrik = Jam(), PabrikHitung(fabrik)
    pabrik.mati = True
    penyedia = PenyediaModel(pabrik, DIR_VERSI_MODEL, ttl=15, jam=jam)
    caplog.set_level(logging.WARNING)
    model = await penyedia.ambil()
    assert model is not None and model.versi == KEDUA  # versi terbaru di folder
    assert model.versi_model_id is None and penyedia.nama_aktif is None
    peringatan = [r for r in caplog.records if "cadangan" in r.getMessage()]
    assert len(peringatan) == 1
    assert "OperationalError" in peringatan[0].getMessage()
    assert "db mati" not in " ".join(r.getMessage() for r in caplog.records)

    for _ in range(3):  # gagal terus: tidak menumpuk log, tetap melayani
        jam.t += 16
        assert (await penyedia.ambil()) is model
    assert len([r for r in caplog.records if "cadangan" in r.getMessage()]) == 1

    pabrik.mati = False  # DB pulih: kembali mengikuti baris aktif
    jam.t += 16
    pulih = await penyedia.ambil()
    assert pulih.versi == KEDUA and pulih.versi_model_id is not None
    assert penyedia.nama_aktif == KEDUA


async def test_db_mati_setelah_model_baik_tetap_memakai_model_terakhir(fabrik):
    await _daftar_bawaan(fabrik)
    jam, pabrik = Jam(), PabrikHitung(fabrik)
    penyedia = PenyediaModel(pabrik, DIR_VERSI_MODEL, ttl=15, jam=jam)
    baik = await penyedia.ambil()
    pabrik.mati = True
    jam.t += 16
    assert await penyedia.ambil() is baik
    assert baik.versi_model_id is not None  # tetap terhubung ke baris versi


async def test_belum_ada_versi_aktif_memakai_cadangan_model_path(fabrik):
    jam = Jam()
    cadangan = dir_versi(DIR_VERSI_MODEL, PERTAMA) / "model.joblib"
    penyedia = PenyediaModel(fabrik, DIR_VERSI_MODEL, path_cadangan=cadangan, ttl=15, jam=jam)
    model = await penyedia.ambil()
    assert model.versi == PERTAMA and model.versi_model_id is None
    assert penyedia.path_metrics == cadangan.parent / "metrics.json"


async def test_belum_ada_aktif_dan_tanpa_model_path_memakai_versi_terbaru_di_folder(fabrik):
    penyedia = PenyediaModel(fabrik, DIR_VERSI_MODEL, ttl=15, jam=Jam())
    assert (await penyedia.ambil()).versi == KEDUA


async def test_tanpa_model_sama_sekali_hasilnya_none_bukan_error(fabrik, tmp_path):
    penyedia = PenyediaModel(fabrik, tmp_path / "kosong", ttl=15, jam=Jam())
    assert await penyedia.ambil() is None
    assert penyedia.path_metrics is None


async def test_model_aktif_rusak_tidak_menjatuhkan_aplikasi(fabrik, tmp_path):
    tulis_versi(tmp_path, "rusak")  # model.joblib berisi byte sembarang
    await _daftar(fabrik, tmp_path)
    assert await _aktif(fabrik) == ["rusak"]
    cadangan = dir_versi(DIR_VERSI_MODEL, PERTAMA) / "model.joblib"
    penyedia = PenyediaModel(fabrik, tmp_path, path_cadangan=cadangan, ttl=15, jam=Jam())
    assert (await penyedia.ambil()).versi == PERTAMA
    tanpa_cadangan = PenyediaModel(fabrik, tmp_path, ttl=15, jam=Jam())
    assert await tanpa_cadangan.ambil() is None


# ------------------------------------------------------------------ pemuatan pickle yang aman


class PickleJahat:
    """Pickle yang menulis berkas penanda saat dimuat (`__reduce__`), seperti serangan nyata."""

    def __init__(self, penanda: Path) -> None:
        self.penanda = penanda

    def __reduce__(self):
        return (Path.write_text, (Path(self.penanda), "terpicu"))


def _pickle_jahat(path: Path, penanda: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(PickleJahat(penanda), path)
    return path


async def _aktifkan_baris(fabrik, nama: str) -> None:
    async with fabrik() as s:
        s.add(VersiModel(nama=nama, algoritma="linear_svc", aktif=True))
        await s.commit()


def test_kontrol_pickle_jahat_memang_menulis_penanda_jika_dimuat(tmp_path):
    """Tanpa kontrol ini, test di bawah bisa lulus karena pickle-nya tidak pernah berbahaya."""
    penanda = tmp_path / "penanda"
    path = _pickle_jahat(tmp_path / "luar" / "model.joblib", penanda)
    with pytest.raises(Exception):  # noqa: B017, PT011  (hasilnya bukan dict; yang dicek efek samping)
        muat_model(path)
    assert penanda.read_text() == "terpicu"


async def _ambil_tanpa_efek(fabrik, dasar: Path, penanda: Path, **kw) -> PenyediaModel:
    penyedia = PenyediaModel(fabrik, dasar, ttl=15, jam=Jam(), **kw)
    assert await penyedia.ambil() is None
    assert penyedia.nama_aktif is None
    assert not penanda.exists(), "pickle di luar folder versi dimuat"
    return penyedia


async def test_baris_db_nama_traversal_tidak_memuat_pickle_di_luar_folder(fabrik, tmp_path):
    penanda = tmp_path / "penanda"
    (tmp_path / "versi").mkdir()
    _pickle_jahat(tmp_path / "luar" / "model.joblib", penanda)
    await _aktifkan_baris(fabrik, "../luar")
    await _ambil_tanpa_efek(fabrik, tmp_path / "versi", penanda)


async def test_symlink_folder_versi_ke_luar_tidak_memuat_pickle(fabrik, tmp_path):
    penanda = tmp_path / "penanda"
    dasar = tmp_path / "versi"
    dasar.mkdir()
    luar = tmp_path / "luar"
    _pickle_jahat(luar / "model.joblib", penanda)
    (luar / "metrics.json").write_text(json.dumps(metrics("x")), encoding="utf-8")
    (dasar / "x").symlink_to(luar, target_is_directory=True)
    await _aktifkan_baris(fabrik, "x")
    await _ambil_tanpa_efek(fabrik, dasar, penanda)  # juga tidak lewat cadangan terbaru-di-folder


async def test_model_joblib_symlink_ke_luar_di_folder_versi_sah_tidak_dimuat(fabrik, tmp_path):
    penanda = tmp_path / "penanda"
    dasar = tmp_path / "versi"
    tulis_versi(dasar, "y", model=False)  # folder sah dengan metrics.json yang valid
    luar = _pickle_jahat(tmp_path / "luar" / "model.joblib", penanda)
    (dasar / "y" / "model.joblib").symlink_to(luar)
    await _aktifkan_baris(fabrik, "y")
    await _ambil_tanpa_efek(fabrik, dasar, penanda)


async def test_model_joblib_symlink_ke_luar_tidak_dimuat_lewat_cadangan_terbaru(fabrik, tmp_path):
    """Tanpa baris aktif di DB, cadangan (versi terbaru di folder) juga tidak lewat symlink."""
    penanda = tmp_path / "penanda"
    dasar = tmp_path / "versi"
    tulis_versi(dasar, "y", model=False)
    luar = _pickle_jahat(tmp_path / "luar" / "model.joblib", penanda)
    (dasar / "y" / "model.joblib").symlink_to(luar)
    assert daftar_versi_disk(dasar) == []
    await _ambil_tanpa_efek(fabrik, dasar, penanda)


async def test_aktivasi_model_joblib_symlink_ditolak_sebagai_berkas_hilang(fabrik, tmp_path):
    penanda = tmp_path / "penanda"
    dasar = tmp_path / "versi"
    tulis_versi(dasar, "y", metrics("y"), model=False)
    tulis_versi(dasar, "z", metrics("z", tanggal="2026-12-01T00:00:00+00:00"))
    await _daftar(fabrik, dasar)
    luar = _pickle_jahat(tmp_path / "luar" / "model.joblib", penanda)
    (dasar / "y" / "model.joblib").symlink_to(luar)
    # `y` tidak terpindai sebagai versi sah; baris DB-nya ditambahkan manual.
    async with fabrik() as s:
        s.add(VersiModel(nama="y", algoritma="linear_svc"))
        await s.commit()
    with pytest.raises(BerkasModelHilang):
        await _aktifkan(fabrik, "y", dasar, konfirmasi=True)
    assert not penanda.exists()


async def test_db_lambat_dibatasi_waktu_lalu_fallback(fabrik):
    class PabrikLambat:
        def __call__(self):
            return self

        async def __aenter__(self):
            await asyncio.sleep(5)

        async def __aexit__(self, *a):
            return False

    penyedia = PenyediaModel(PabrikLambat(), DIR_VERSI_MODEL, ttl=15, batas_waktu_db=0.05)
    model = await asyncio.wait_for(penyedia.ambil(), timeout=3)
    assert model is not None and model.versi_model_id is None


async def test_request_lain_tidak_menunggu_saat_penyegaran_berjalan(fabrik):
    await _daftar_bawaan(fabrik)
    jam = Jam()
    penyedia = PenyediaModel(fabrik, DIR_VERSI_MODEL, ttl=15, jam=jam)
    baik = await penyedia.ambil()
    jam.t += 16
    async with penyedia._kunci:  # seolah ada yang sedang menyegarkan
        assert await asyncio.wait_for(penyedia.ambil(), timeout=1) is baik


# ------------------------------------------------------------------ pemakaian di route


@pytest.fixture
async def dengan_penyedia(fabrik, aplikasi, monkeypatch) -> AsyncIterator[dict]:
    monkeypatch.delenv("METRICS_PATH", raising=False)
    monkeypatch.setenv("DIR_VERSI_MODEL", str(DIR_VERSI_MODEL))
    id_ = await _daftar_bawaan(fabrik)
    jam = Jam()
    penyedia = PenyediaModel(
        fabrik,
        DIR_VERSI_MODEL,
        ttl=15,
        jam=jam,
        setelah_ganti=lambda m: setattr(app.state, "model", m),
    )
    aplikasi.state.penyedia_model = penyedia
    try:
        yield {"id": id_, "jam": jam, "penyedia": penyedia}
    finally:
        aplikasi.state.penyedia_model = None


async def test_cek_mengisi_versi_model_id_dan_mengikuti_pergantian_versi(
    klien, fabrik, dengan_penyedia
):
    teks = "Selamat Anda menang hadiah undian, transfer biaya admin untuk klaim sekarang"
    assert (await klien.post("/cek", data={"teks": teks})).status_code == 200
    (baris,) = await _semua_pemeriksaan(fabrik)
    assert baris.label is not None
    assert baris.versi_model_id == dengan_penyedia["id"][KEDUA]
    assert app.state.model.versi == KEDUA  # kompatibilitas: app.state.model ikut terisi

    await _aktifkan(fabrik, PERTAMA, DIR_VERSI_MODEL, konfirmasi=True)
    dengan_penyedia["jam"].t += 16
    assert (await klien.post("/cek", data={"teks": teks})).status_code == 200
    ids = sorted(b.versi_model_id for b in await _semua_pemeriksaan(fabrik))
    assert ids == sorted([dengan_penyedia["id"][KEDUA], dengan_penyedia["id"][PERTAMA]])
    assert app.state.model.versi == PERTAMA


async def test_cek_qr_berisi_teks_mengisi_versi_model_id(klien, fabrik, dengan_penyedia):
    from tests.integrasi.test_cek_qr import png_qr, unggah

    isi = "Selamat Anda menang hadiah undian, transfer biaya admin untuk klaim sekarang"
    r = await klien.post("/cek-qr", **unggah(png_qr(isi)))
    assert r.status_code == 200
    (baris,) = await _semua_pemeriksaan(fabrik)
    assert baris.jenis == "gambar_qr"
    assert baris.versi_model_id == dengan_penyedia["id"][KEDUA]


async def test_pemeriksaan_tanpa_label_tidak_mencatat_versi_model(klien, fabrik):
    """Model yang gagal dijalankan tidak menghasilkan label, jadi versinya tidak dicatat."""

    class ModelGagal:
        versi_model_id = None

        def prediksi(self, teks):
            raise RuntimeError("model rusak")

    async with fabrik() as s:
        s.add(VersiModel(nama="x", algoritma="x"))
        await s.commit()
        ModelGagal.versi_model_id = await s.scalar(select(VersiModel.id))
    app.state.model = ModelGagal()
    assert (await klien.post("/cek", data={"teks": "halo apa kabar"})).status_code == 200
    (baris,) = await _semua_pemeriksaan(fabrik)
    assert baris.label is None and baris.versi_model_id is None


async def test_cek_tanpa_penyedia_memakai_app_state_model_dan_versi_kosong(klien, fabrik):
    assert app.state.penyedia_model is None
    assert (await klien.post("/cek", data={"teks": "halo apa kabar"})).status_code == 200
    (baris,) = await _semua_pemeriksaan(fabrik)
    assert baris.versi_model_id is None


async def test_tentang_model_menampilkan_metrics_versi_aktif(klien, fabrik, dengan_penyedia):
    r = await klien.get("/tentang-model")
    assert r.status_code == 200 and KEDUA in r.text and PERTAMA not in r.text
    await _aktifkan(fabrik, PERTAMA, DIR_VERSI_MODEL, konfirmasi=True)
    dengan_penyedia["jam"].t += 16
    r = await klien.get("/tentang-model")
    assert PERTAMA in r.text and KEDUA not in r.text


async def test_versi_model_dihapus_dari_db_tidak_menggagalkan_jawaban(
    klien, fabrik, dengan_penyedia, caplog
):
    """FK `versi_model_id`: baris yang hilang di antara cek aktif dan pencatatan tidak boleh 500."""
    penyedia = dengan_penyedia["penyedia"]
    model = await penyedia.ambil()
    model.versi_model_id = 987_654  # id yang tidak ada di tabel
    caplog.set_level(logging.WARNING)
    r = await klien.post("/cek", data={"teks": "Menang hadiah undian, transfer biaya admin"})
    assert r.status_code == 200
    assert "tidak tercatat" in caplog.text
    (baris,) = await _semua_pemeriksaan(fabrik)
    assert baris.versi_model_id is None


async def test_jumlah_versi_aktif_tetap_satu_setelah_semua_operasi(fabrik):
    await _daftar_bawaan(fabrik)
    async with fabrik() as s:
        jumlah = select(func.count()).select_from(VersiModel).where(VersiModel.aktif)
        assert await s.scalar(jumlah) == 1
