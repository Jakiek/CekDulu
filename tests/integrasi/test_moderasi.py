"""Admin Moderasi (W4) dengan PostgreSQL sungguhan: sesi, CSRF, antrean, setujui, tolak, balapan."""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app import db as modul_db
from app.models import Admin, DataLatihTambahan, Laporan, VersiModel
from app.services import admin as layanan_admin
from app.services import laporan as layanan
from tests.integrasi.conftest import _url_async, klien_baru
from tests.unit.test_pemeriksaan import ModelPalsu, ModelRusak

KUNCI = "k" * 40
PASSWORD = "kata-sandi-uji-123"  # noqa: S105 (nilai uji)
HTMX = {"HX-Request": "true"}
DASAR = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv(layanan_admin.NAMA_ENV_KUNCI, KUNCI)
    monkeypatch.delenv("COOKIE_SECURE", raising=False)
    monkeypatch.delenv("BASE_URL_PUBLIK", raising=False)


@pytest.fixture(autouse=True)
async def _bersihkan(fabrik):
    yield
    async with fabrik() as s:
        await s.execute(delete(DataLatihTambahan))
        await s.execute(delete(Laporan))
        await s.execute(delete(VersiModel))
        await s.execute(delete(Admin))
        await s.commit()


@pytest.fixture
async def admin_id(fabrik) -> int:
    async with fabrik() as s:
        await layanan_admin.simpan_admin(s, "budi", PASSWORD)
        return (await s.scalars(select(Admin.id).where(Admin.username == "budi"))).one()


def csrf_dari(html: str) -> str:
    cocok = re.search(r'name="csrf" value="([^"]+)"', html)
    assert cocok, "token csrf tidak ada"
    return cocok.group(1)


async def masuk(c: httpx.AsyncClient) -> str:
    """Login lalu kembalikan token CSRF sesi."""
    token = csrf_dari((await c.get("/admin/masuk")).text)
    r = await c.post("/admin/masuk", data={"csrf": token, "username": "budi", "password": PASSWORD})
    assert r.status_code == 303
    return csrf_dari((await c.get("/admin/moderasi")).text)


@pytest.fixture
async def admin(klien, admin_id) -> tuple[httpx.AsyncClient, str]:
    return klien, await masuk(klien)


async def tambah(
    fabrik, teks="pesan uji", label="penipuan", status="menunggu", menit=0, **kolom
) -> int:
    async with fabrik() as s:
        lap = Laporan(
            teks_tersamarkan=teks,
            label_usulan=label,
            status=status,
            persetujuan=True,
            waktu=DASAR + timedelta(minutes=menit),
            **kolom,
        )
        s.add(lap)
        await s.commit()
        return lap.id


async def laporan(fabrik, id_: int) -> Laporan:
    async with fabrik() as s:
        return await s.get(Laporan, id_)  # type: ignore[return-value]


async def data_latih(fabrik) -> list[DataLatihTambahan]:
    async with fabrik() as s:
        urut = select(DataLatihTambahan).order_by(DataLatihTambahan.id)
        return list((await s.scalars(urut)).all())


# ------------------------------------------------------------------ sesi dan CSRF


async def test_tanpa_login_semua_aksi_ditolak_dan_data_tidak_berubah(klien, fabrik):
    id_ = await tambah(fabrik)
    assert (await klien.get("/admin/moderasi")).status_code == 303
    for aksi in ("setujui", "tolak"):
        r = await klien.post(f"/admin/moderasi/{id_}/{aksi}", data={"label": "normal", "teks": "x"})
        assert r.status_code == 303
        r = await klien.post(
            f"/admin/moderasi/{id_}/{aksi}", data={"label": "normal", "teks": "x"}, headers=HTMX
        )
        assert r.status_code == 401
    assert (await laporan(fabrik, id_)).status == "menunggu"
    assert await data_latih(fabrik) == []


async def test_tanpa_atau_salah_csrf_ditolak_403(admin, fabrik):
    c, csrf = admin
    id_ = await tambah(fabrik)
    isi = {"label": "normal", "teks": "x"}
    for data in (isi, {**isi, "csrf": "salah"}):
        for aksi in ("setujui", "tolak"):
            r = await c.post(f"/admin/moderasi/{id_}/{aksi}", data=data)
            assert r.status_code == 403
    r = await c.post(
        f"/admin/moderasi/{id_}/setujui",
        data={"label": "normal", "teks": "x"},
        headers={**HTMX, "X-CSRF-Token": "salah"},
    )
    assert r.status_code == 403 and "<html" not in r.text
    assert (await laporan(fabrik, id_)).status == "menunggu"
    assert await data_latih(fabrik) == []


