"""Laporan pengguna: penyamaran, validasi, dan templat. Tanpa DB dan tanpa jaringan."""

from __future__ import annotations

import re
from types import SimpleNamespace

import pytest

from app.keamanan_http import ATURAN_LAJU, PembatasLaju
from app.routes import asal, riwayat, templates
from app.routes.admin_moderasi import BarisLaporan, Tebakan, _jalankan_model
from app.services import laporan as layanan
from app.services.pemeriksaan import PANJANG_TEKS_MAKS

# ------------------------------------------------------------------ siapkan_teks


@pytest.mark.parametrize(
    ("masukan", "tidak_boleh_ada", "harus_ada"),
    [
        ("Transfer ke 0812-3456-7890 sekarang", "7890", "[nomor HP]"),
        ("Hubungi +62 812 3456 7890 segera", "3456", "[nomor HP]"),
        ("Rekening BCA 1234567890 atas nama CS", "1234567890", "[angka]"),
        ("Kirim ke rek 1234 5678 9012 3456", "9012", "[angka]"),
        ("Email kami budi.santoso+x@contoh.co.id ya", "budi.santoso", "[email]"),
        ("Klik https://hadiah-bri.xyz/a?token=rahasia sekarang", "hadiah-bri", "[tautan]"),
        ("Buka www.hadiah-bri.xyz hari ini", "hadiah-bri", "[tautan]"),
        ("Hadiah​ ke‮ 0812​34567890", "34567890", "[nomor HP]"),
    ],
)
def test_siapkan_teks_samarkan_data_pribadi(masukan, tidak_boleh_ada, harus_ada):
    hasil = layanan.siapkan_teks(masukan)
    assert tidak_boleh_ada not in hasil
    assert harus_ada in hasil
    assert "​" not in hasil and "‮" not in hasil


def test_siapkan_teks_merapikan_spasi_dan_baris_baru():
    assert layanan.siapkan_teks("  halo \n\n  dunia\t!  ") == "halo dunia !"


@pytest.mark.parametrize("kosong", ["", "   ", "\n\t", "\x00\x00", "​​", "\x01\x02"])
def test_siapkan_teks_kosong_ditolak(kosong):
    with pytest.raises(layanan.LaporanTidakValid) as e:
        layanan.siapkan_teks(kosong)
    assert str(e.value) == layanan.PESAN_TEKS_KOSONG


def test_siapkan_teks_batas_panjang_tepat_dan_lewat():
    assert layanan.siapkan_teks("a" * PANJANG_TEKS_MAKS) == "a" * PANJANG_TEKS_MAKS
    with pytest.raises(layanan.LaporanTidakValid) as e:
        layanan.siapkan_teks("a" * (PANJANG_TEKS_MAKS + 1))
    assert str(e.value) == layanan.PESAN_TEKS_PANJANG


def test_siapkan_teks_menolak_hasil_saringan_yang_memanjang_karena_nfkc():
    # U+FDFA menjadi 18 karakter setelah NFKC: 300 buah lolos batas mentah tetapi tidak lolos
    # batas sesudah disaring.
    masukan = "ﷺ" * 300
    assert len(masukan) <= PANJANG_TEKS_MAKS
    with pytest.raises(layanan.LaporanTidakValid) as e:
        layanan.siapkan_teks(masukan)
    assert str(e.value) == layanan.PESAN_TEKS_PANJANG


def test_pesan_galat_tidak_memuat_teks_masukan():
    rahasia = "RAHASIA-0812345678901"
    with pytest.raises(layanan.LaporanTidakValid) as e:
        layanan.siapkan_teks(rahasia + "a" * PANJANG_TEKS_MAKS)
    assert "RAHASIA" not in str(e.value)


@pytest.mark.parametrize("label", ["", "Penipuan", "spam", "penipuan ", "NORMAL", "promo;--"])
def test_label_di_luar_daftar_ditolak(label):
    with pytest.raises(layanan.LaporanTidakValid):
        layanan.periksa_label(label)


def test_label_sah_cocok_dengan_constraint_db():
    from sqlalchemy import CheckConstraint

    from app.models import DataLatihTambahan, Laporan

    for tabel in (Laporan, DataLatihTambahan):
        teks = " ".join(
            str(c.sqltext) for c in tabel.__table__.constraints if isinstance(c, CheckConstraint)
        )
        for label in layanan.LABEL_SAH:
            assert f"'{label}'" in teks


@pytest.mark.parametrize(
    ("nilai", "harapan"),
    [(None, 1), ("", 1), ("abc", 1), ("0", 1), ("-5", 1), ("3", 3), ("9" * 20, 100000)],
)
def test_klem_halaman(nilai, harapan):
    assert layanan.klem_halaman(nilai) == harapan


