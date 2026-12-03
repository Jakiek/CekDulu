"""Halaman Admin Model (`/admin/model`) dengan DB sungguhan: login, CSRF, dan aturan aktivasi.

Versi buatan di `tmp_path` (`DIR_VERSI_MODEL` diarahkan ke sana); berkas model palsu karena
halaman tidak memuat model.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from sqlalchemy import delete, inspect, select

from app.models import Admin, DataLatihTambahan, Pemeriksaan, VersiModel
from app.routes import admin_model
from app.routes.admin import NAMA_COOKIE_SESI
from app.services import admin as layanan
from app.services.versi_model import daftarkan_dari_disk
from tests.integrasi.conftest import klien_baru
from tests.unit.test_versi_model import HASH_B, metrics, tulis_versi

KUNCI = "k" * 40
PASSWORD = "kata-sandi-uji-123"  # noqa: S105 (nilai uji)
HALAMAN = "/admin/model"
AKTIFKAN = "/admin/model/aktifkan"


@pytest.fixture(autouse=True)
async def _lingkungan(fabrik, tmp_path, monkeypatch) -> AsyncIterator[None]:
    monkeypatch.setenv(layanan.NAMA_ENV_KUNCI, KUNCI)
    monkeypatch.setenv("DIR_VERSI_MODEL", str(tmp_path))
    monkeypatch.delenv("COOKIE_SECURE", raising=False)
    await _bersihkan(fabrik)
    yield
    await _bersihkan(fabrik)


async def _bersihkan(fabrik) -> None:
    async with fabrik() as s:
        await s.execute(delete(DataLatihTambahan))
        await s.execute(delete(Pemeriksaan))
        await s.execute(delete(VersiModel))
        await s.execute(delete(Admin))
        await s.commit()


async def _siapkan(fabrik, dasar: Path, **lama) -> None:
    """`baru` (aktif) dan `lama`; metrik `lama` bisa diatur lewat `lama`."""
    tulis_versi(dasar, "baru", metrics("baru", tanggal="2026-12-03T00:00:00+00:00"))
    tulis_versi(dasar, "lama", metrics("lama", tanggal="2026-12-01T00:00:00+00:00", **lama))
    async with fabrik() as s:
        await daftarkan_dari_disk(s, dasar)


async def _aktif(fabrik) -> list[str]:
    async with fabrik() as s:
        return sorted((await s.scalars(select(VersiModel.nama).where(VersiModel.aktif))).all())


async def _masuk(klien: httpx.AsyncClient, fabrik, *, buat: bool = True) -> str:
    """Buat admin (jika `buat`), masuk, dan kembalikan token CSRF sesi."""
    if buat:
        async with fabrik() as s:
            await layanan.simpan_admin(s, "budi", PASSWORD)
    html = (await klien.get("/admin/masuk")).text
    token = re.search(r'name="csrf" value="([^"]+)"', html).group(1)
    r = await klien.post(
        "/admin/masuk", data={"csrf": token, "username": "budi", "password": PASSWORD}
    )
    assert r.status_code == 303
    halaman = (await klien.get("/admin")).text
    return re.search(r'name="csrf" value="([^"]+)"', halaman).group(1)


async def _aktifkan(klien, csrf: str, versi: str, konfirmasi: bool = False, **tambahan):
    data = {"csrf": csrf, "versi": versi, **tambahan}
    if konfirmasi:
        data["konfirmasi"] = "1"
    return await klien.post(AKTIFKAN, data=data)


# ------------------------------------------------------------------ akses


async def test_tanpa_login_halaman_dan_aktivasi_ditolak(klien, fabrik, tmp_path):
    await _siapkan(fabrik, tmp_path, f1=0.99, recall=0.99)
    for r in (
        await klien.get(HALAMAN),
        await klien.post(AKTIFKAN, data={"versi": "lama", "konfirmasi": "1"}),
    ):
        assert r.status_code == 303 and r.headers["location"] == "/admin/masuk"
    assert await _aktif(fabrik) == ["baru"]


async def test_tanpa_atau_dengan_csrf_salah_aktivasi_ditolak(klien, fabrik, tmp_path):
    await _siapkan(fabrik, tmp_path, f1=0.99, recall=0.99)
    csrf = await _masuk(klien, fabrik)
    tanpa = await klien.post(AKTIFKAN, data={"versi": "lama"})
    salah = await klien.post(AKTIFKAN, data={"versi": "lama", "csrf": csrf[:-2] + "xx"})
    asing = await klien.post(
        AKTIFKAN,
        data={"versi": "lama", "csrf": csrf},
        headers={"Origin": "https://jahat.example"},
    )
    assert (tanpa.status_code, salah.status_code, asing.status_code) == (403, 403, 403)
    assert await _aktif(fabrik) == ["baru"]


async def test_cookie_sesi_palsu_ditolak(klien, fabrik, tmp_path):
    await _siapkan(fabrik, tmp_path)
    klien.cookies.set(NAMA_COOKIE_SESI, "palsu", domain="uji", path="/admin")
    r = await klien.get(HALAMAN)
    assert r.status_code == 303 and r.headers["location"] == "/admin/masuk"


# ------------------------------------------------------------------ tampilan


async def test_halaman_menampilkan_tabel_versi_dan_perbandingan(klien, fabrik, tmp_path):
    tulis_versi(tmp_path, "baru", metrics("baru", f1=0.9, recall=0.9, modus_baru=(0.95, "s")))
    tulis_versi(
        tmp_path,
        "lama",
        metrics(
            "lama",
            f1=0.95,
            recall=0.85,
            tanggal="2026-12-01T00:00:00+00:00",
            modus_baru=(0.35, "s"),
            latih=911,
        ),
    )
    async with fabrik() as s:
        await daftarkan_dari_disk(s, tmp_path)
    await _masuk(klien, fabrik)
    r = await klien.get(HALAMAN)
    assert r.status_code == 200
    teks = r.text
    for harus in ("baru", "lama", "0,900", "0,950", "0,850", "0,950", "0,350", "911"):
        assert harus in teks, harus
    assert "LinearSVC" in teks
    assert "<strong>Aktif</strong>" in teks
    # `lama` dibandingkan dengan `baru` (aktif): F1 lebih baik, recall lebih buruk.
    assert "+0,050, lebih baik" in teks and "-0,050, lebih buruk" in teks
    assert "-0,600, lebih buruk" in teks  # recall modus baru: set uji sama (sha sama)
    assert "Lebih buruk</strong> dari versi aktif" in teks
    assert "Saya mengerti versi ini lebih buruk di test set" in teks


async def test_versi_lebih_baik_tidak_menampilkan_kotak_konfirmasi(klien, fabrik, tmp_path):
    await _siapkan(fabrik, tmp_path, f1=0.99, recall=0.99)
    await _masuk(klien, fabrik)
    teks = (await klien.get(HALAMAN)).text
    assert "Tidak lebih buruk dari versi aktif" in teks
    assert 'name="konfirmasi"' not in teks


async def test_test_set_berbeda_ditulis_tidak_sebanding(klien, fabrik, tmp_path):
    await _siapkan(fabrik, tmp_path, hash_uji=HASH_B, f1=0.99, recall=0.99)
    await _masuk(klien, fabrik)
    teks = (await klien.get(HALAMAN)).text
    assert "Tidak sebanding dengan versi aktif" in teks
    assert "test set kedua versi berbeda" in teks
    assert "Saya mengerti versi ini tidak bisa dibandingkan dengan versi aktif" in teks
    assert "<small>" not in teks and "Lebih buruk</strong>" not in teks


async def test_halaman_menampilkan_jumlah_evaluasi_test_per_versi_dan_syarat_konfirmasi(
    klien, fabrik, tmp_path
):
    tulis_versi(tmp_path, "baru", metrics("baru", evaluasi=7))
    tulis_versi(tmp_path, "lama", metrics("lama", tanggal="2026-12-01T00:00:00+00:00", evaluasi=3))
    tulis_versi(tmp_path, "tanpa", metrics("tanpa", tanggal="2026-11-01T00:00:00+00:00"))
    async with fabrik() as s:
        await daftarkan_dari_disk(s, tmp_path)
    await _masuk(klien, fabrik)
    teks = (await klien.get(HALAMAN)).text
    assert "Evaluasi test set" in teks
    assert "<td>7</td>" in teks and "<td>3</td>" in teks  # per versi
    assert "<td>-</td>" in teks  # versi yang metrics.json-nya tidak mencatat
    assert "hanya menimbang F1 macro dan recall penipuan" in teks
    assert "modus baru hanya informasi" in teks


@pytest.mark.parametrize(
    ("data", "status"),
    [
        ({"versi": "lama"}, 400),  # lebih buruk, tanpa centang: rollback di layanan
        ({"versi": "tidak-ada", "konfirmasi": "1"}, 404),
        ({"versi": "hilang", "konfirmasi": "1"}, 409),
    ],
)
async def test_halaman_setelah_aktivasi_gagal_memuat_ulang_objek_admin(
    klien, fabrik, tmp_path, monkeypatch, data, status
):
    """Rollback di layanan mengedaluwarsakan `admin`; yang dioper ke templat harus sudah dimuat."""
    await _siapkan(fabrik, tmp_path, f1=0.5)
    tulis_versi(tmp_path, "hilang", metrics("hilang", tanggal="2026-11-01T00:00:00+00:00"))
    async with fabrik() as s:
        await daftarkan_dari_disk(s, tmp_path)
    (tmp_path / "hilang" / "model.joblib").unlink()
    csrf = await _masuk(klien, fabrik)
    belum_dimuat: list[set[str]] = []
    asli = admin_model.konteks_admin

    def pembungkus(request, admin, **tambahan):
        belum_dimuat.append(set(inspect(admin).unloaded))
        return asli(request, admin, **tambahan)

    monkeypatch.setattr(admin_model, "konteks_admin", pembungkus)
    r = await klien.post(AKTIFKAN, data={"csrf": csrf, **data})
    assert r.status_code == status and 'class="kotak galat"' in r.text
    assert belum_dimuat == [set()]  # tidak ada atribut kedaluwarsa
    assert await _aktif(fabrik) == ["baru"]
    # Halaman biasa sesudahnya tetap normal.
    assert (await klien.get(HALAMAN)).status_code == 200


async def test_halaman_menampilkan_data_tambahan_belum_dipakai_dan_langkah_latih_ulang(
    klien, fabrik, tmp_path
):
    await _siapkan(fabrik, tmp_path)
    async with fabrik() as s:
        id_baru = await s.scalar(select(VersiModel.id).where(VersiModel.nama == "baru"))
        s.add_all(
            [
                DataLatihTambahan(teks="a", label="penipuan"),
                DataLatihTambahan(teks="b", label="promo"),
                DataLatihTambahan(teks="c", label="normal", dipakai_di_versi=id_baru),
            ]
        )
        await s.commit()
    await _masuk(klien, fabrik)
    teks = (await klien.get(HALAMAN)).text
    assert "belum dipakai melatih: <strong>2</strong>" in teks
    for perintah in ("python -m ml.ekspor_laporan", "python -m ml.train", "--tandai-laporan"):
        assert perintah in teks


async def test_versi_di_disk_yang_belum_terdaftar_diberitahukan(klien, fabrik, tmp_path):
    await _siapkan(fabrik, tmp_path)
    tulis_versi(tmp_path, "belum-daftar", metrics("belum-daftar"))
    await _masuk(klien, fabrik)
    assert "belum terdaftar: belum-daftar" in (await klien.get(HALAMAN)).text


async def test_berkas_model_hilang_tanpa_tombol_dan_aktivasi_ditolak(klien, fabrik, tmp_path):
    await _siapkan(fabrik, tmp_path, f1=0.99, recall=0.99)
    (tmp_path / "lama" / "model.joblib").unlink()
    csrf = await _masuk(klien, fabrik)
    teks = (await klien.get(HALAMAN)).text
    assert "Berkas model tidak ada di server ini" in teks
    assert 'value="lama"' not in teks
    r = await _aktifkan(klien, csrf, "lama", konfirmasi=True)
    assert r.status_code == 409 and "tidak ada di server ini" in r.text
    assert await _aktif(fabrik) == ["baru"]


async def test_baris_db_bernama_aneh_tidak_merusak_halaman(klien, fabrik, tmp_path):
    await _siapkan(fabrik, tmp_path)
    async with fabrik() as s:
        s.add(VersiModel(nama="../../etc/passwd", algoritma="x"))
        s.add(VersiModel(nama="<script>alert(1)</script>", algoritma="x"))
        await s.commit()
    await _masuk(klien, fabrik)
    r = await klien.get(HALAMAN)
    assert r.status_code == 200
    assert "<script>alert(1)</script>" not in r.text
    assert "&lt;script&gt;" in r.text


async def test_halaman_tanpa_versi_terdaftar(klien, fabrik):
    await _masuk(klien, fabrik)
    r = await klien.get(HALAMAN)
    assert r.status_code == 200 and "Belum ada versi terdaftar" in r.text


# ------------------------------------------------------------------ aktivasi


async def test_aktivasi_lebih_buruk_tanpa_centang_ditolak_server_walau_csrf_sah(
    klien, fabrik, tmp_path
):
    await _siapkan(fabrik, tmp_path, f1=0.5)
    csrf = await _masuk(klien, fabrik)
    r = await _aktifkan(klien, csrf, "lama")
    assert r.status_code == 400
    assert "lebih buruk di test set" in r.text and 'class="kotak galat"' in r.text
    assert await _aktif(fabrik) == ["baru"]


@pytest.mark.parametrize("nilai", ["", "0", "true", "on", "ya"])
async def test_hanya_nilai_konfirmasi_yang_dikenal_dianggap_centang(klien, fabrik, tmp_path, nilai):
    await _siapkan(fabrik, tmp_path, f1=0.5)
    csrf = await _masuk(klien, fabrik)
    r = await klien.post(AKTIFKAN, data={"csrf": csrf, "versi": "lama", "konfirmasi": nilai})
    assert r.status_code == 400
    assert await _aktif(fabrik) == ["baru"]


async def test_aktivasi_lebih_buruk_dengan_centang_berhasil_dan_hanya_satu_aktif(
    klien, fabrik, tmp_path, caplog
):
    await _siapkan(fabrik, tmp_path, f1=0.5)
    csrf = await _masuk(klien, fabrik)
    caplog.set_level(logging.INFO)
    r = await _aktifkan(klien, csrf, "lama", konfirmasi=True)
    assert r.status_code == 303 and r.headers["location"] == "/admin/model?pesan=ok"
    assert await _aktif(fabrik) == ["lama"]
    async with fabrik() as s:
        admin_id = await s.scalar(select(Admin.id))
    log = " ".join(x.getMessage() for x in caplog.records)
    assert f"admin_id={admin_id}" in log and "baru -> lama" in log
    halaman = await klien.get(r.headers["location"])
    assert "Versi model diaktifkan" in halaman.text


async def test_aktivasi_versi_tidak_lebih_buruk_tanpa_centang(klien, fabrik, tmp_path):
    await _siapkan(fabrik, tmp_path, f1=0.99, recall=0.99)
    csrf = await _masuk(klien, fabrik)
    r = await _aktifkan(klien, csrf, "lama")
    assert r.status_code == 303
    assert await _aktif(fabrik) == ["lama"]


async def test_aktivasi_test_set_berbeda_butuh_centang(klien, fabrik, tmp_path):
    await _siapkan(fabrik, tmp_path, hash_uji=HASH_B, f1=0.99, recall=0.99)
    csrf = await _masuk(klien, fabrik)
    assert (await _aktifkan(klien, csrf, "lama")).status_code == 400
    assert await _aktif(fabrik) == ["baru"]
    assert (await _aktifkan(klien, csrf, "lama", konfirmasi=True)).status_code == 303
    assert await _aktif(fabrik) == ["lama"]


async def test_aktivasi_versi_yang_sudah_aktif(klien, fabrik, tmp_path):
    await _siapkan(fabrik, tmp_path)
    csrf = await _masuk(klien, fabrik)
    r = await _aktifkan(klien, csrf, "baru")
    assert r.status_code == 303 and r.headers["location"].endswith("pesan=sudah")
    assert await _aktif(fabrik) == ["baru"]


@pytest.mark.parametrize(
    "nama", ["", "tidak-ada", "../baru", "../../etc/passwd", "a b", "baru/../lama", "x" * 200]
)
async def test_aktivasi_nama_tidak_valid_atau_tidak_ada_404(klien, fabrik, tmp_path, nama):
    await _siapkan(fabrik, tmp_path)
    csrf = await _masuk(klien, fabrik)
    r = await _aktifkan(klien, csrf, nama, konfirmasi=True)
    assert r.status_code == 404
    assert await _aktif(fabrik) == ["baru"]


async def test_aktivasi_tanpa_field_versi_404(klien, fabrik, tmp_path):
    await _siapkan(fabrik, tmp_path)
    csrf = await _masuk(klien, fabrik)
    r = await klien.post(AKTIFKAN, data={"csrf": csrf})
    assert r.status_code == 404 and await _aktif(fabrik) == ["baru"]


async def test_kode_pesan_asing_di_query_tidak_dipantulkan(klien, fabrik, tmp_path):
    await _siapkan(fabrik, tmp_path)
    await _masuk(klien, fabrik)
    r = await klien.get(HALAMAN, params={"pesan": "<b>halo</b>"})
    assert r.status_code == 200 and "<b>halo</b>" not in r.text and "&lt;b&gt;" not in r.text


async def test_dua_aktivasi_bersamaan_dari_dua_sesi_tetap_satu_aktif(fabrik, tmp_path, aplikasi):
    tulis_versi(tmp_path, "a", metrics("a", tanggal="2026-12-01T00:00:00+00:00"))
    tulis_versi(tmp_path, "b", metrics("b", tanggal="2026-12-02T00:00:00+00:00"))
    tulis_versi(tmp_path, "c", metrics("c", tanggal="2026-12-03T00:00:00+00:00"))
    async with fabrik() as s:
        await daftarkan_dari_disk(s, tmp_path)
    async with klien_baru(aplikasi) as c1, klien_baru(aplikasi) as c2:
        t1 = await _masuk(c1, fabrik)
        t2 = await _masuk(c2, fabrik, buat=False)
        r1, r2 = await asyncio.gather(
            _aktifkan(c1, t1, "a", konfirmasi=True), _aktifkan(c2, t2, "b", konfirmasi=True)
        )
    assert r1.status_code == r2.status_code == 303
    assert len(await _aktif(fabrik)) == 1