async def test_origin_asing_ditolak_meski_csrf_benar(admin, fabrik):
    c, csrf = admin
    id_ = await tambah(fabrik)
    r = await c.post(
        f"/admin/moderasi/{id_}/tolak",
        data={"csrf": csrf},
        headers={"Origin": "http://jahat.example"},
    )
    assert r.status_code == 403
    assert (await laporan(fabrik, id_)).status == "menunggu"


async def test_token_csrf_lewat_header_htmx_diterima(admin, fabrik):
    c, csrf = admin
    id_ = await tambah(fabrik)
    r = await c.post(
        f"/admin/moderasi/{id_}/tolak", data={}, headers={**HTMX, "X-CSRF-Token": csrf}
    )
    assert r.status_code == 200
    assert (await laporan(fabrik, id_)).status == "ditolak"


# ------------------------------------------------------------------ antrean


async def test_antrean_terlama_di_atas_dan_hanya_yang_menunggu(admin, fabrik):
    c, _ = admin
    await tambah(fabrik, "BARU-sekali", menit=30)
    await tambah(fabrik, "LAMA-sekali", menit=1)
    await tambah(fabrik, "TENGAH-sekali", menit=10)
    await tambah(fabrik, "SUDAH-disetujui", status="disetujui", menit=0)
    await tambah(fabrik, "", status="ditolak", menit=2)
    html = (await c.get("/admin/moderasi")).text
    urutan = [html.index(k) for k in ("LAMA-sekali", "TENGAH-sekali", "BARU-sekali")]
    assert urutan == sorted(urutan)
    assert "SUDAH-disetujui" not in html
    assert html.count('class="baris-moderasi"') == 3


async def test_ringkasan_jumlah_termasuk_data_latih_belum_dipakai(admin, fabrik):
    c, _ = admin
    await tambah(fabrik)
    await tambah(fabrik, status="disetujui")
    await tambah(fabrik, status="disetujui")
    await tambah(fabrik, "", status="ditolak")
    async with fabrik() as s:
        versi = VersiModel(nama="v1", algoritma="lr")
        s.add(versi)
        await s.flush()
        s.add_all(
            [
                DataLatihTambahan(teks="a", label="normal"),
                DataLatihTambahan(teks="b", label="promo"),
                DataLatihTambahan(teks="c", label="penipuan", dipakai_di_versi=versi.id),
            ]
        )
        await s.commit()
    async with fabrik() as s:
        jumlah = await layanan.hitung(s)
    assert (jumlah.menunggu, jumlah.disetujui, jumlah.ditolak) == (1, 2, 1)
    assert jumlah.data_latih_belum_dipakai == 2
    html = (await c.get("/admin/moderasi")).text
    ringkas = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))
    assert "Menunggu 1 Disetujui 2 Ditolak 1 Data latih belum dipakai 2" in ringkas


async def test_paginasi_20_per_halaman(admin, fabrik):
    c, _ = admin
    async with fabrik() as s:
        s.add_all(
            Laporan(
                teks_tersamarkan=f"LAP-{i:03d}-x",
                label_usulan="penipuan",
                persetujuan=True,
                waktu=DASAR + timedelta(minutes=i),
            )
            for i in range(45)
        )
        await s.commit()

    def nomor(html: str) -> list[int]:
        return [int(n) for n in re.findall(r'<p class="teks-laporan">LAP-(\d+)-x</p>', html)]

    h1 = (await c.get("/admin/moderasi")).text
    h2 = (await c.get("/admin/moderasi?hal=2")).text
    h3 = (await c.get("/admin/moderasi?hal=3")).text
    assert nomor(h1) == list(range(0, 20))
    assert nomor(h2) == list(range(20, 40))
    assert nomor(h3) == list(range(40, 45))
    assert "hal=2" in h1 and "Sebelumnya" not in h1
    assert "hal=1" in h2 and "hal=3" in h2
    assert "Berikutnya" not in h3 and "hal=2" in h3


@pytest.mark.parametrize("hal", ["0", "-3", "abc", "", "9" * 30, "99999"])
async def test_halaman_ngawur_tidak_error(admin, fabrik, hal):
    c, _ = admin
    await tambah(fabrik)
    r = await c.get("/admin/moderasi", params={"hal": hal})
    assert r.status_code == 200


async def test_antrean_kosong_ramah(admin):
    c, _ = admin
    r = await c.get("/admin/moderasi")
    assert r.status_code == 200 and "Antrean kosong" in r.text


# ------------------------------------------------------------------ tebakan model


async def test_tebakan_model_tampil_jika_model_ada(admin, fabrik, aplikasi):
    c, _ = admin
    await tambah(fabrik, "hadiah transfer")
    aplikasi.state.model = ModelPalsu("penipuan")
    html = (await c.get("/admin/moderasi")).text
    assert "Tebakan model aktif:" in html and "Penipuan (90%)" in html
    aplikasi.state.model = ModelPalsu("normal")
    assert "Normal (90%)" in (await c.get("/admin/moderasi")).text