# ------------------------------------------------------------------ aturan dan helper bersama


def test_aturan_laju_laporan_5_per_jam_hanya_post_laporan():
    aturan = next(a for a in ATURAN_LAJU if a.nama == "laporan")
    assert (aturan.maks, aturan.jendela_detik, aturan.metode) == (5, 3600, ("POST",))
    p = PembatasLaju()
    assert p.aturan_untuk("POST", "/laporan").nama == "laporan"
    assert p.aturan_untuk("GET", "/laporan/form") is None
    assert p.aturan_untuk("POST", "/laporan/form") is None


def test_asal_sama_satu_helper_untuk_riwayat_dan_laporan():
    from app.routes import laporan as rute_laporan

    assert riwayat.asal_sama is asal.asal_sama
    assert rute_laporan.asal_sama is asal.asal_sama


# ------------------------------------------------------------------ tebakan model


class _Prediksi:
    def __init__(self, label: str, keyakinan: float) -> None:
        self.label, self.keyakinan = label, keyakinan


class _ModelSebagian:
    def prediksi(self, teks: str):
        if teks == "rusak":
            raise RuntimeError(teks)
        return _Prediksi("penipuan", 0.876)


def test_jalankan_model_per_teks_dan_gagal_satu_tidak_mematikan_yang_lain():
    hasil = _jalankan_model(_ModelSebagian(), ["a", "rusak", "b"])
    assert hasil == [Tebakan("Penipuan", 88), None, Tebakan("Penipuan", 88)]


# ------------------------------------------------------------------ templat


def _tanpa_inline(html: str) -> None:
    assert not re.search(r"\sstyle\s*=", html, re.I)
    assert not re.search(r"<style[\s>]", html, re.I)
    assert not re.search(r"\son[a-z]+\s*=", html, re.I)
    assert not re.search(r"<script\b(?![^>]*\ssrc=)[^>]*>", html, re.I)


def _form(**kw) -> str:
    konteks = {
        "teks": "",
        "label_usulan": "penipuan",
        "galat": None,
        "batas_teks": PANJANG_TEKS_MAKS,
        "pilihan_label": layanan.NAMA_LABEL_USULAN,
        **kw,
    }
    return templates.get_template("_laporan_form.html").render(konteks)


def test_formulir_laporan_memuat_persetujuan_label_dan_batas():
    html = _form()
    assert 'name="persetujuan"' in html and 'value="ya"' in html
    assert "Saya setuju pesan ini disimpan dan dipakai untuk melatih model CekDulu" in html
    assert "Jangan sertakan nama orang" in html
    assert re.search(r'name="persetujuan"[^>]*required', html)
    assert 'maxlength="5000"' in html
    for nama in ("Penipuan", "Promosi/iklan", "Bukan penipuan (hasil CekDulu keliru)"):
        assert nama in html
    # label bawaan: penipuan; kotak persetujuan tidak pernah tercentang sebelumnya
    assert re.search(r'value="penipuan" checked', html)
    assert "checked" not in html.split('name="persetujuan"')[1].split(">")[0]
    _tanpa_inline(html)


def test_formulir_laporan_memilih_label_dan_menampilkan_galat():
    html = _form(label_usulan="normal", galat="Centang dulu.")
    assert re.search(r'value="normal" checked', html)
    assert not re.search(r'value="penipuan" checked', html)
    assert 'role="alert"' in html and "Centang dulu." in html


def test_formulir_laporan_meng_escape_teks_dan_galat():
    html = _form(teks='</textarea><script>alert("x")</script>', galat="<b>galat</b>")
    assert "<script>alert" not in html and "<b>galat</b>" not in html
    assert "&lt;/textarea&gt;&lt;script&gt;" in html and "&lt;b&gt;galat&lt;/b&gt;" in html


def test_halaman_terima_meng_escape_teks_dan_beda_untuk_duplikat():
    muatan = '<img src=x onerror="alert(1)"><script>alert(2)</script>'
    templat = templates.get_template("_laporan_terima.html")
    baru = templat.render({"teks_tersimpan": muatan, "baru": True})
    ganda = templat.render({"teks_tersimpan": muatan, "baru": False})
    for html in (baru, ganda):
        assert "<img" not in html and "<script>alert" not in html
        assert "&lt;img src=x onerror=" in html
        assert 'class="teks-laporan"' in html
    for html in (templat.render({"teks_tersimpan": "aman", "baru": b}) for b in (True, False)):
        _tanpa_inline(html)
    assert "masuk antrean" in baru and "tidak kami simpan dua kali" in ganda