async def test_tanpa_model_tidak_error_dan_diberi_tahu(admin, fabrik, aplikasi):
    c, _ = admin
    await tambah(fabrik)
    aplikasi.state.model = None
    r = await c.get("/admin/moderasi")
    assert r.status_code == 200
    assert "tidak tersedia" in r.text and "Model belum dimuat" in r.text


async def test_model_rusak_tidak_menjatuhkan_halaman(admin, fabrik, aplikasi):
    c, _ = admin
    await tambah(fabrik, "RAHASIA-MODEL-RUSAK")
    aplikasi.state.model = ModelRusak()
    r = await c.get("/admin/moderasi")
    assert r.status_code == 200 and "tidak tersedia" in r.text


# ------------------------------------------------------------------ setujui


async def test_setujui_membuat_satu_baris_data_latih_dengan_label_akhir_dan_teks_disaring_ulang(
    admin, fabrik, admin_id
):
    c, csrf = admin
    id_ = await tambah(fabrik, "Pak Budi Santoso minta transfer", label="penipuan")
    r = await c.post(
        f"/admin/moderasi/{id_}/setujui",
        data={
            "csrf": csrf,
            "label": "promo",
            "teks": "minta transfer ke 081234567890 atau budi@contoh.co.id lewat https://x.xyz/a",
        },
    )
    assert r.status_code == 303
    assert r.headers["location"] == "/admin/moderasi?hal=1&hasil=disetujui"
    (baris,) = await data_latih(fabrik)
    assert baris.label == "promo" and baris.laporan_id == id_ and baris.dipakai_di_versi is None
    assert baris.teks == "minta transfer ke [nomor HP] atau [email] lewat [tautan]"
    lap = await laporan(fabrik, id_)
    assert (lap.status, lap.dimoderasi_oleh) == ("disetujui", admin_id)
    # nama yang dibuang admin tidak tertinggal di salinan laporan
    assert lap.teks_tersamarkan == baris.teks and "Budi" not in lap.teks_tersamarkan


async def test_setujui_label_bawaan_dari_usulan_dan_teks_tidak_diubah(admin, fabrik):
    c, csrf = admin
    id_ = await tambah(fabrik, "promo diskon besar", label="promo")
    html = (await c.get("/admin/moderasi")).text
    assert re.search(r'<option value="promo" selected>', html)
    assert ">promo diskon besar</textarea>" in html
    await c.post(
        f"/admin/moderasi/{id_}/setujui",
        data={"csrf": csrf, "label": "promo", "teks": "promo diskon besar"},
    )
    (baris,) = await data_latih(fabrik)
    assert (baris.label, baris.teks) == ("promo", "promo diskon besar")


async def test_setujui_htmx_mengganti_baris_dengan_hasil(admin, fabrik):
    c, csrf = admin
    id_ = await tambah(fabrik)
    r = await c.post(
        f"/admin/moderasi/{id_}/setujui",
        data={"label": "penipuan", "teks": "pesan uji"},
        headers={**HTMX, "X-CSRF-Token": csrf},
    )
    assert r.status_code == 200 and "<html" not in r.text
    assert f'id="laporan-{id_}"' in r.text and "disetujui" in r.text
    assert len(await data_latih(fabrik)) == 1


async def test_setujui_dua_kali_berurutan_tidak_menggandakan(admin, fabrik):
    c, csrf = admin
    id_ = await tambah(fabrik)
    data = {"csrf": csrf, "label": "penipuan", "teks": "pesan uji"}
    a = await c.post(f"/admin/moderasi/{id_}/setujui", data=data)
    b = await c.post(f"/admin/moderasi/{id_}/setujui", data=data)
    assert a.headers["location"].endswith("hasil=disetujui")
    assert b.headers["location"].endswith("hasil=sudah")
    assert len(await data_latih(fabrik)) == 1
    h = await c.post(f"/admin/moderasi/{id_}/setujui", data=data, headers=HTMX)
    assert h.status_code == 409 and "sudah diproses" in h.text
    assert len(await data_latih(fabrik)) == 1


async def test_setujui_bersamaan_dari_banyak_permintaan_hanya_satu_baris(admin, fabrik, aplikasi):
    _, csrf = admin
    id_ = await tambah(fabrik)
    cookie = admin[0].cookies.get("cekdulu_admin", path="/admin")

    async def kirim():
        async with klien_baru(aplikasi) as c:
            c.cookies.set("cekdulu_admin", cookie, path="/admin")
            return await c.post(
                f"/admin/moderasi/{id_}/setujui",
                data={"csrf": csrf, "label": "penipuan", "teks": "pesan uji"},
            )

    hasil = await asyncio.gather(*(kirim() for _ in range(6)))
    lokasi = sorted(r.headers["location"].rsplit("=", 1)[1] for r in hasil)
    assert lokasi == ["disetujui"] + ["sudah"] * 5
    assert len(await data_latih(fabrik)) == 1


async def test_setujui_dan_tolak_bersamaan_hanya_satu_menang(admin, fabrik):
    c, csrf = admin
    for i in range(5):
        teks = f"balapan {i}"  # teks berbeda tiap putaran: teks identik tidak digandakan
        id_ = await tambah(fabrik, teks)
        await asyncio.gather(
            c.post(
                f"/admin/moderasi/{id_}/setujui",
                data={"csrf": csrf, "label": "normal", "teks": teks},
            ),
            c.post(f"/admin/moderasi/{id_}/tolak", data={"csrf": csrf}),
        )
        lap = await laporan(fabrik, id_)
        baris = [b for b in await data_latih(fabrik) if b.laporan_id == id_]
        if lap.status == "disetujui":
            assert len(baris) == 1 and lap.teks_tersamarkan == teks
        else:
            assert lap.status == "ditolak" and baris == [] and lap.teks_tersamarkan == ""


@pytest.mark.parametrize("label", ["", "spam", "Penipuan", "penipuan;--"])
async def test_setujui_label_tidak_sah_ditolak_dan_tidak_mengubah_apa_pun(admin, fabrik, label):
    c, csrf = admin
    id_ = await tambah(fabrik)
    r = await c.post(
        f"/admin/moderasi/{id_}/setujui", data={"csrf": csrf, "label": label, "teks": "pesan uji"}
    )
    assert r.status_code == 422
    assert (await laporan(fabrik, id_)).status == "menunggu"
    assert await data_latih(fabrik) == []


@pytest.mark.parametrize("teks", ["", "   ", "​", "a" * 5001, "ﷺ" * 300])
async def test_setujui_teks_tidak_sah_htmx_menampilkan_galat_di_baris_dan_menjaga_suntingan(
    admin, fabrik, teks
):
    c, csrf = admin
    id_ = await tambah(fabrik, "teks asli")
    r = await c.post(
        f"/admin/moderasi/{id_}/setujui",
        data={"label": "normal", "teks": teks, "hal": "1"},
        headers={**HTMX, "X-CSRF-Token": csrf},
    )
    assert r.status_code == 422 and "<html" not in r.text
    assert 'role="alert"' in r.text and "teks asli" in r.text  # teks tersimpan tetap tampil
    assert '<option value="normal" selected>' in r.text
    assert (await laporan(fabrik, id_)).status == "menunggu"
    assert await data_latih(fabrik) == []
    # tanpa HTMX: halaman galat biasa
    r2 = await c.post(
        f"/admin/moderasi/{id_}/setujui", data={"csrf": csrf, "label": "normal", "teks": teks}
    )
    assert r2.status_code == 422


async def test_setujui_tanpa_field_teks_ditolak_bukan_diam_diam_pakai_teks_lama(admin, fabrik):
    c, csrf = admin
    id_ = await tambah(fabrik)
    r = await c.post(f"/admin/moderasi/{id_}/setujui", data={"csrf": csrf, "label": "normal"})
    assert r.status_code == 422
    assert await data_latih(fabrik) == []


async def test_laporan_tidak_ada_atau_id_di_luar_rentang(admin):
    c, csrf = admin
    for aksi in ("setujui", "tolak"):
        r = await c.post(
            f"/admin/moderasi/987654/{aksi}", data={"csrf": csrf, "label": "normal", "teks": "x"}
        )
        assert r.status_code == 303 and r.headers["location"].endswith("hasil=sudah")
        h = await c.post(
            f"/admin/moderasi/987654/{aksi}",
            data={"label": "normal", "teks": "x"},
            headers={**HTMX, "X-CSRF-Token": csrf},
        )
        assert h.status_code == 409
        for buruk in ("0", "-1", "99999999999", "abc"):
            r = await c.post(f"/admin/moderasi/{buruk}/{aksi}", data={"csrf": csrf})
            assert r.status_code == 422


async def test_halaman_dipertahankan_di_redirect_dan_input_ngawur_jadi_1(admin, fabrik):
    c, csrf = admin
    a = await tambah(fabrik, "a")
    b = await tambah(fabrik, "b")
    r = await c.post(f"/admin/moderasi/{a}/tolak", data={"csrf": csrf, "hal": "3"})
    assert r.headers["location"] == "/admin/moderasi?hal=3&hasil=ditolak"
    r = await c.post(f"/admin/moderasi/{b}/tolak", data={"csrf": csrf, "hal": "<x>"})
    assert r.headers["location"] == "/admin/moderasi?hal=1&hasil=ditolak"