def _baris(**kw) -> BarisLaporan:
    isi = {
        "id": 7,
        "waktu": "3 Des 2026, 14.05",
        "teks": "pesan <b>uji</b>",
        "label_usulan": "penipuan",
        "nama_label_usulan": "Penipuan",
        "tebakan": Tebakan("Penipuan", 91),
        "label_form": "penipuan",
        "teks_form": "pesan <b>uji</b>",
    }
    return BarisLaporan(**{**isi, **kw})


def _render_baris(b: BarisLaporan) -> str:
    return templates.get_template("admin/_moderasi_baris.html").render(
        {"b": b, "halaman": 2, "pilihan_label": layanan.NAMA_LABEL_AKHIR, "csrf": "tok"}
    )


def test_baris_moderasi_meng_escape_teks_di_tampilan_dan_di_textarea():
    muatan = "</textarea><script>alert(1)</script>"
    html = _render_baris(_baris(teks=muatan, teks_form="</textarea><i>"))
    assert "<script>alert(1)" not in html and "<i>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert 'class="teks-laporan"' in html
    assert html.count("</textarea>") == 1
    _tanpa_inline(html)


def test_baris_moderasi_menampilkan_tebakan_atau_tidak_tersedia():
    assert "Penipuan (91%)" in _render_baris(_baris())
    assert "tidak tersedia" in _render_baris(_baris(tebakan=None))


def test_baris_moderasi_label_bawaan_dan_dua_form_dengan_csrf():
    html = _render_baris(_baris(label_usulan="promo", label_form="promo"))
    assert re.search(r'<option value="promo" selected>', html)
    assert html.count('name="csrf"') == 2 and html.count('name="hal" value="2"') == 2
    assert 'action="/admin/moderasi/7/setujui"' in html
    assert 'action="/admin/moderasi/7/tolak"' in html
    assert 'hx-target="closest article"' in html


def test_baris_moderasi_galat_membuka_detail_dan_mempertahankan_sunting():
    html = _render_baris(_baris(galat="Teks terlalu panjang.", teks_form="suntingan saya"))
    assert 'role="alert"' in html and "Teks terlalu panjang." in html
    assert "<details open>" in html and "suntingan saya" in html


def test_halaman_moderasi_antrean_kosong_dan_nav():
    from app.services.laporan import Jumlah

    html = templates.get_template("admin/moderasi.html").render(
        {
            "admin": SimpleNamespace(username="budi"),
            "csrf": "tok",
            "baris": [],
            "jumlah": Jumlah(0, 3, 2, 5),
            "halaman": 1,
            "ada_sebelum": False,
            "ada_berikut": False,
            "ukuran": 20,
            "notif": None,
            "pilihan_label": layanan.NAMA_LABEL_AKHIR,
            "model_ada": False,
        }
    )
    assert "Antrean kosong" in html and "Data latih belum dipakai" in html
    assert "tebakan model tidak tampil" in html
    assert "Halaman antrean" not in html
    _tanpa_inline(html)


# ------------------------------------------------------------------ butir 6: hanya penanda


HANYA_PENANDA = [
    "https://hadiah-bri.xyz/klaim",
    "0812-3456-7890",
    "1234567890",
    "budi@contoh.co.id",
    "https://a.co/x 0812-3456-7890",
    "https://a.co/x, 0812 3456 7890; budi@contoh.co.id!",
    "[tautan]",
    "[nomor HP] [angka] [email] [tautan]",
    "(021) 5551234 ...",
    "-- [angka] --",
    "!!!",
    "😀😀",
]


@pytest.mark.parametrize("masukan", HANYA_PENANDA)
def test_siapkan_teks_menolak_teks_yang_hanya_berisi_penanda(masukan):
    with pytest.raises(layanan.LaporanTidakValid) as e:
        layanan.siapkan_teks(masukan)
    assert str(e.value) == layanan.PESAN_TANPA_ISI
    assert masukan not in str(e.value)


@pytest.mark.parametrize(
    "masukan",
    ["Klik https://a.co/x", "Rp 1.000", "tolong cek 0812-3456-7890 ini", "a", "5", "OTP 1234"],
)
def test_siapkan_teks_menerima_teks_yang_masih_punya_huruf_atau_angka(masukan):
    assert layanan.siapkan_teks(masukan)


def test_tebakan_model_menerima_teks_dalam_bentuk_token_model():
    diterima: list[str] = []

    class ModelPerekam:
        def prediksi(self, teks: str):
            diterima.append(teks)
            return SimpleNamespace(label="penipuan", keyakinan=0.9)

    hasil = _jalankan_model(ModelPerekam(), ["Hubungi [nomor HP] lewat [tautan], rek [angka]"])
    assert diterima == ["Hubungi phonetoken lewat urltoken , rek numtoken"]
    assert hasil == [Tebakan("Penipuan", 90)]