async def test_notifikasi_hanya_dari_kode_dikenal_dan_tidak_memantulkan_query(admin):
    c, _ = admin
    html = (await c.get("/admin/moderasi", params={"hasil": "disetujui"})).text
    assert "Laporan disetujui dan masuk data latih." in html
    html = (await c.get("/admin/moderasi", params={"hasil": "<script>alert(1)</script>"})).text
    assert "alert(1)" not in html and "Laporan disetujui" not in html


# ------------------------------------------------------------------ tolak


async def test_tolak_mengosongkan_teks_dan_tidak_membuat_data_latih(admin, fabrik, admin_id):
    c, csrf = admin
    id_ = await tambah(fabrik, "teks yang akan dibuang")
    r = await c.post(f"/admin/moderasi/{id_}/tolak", data={"csrf": csrf})
    assert r.status_code == 303 and r.headers["location"].endswith("hasil=ditolak")
    lap = await laporan(fabrik, id_)
    assert (lap.status, lap.teks_tersamarkan, lap.dimoderasi_oleh) == ("ditolak", "", admin_id)
    assert await data_latih(fabrik) == []
    html = (await c.get("/admin/moderasi")).text
    assert "teks yang akan dibuang" not in html


async def test_tolak_laporan_yang_sudah_disetujui_tidak_mengubah_apa_pun(admin, fabrik):
    c, csrf = admin
    id_ = await tambah(fabrik, "pesan uji")
    await c.post(
        f"/admin/moderasi/{id_}/setujui",
        data={"csrf": csrf, "label": "penipuan", "teks": "pesan uji"},
    )
    r = await c.post(f"/admin/moderasi/{id_}/tolak", data={"csrf": csrf})
    assert r.headers["location"].endswith("hasil=sudah")
    lap = await laporan(fabrik, id_)
    assert (lap.status, lap.teks_tersamarkan) == ("disetujui", "pesan uji")
    assert len(await data_latih(fabrik)) == 1


async def test_tolak_htmx_mengganti_baris(admin, fabrik):
    c, csrf = admin
    id_ = await tambah(fabrik)
    r = await c.post(
        f"/admin/moderasi/{id_}/tolak", data={}, headers={**HTMX, "X-CSRF-Token": csrf}
    )
    assert r.status_code == 200 and "ditolak dan teksnya dihapus" in r.text


async def test_laporan_disetujui_dan_ditolak_tidak_bisa_dimoderasi_ulang_lewat_get(admin, fabrik):
    c, _ = admin
    await tambah(fabrik, "SUDAH-selesai", status="disetujui")
    assert "SUDAH-selesai" not in (await c.get("/admin/moderasi")).text


# ------------------------------------------------------------------ XSS


async def test_xss_di_teks_laporan_ter_escape_di_tampilan_dan_textarea(admin, fabrik):
    c, _ = admin
    muatan = '</textarea><script>alert("xss")</script><img src=x onerror=alert(1)>'
    await tambah(fabrik, muatan)
    html = (await c.get("/admin/moderasi")).text
    assert '<script>alert("xss")' not in html and "<img src=x" not in html
    assert html.count("&lt;script&gt;alert(&#34;xss&#34;)&lt;/script&gt;") == 2  # tampil + textarea
    assert html.count("</textarea>") == html.count("<textarea")


async def test_xss_hasil_suntingan_admin_ter_escape_saat_galat(admin, fabrik):
    c, csrf = admin
    id_ = await tambah(fabrik, "asli")
    r = await c.post(
        f"/admin/moderasi/{id_}/setujui",
        data={"label": "normal", "teks": "<script>alert(1)</script>" + "a" * 5000},
        headers={**HTMX, "X-CSRF-Token": csrf},
    )
    assert r.status_code == 422
    assert "<script>alert(1)" not in r.text and "&lt;script&gt;alert(1)" in r.text


async def test_log_tidak_memuat_teks_laporan(admin, fabrik, caplog):
    import logging

    caplog.set_level(logging.DEBUG)
    c, csrf = admin
    id_ = await tambah(fabrik, "RAHASIA-LOG-MODERASI")
    await c.post(
        f"/admin/moderasi/{id_}/setujui",
        data={"csrf": csrf, "label": "normal", "teks": "RAHASIA-LOG-MODERASI"},
    )
    id2 = await tambah(fabrik, "RAHASIA-LOG-TOLAK")
    await c.post(f"/admin/moderasi/{id2}/tolak", data={"csrf": csrf})
    assert "RAHASIA-LOG" not in caplog.text
    assert any("disetujui" in r.getMessage() for r in caplog.records)


# ------------------------------------------------------------------ perbaikan temuan tinjauan kode

RAHASIA = "RAHASIA-PARAM-SQL-0812-3456-7890"


def _kirim_setujui(c: httpx.AsyncClient, csrf: str, id_: int, label: str, teks: str, **h):
    return c.post(
        f"/admin/moderasi/{id_}/setujui",
        data={"csrf": csrf, "label": label, "teks": teks},
        headers=h,
    )


# ------------------------------------------------------------------ butir 4: teks identik


async def test_teks_identik_label_sama_ditandai_disetujui_tanpa_baris_baru(admin, fabrik):
    c, csrf = admin
    a = await tambah(fabrik, "pesan penipuan paket", menit=1)
    b = await tambah(fabrik, "pesan penipuan paket", menit=2)  # sebab: disetujui dulu lewat DB
    r1 = await _kirim_setujui(c, csrf, a, "penipuan", "pesan penipuan paket")
    r2 = await _kirim_setujui(c, csrf, b, "penipuan", "pesan penipuan paket")
    assert r1.headers["location"].endswith("hasil=disetujui")
    assert r2.headers["location"].endswith("hasil=sudah_ada")
    assert [x.laporan_id for x in await data_latih(fabrik)] == [a]
    lap_b = await laporan(fabrik, b)
    assert lap_b.status == "disetujui" and lap_b.teks_tersamarkan == "pesan penipuan paket"
    # Admin melihat keterangannya di halaman setelah redirect.
    html = (await c.get(r2.headers["location"])).text
    assert "sudah ada di data latih" in html


async def test_teks_identik_label_sama_htmx_memberi_keterangan(admin, fabrik):
    c, csrf = admin
    a = await tambah(fabrik, "pesan sama", menit=1)
    b = await tambah(fabrik, "pesan sama", menit=2)
    await _kirim_setujui(c, csrf, a, "promo", "pesan sama")
    r = await _kirim_setujui(c, csrf, b, "promo", "pesan sama", **HTMX)
    assert r.status_code == 200 and "<html" not in r.text
    assert f'id="laporan-{b}"' in r.text and "sudah ada di data latih" in r.text
    assert len(await data_latih(fabrik)) == 1


async def test_teks_identik_dari_suntingan_admin_juga_terdeteksi(admin, fabrik):
    c, csrf = admin
    a = await tambah(fabrik, "pesan inti", menit=1)
    b = await tambah(fabrik, "Pak Budi bilang pesan inti", menit=2)
    await _kirim_setujui(c, csrf, a, "normal", "pesan inti")
    r = await _kirim_setujui(c, csrf, b, "normal", "pesan   inti")  # spasi dirapikan: identik
    assert r.headers["location"].endswith("hasil=sudah_ada")
    assert len(await data_latih(fabrik)) == 1
    assert (await laporan(fabrik, b)).teks_tersamarkan == "pesan inti"


async def test_teks_identik_label_beda_ditolak_dan_status_tidak_berubah(admin, fabrik):
    c, csrf = admin
    a = await tambah(fabrik, "pesan ambigu", menit=1)
    b = await tambah(fabrik, "Pak Budi pesan ambigu", menit=2)
    await _kirim_setujui(c, csrf, a, "penipuan", "pesan ambigu")
    # tanpa HTMX: halaman galat 422
    r = await _kirim_setujui(c, csrf, b, "promo", "pesan ambigu")
    assert r.status_code == 422
    assert "sudah ada di data latih dengan label: Penipuan" in r.text
    # HTMX: baris tampil lagi dengan galat, suntingan dan pilihan label dijaga
    h = await _kirim_setujui(c, csrf, b, "promo", "pesan ambigu", **HTMX)
    assert h.status_code == 422 and 'role="alert"' in h.text
    assert "sudah ada di data latih dengan label: Penipuan" in h.text
    assert '<option value="promo" selected>' in h.text
    lap_b = await laporan(fabrik, b)
    assert lap_b.status == "menunggu" and lap_b.dimoderasi_oleh is None
    assert lap_b.teks_tersamarkan == "Pak Budi pesan ambigu"  # suntingan tidak tersimpan
    assert len(await data_latih(fabrik)) == 1
    # Admin memilih label yang sama: berhasil sebagai "sudah ada".
    ok = await _kirim_setujui(c, csrf, b, "penipuan", "pesan ambigu")
    assert ok.headers["location"].endswith("hasil=sudah_ada")


async def test_service_setujui_mengembalikan_hasil_yang_jelas(fabrik):
    async with fabrik() as s:
        s.add(Admin(username="x", password_hash="h"))  # noqa: S106 (nilai uji)
        await s.commit()
        admin_id_ = (await s.scalars(select(Admin.id))).one()
    a = await tambah(fabrik, "satu")
    b = await tambah(fabrik, "dua")
    async with fabrik() as s:
        assert await layanan.setujui(s, a, admin_id_, "normal", "isi sama") is (
            layanan.HasilSetujui.DISETUJUI
        )
    async with fabrik() as s:
        assert await layanan.setujui(s, b, admin_id_, "normal", "isi sama") is (
            layanan.HasilSetujui.SUDAH_ADA
        )
    async with fabrik() as s:
        assert await layanan.setujui(s, a, admin_id_, "normal", "isi sama") is (
            layanan.HasilSetujui.SUDAH_DIPROSES
        )
    c = await tambah(fabrik, "tiga")
    async with fabrik() as s:
        with pytest.raises(layanan.LabelBentrok):
            await layanan.setujui(s, c, admin_id_, "promo", "isi sama")
    assert (await laporan(fabrik, c)).status == "menunggu"
    assert len(await data_latih(fabrik)) == 1


@pytest.mark.parametrize("label_kedua", ["penipuan", "promo"])
async def test_dua_persetujuan_bersamaan_untuk_teks_identik(fabrik, admin_id, label_kedua):
    """Dua Admin/VM menyetujui dua laporan yang menjadi teks sama pada saat yang sama."""
    for putaran in range(8):
        teks = f"balapan teks identik {label_kedua} {putaran}"
        a = await tambah(fabrik, f"A {teks}", menit=1)
        b = await tambah(fabrik, f"B {teks}", menit=2)

        async def setujui(id_: int, label: str, teks=teks):
            async with fabrik() as s:
                try:
                    return await layanan.setujui(s, id_, admin_id, label, teks)
                except layanan.LabelBentrok:
                    return "bentrok"

        hasil = await asyncio.gather(setujui(a, "penipuan"), setujui(b, label_kedua))
        baris = [x for x in await data_latih(fabrik) if x.teks == teks]
        assert len(baris) == 1  # tidak pernah dua baris
        if label_kedua == "penipuan":
            assert sorted(h.value for h in hasil) == ["disetujui", "sudah_ada"]
            assert {(await laporan(fabrik, i)).status for i in (a, b)} == {"disetujui"}
        else:
            assert "bentrok" in hasil
            menang = [h for h in hasil if h != "bentrok"]
            assert len(menang) == 1 and menang[0] is layanan.HasilSetujui.DISETUJUI
            status = sorted([(await laporan(fabrik, i)).status for i in (a, b)])
            assert status == ["disetujui", "menunggu"]  # yang kalah tetap menunggu


async def test_dua_persetujuan_bersamaan_lewat_http(admin, fabrik, aplikasi):
    c0, csrf = admin
    cookie = c0.cookies.get("cekdulu_admin", path="/admin")
    for putaran in range(5):
        teks = f"http bersamaan {putaran}"
        ids = [await tambah(fabrik, f"{n} {teks}", menit=n) for n in range(2)]

        async def kirim(id_: int, teks=teks):
            async with klien_baru(aplikasi) as c:
                c.cookies.set("cekdulu_admin", cookie, path="/admin")
                return await _kirim_setujui(c, csrf, id_, "normal", teks)

        hasil = await asyncio.gather(*(kirim(i) for i in ids))
        kode = sorted(r.headers["location"].rsplit("=", 1)[1] for r in hasil)
        assert kode == ["disetujui", "sudah_ada"]
        assert len([x for x in await data_latih(fabrik) if x.teks == teks]) == 1


# ------------------------------------------------------------------ butir 5: galat DB


def _galat_db(*_a, **_k):
    # Seperti galat sungguhan: pesan SQLAlchemy memuat parameter (teks laporan).
    raise OperationalError("INSERT INTO data_latih_tambahan ...", {"teks": RAHASIA}, Exception("x"))


async def _dengan_commit_gagal(monkeypatch, coro_fn):
    async def gagal(self):
        _galat_db()

    with monkeypatch.context() as m:
        m.setattr(AsyncSession, "commit", gagal)
        return await coro_fn()


@pytest.mark.parametrize("aksi", ["setujui", "tolak"])
async def test_galat_db_pada_aksi_moderasi_rollback_dan_pesan_ramah(
    admin, fabrik, monkeypatch, caplog, aksi
):
    c, csrf = admin
    id_ = await tambah(fabrik, "teks laporan")
    caplog.set_level(logging.DEBUG)

    async def kirim(**header):
        return await c.post(
            f"/admin/moderasi/{id_}/{aksi}",
            data={"csrf": csrf, "label": "normal", "teks": "teks laporan"},
            headers=header,
        )

    r = await _dengan_commit_gagal(monkeypatch, kirim)
    assert r.status_code == 303 and r.headers["location"].endswith("hasil=gagal")
    h = await _dengan_commit_gagal(monkeypatch, lambda: kirim(**HTMX))
    assert h.status_code == 503 and "<html" not in h.text and "Traceback" not in h.text
    assert "Gagal menyimpan" in h.text and f'id="laporan-{id_}"' in h.text
    # rollback: tidak ada yang berubah di DB
    lap = await laporan(fabrik, id_)
    assert lap.status == "menunggu" and lap.teks_tersamarkan == "teks laporan"
    assert await data_latih(fabrik) == []
    # parameter SQL (teks) tidak bocor ke log maupun respons
    assert RAHASIA not in caplog.text and RAHASIA not in r.text and RAHASIA not in h.text
    assert any("OperationalError" in x.getMessage() for x in caplog.records)
    # halaman Admin menampilkan pesan gagal setelah redirect, dan aksi bisa diulang
    assert "Gagal menyimpan" in (await c.get(r.headers["location"])).text
    ulang = await c.post(
        f"/admin/moderasi/{id_}/{aksi}",
        data={"csrf": csrf, "label": "normal", "teks": "teks laporan"},
    )
    assert ulang.status_code == 303 and "hasil=gagal" not in ulang.headers["location"]


async def test_galat_db_saat_setujui_tidak_menyisakan_baris_data_latih(admin, fabrik, monkeypatch):
    c, csrf = admin
    id_ = await tambah(fabrik, "teks laporan")

    async def lakukan():
        return await _kirim_setujui(c, csrf, id_, "normal", "teks laporan", **HTMX)

    r = await _dengan_commit_gagal(monkeypatch, lakukan)
    assert r.status_code == 503
    assert await data_latih(fabrik) == []


def _pakai_engine_aplikasi(monkeypatch, url_uji: str) -> None:
    monkeypatch.setenv("DATABASE_URL", url_uji)
    modul_db.ambil_engine.cache_clear()
    modul_db.pabrik_sesi.cache_clear()


async def test_engine_aplikasi_menyembunyikan_parameter_sql(engine, monkeypatch):
    url = _url_async(str(engine.url.render_as_string(hide_password=False)))
    _pakai_engine_aplikasi(monkeypatch, url)
    try:
        assert modul_db.ambil_engine().sync_engine.hide_parameters is True
        async with modul_db.pabrik_sesi()() as s:
            s.add(Laporan(teks_tersamarkan=RAHASIA, label_usulan="spam", persetujuan=True))
            with pytest.raises(IntegrityError) as galat:
                await s.commit()
        # Bagian "[parameters: ...]" milik SQLAlchemy disembunyikan. "DETAIL: Failing row" berasal
        # dari PostgreSQL sendiri dan tidak terpengaruh, itu sebabnya log hanya memuat jenis galat.
        pesan = str(galat.value)
        assert "[SQL parameters hidden due to hide_parameters=True]" in pesan
        assert "[parameters:" not in pesan
    finally:
        await modul_db.ambil_engine().dispose()
        modul_db.ambil_engine.cache_clear()
        modul_db.pabrik_sesi.cache_clear()


async def test_kontrol_engine_tanpa_hide_parameters_memang_bocor(fabrik):
    # Kontrol agar test di atas bermakna: tanpa `hide_parameters`, parameter SQL ikut dicetak.
    async with fabrik() as s:
        s.add(Laporan(teks_tersamarkan=RAHASIA, label_usulan="spam", persetujuan=True))
        with pytest.raises(IntegrityError) as galat:
            await s.commit()
    assert "[parameters:" in str(galat.value)


def _ringkas_oob(html: str) -> str:
    """Teks kotak ringkasan di respons HTMX; gagal jika tidak ada atau bukan OOB."""
    m = re.search(
        r'<section id="ringkasan-moderasi"[^>]*hx-swap-oob="true"[^>]*>(.*?)</section>', html, re.S
    )
    assert m, html
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(1))).strip()


async def test_setujui_htmx_memuat_ringkasan_baru(admin, fabrik):
    c, csrf = admin
    id_ = await tambah(fabrik)
    r = await c.post(
        f"/admin/moderasi/{id_}/setujui",
        data={"label": "penipuan", "teks": "pesan uji"},
        headers={**HTMX, "X-CSRF-Token": csrf},
    )
    assert r.status_code == 200
    assert "Menunggu 0 Disetujui 1 Ditolak 0 Data latih belum dipakai 1" in _ringkas_oob(r.text)


async def test_tolak_htmx_memuat_ringkasan_baru(admin, fabrik):
    c, csrf = admin
    id_ = await tambah(fabrik)
    await tambah(fabrik)
    r = await c.post(
        f"/admin/moderasi/{id_}/tolak", data={}, headers={**HTMX, "X-CSRF-Token": csrf}
    )
    assert r.status_code == 200
    assert "Menunggu 1 Disetujui 0 Ditolak 1 Data latih belum dipakai 0" in _ringkas_oob(r.text)


async def test_halaman_penuh_tidak_menandai_ringkasan_sebagai_oob(admin, fabrik):
    c, _ = admin
    await tambah(fabrik)
    html = (await c.get("/admin/moderasi")).text
    assert 'id="ringkasan-moderasi"' in html and "hx-swap-oob" not in html
