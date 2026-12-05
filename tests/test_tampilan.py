"""Tampilan: salinan teks per tingkat, tanpa gaya/skrip inline, sprite ikon, dan kontras warna.

Tanpa DB dan tanpa jaringan: templat dirender langsung dengan konteks buatan.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.routes import templates
from app.routes.edukasi import IKON_MODUS, baca_isi
from app.routes.halaman import format_nominal, konteks_hasil, konteks_qris
from app.routes.riwayat import IKON_JENIS, IKON_TINGKAT, BarisRiwayat
from app.services.pemeriksaan_qr import PANJANG_ISI_TAMPIL, ringkas_isi
from app.services.putusan import JUDUL, PENENANG, SARAN, TINDAKAN, Putusan
from app.services.qris import HasilQris

ROOT = Path(__file__).resolve().parents[1]
DIR_TEMPLAT = ROOT / "app" / "templates"
BERKAS_IKON = ROOT / "app" / "static" / "ikon.svg"
BERKAS_CSS = ROOT / "app" / "static" / "css" / "app.css"
DOKUMEN_UI = ROOT / "docs" / "desain-ui.md"

TINGKAT = ("bahaya", "waspada", "aman")
# Ikon yang dipilih templat lewat variabel (tidak terlihat oleh regex literal).
IKON_DINAMIS = (
    {"perisai-x", "perisai-tanda-seru", "perisai-centang"}
    | set(IKON_MODUS.values())
    | set(IKON_JENIS.values())
    | set(IKON_TINGKAT.values())
)


def _putusan(tingkat: str) -> Putusan:
    return Putusan(
        tingkat=tingkat,  # type: ignore[arg-type]
        judul=JUDUL[tingkat],  # type: ignore[index]
        skor=0.5,
        label_teks="penipuan",
        keyakinan_teks=0.9,
        alasan=["Alasan uji satu", "Kata yang memicu: *hadiah*"],
        alasan_utama="Alasan uji satu",
        saran=SARAN[tingkat],  # type: ignore[index]
        ada_apk=False,
        domain=["ha********.xyz"],
        disclaimer="Hasil ini bantuan, bukan kepastian.",
        catatan=[],
    )


def _render_hasil(tingkat: str) -> str:
    hasil = SimpleNamespace(putusan=_putusan(tingkat), hasil_url=[], pemeriksaan_id=uuid.uuid4())
    return templates.get_template("_hasil.html").render(konteks_hasil(hasil))  # type: ignore[arg-type]


@pytest.mark.parametrize("tingkat", TINGKAT)
def test_hasil_menampilkan_penenang_dan_semua_tindakan(tingkat):
    html = _render_hasil(tingkat)
    assert PENENANG[tingkat] in html  # type: ignore[index]
    for ikon_id, teks in TINDAKAN[tingkat]:  # type: ignore[index]
        assert teks in html
        assert f"ikon.svg#{ikon_id}" in html
    assert 'id="judul-hasil" tabindex="-1"' in html
    assert "Yang sebaiknya kamu lakukan" in html
    assert "Cek pesan lain" in html and "Bagikan ke keluarga" in html


def test_judul_alasan_menyesuaikan_tingkat():
    assert "Yang kami periksa" in _render_hasil("aman")
    assert "Kenapa kami curiga" in _render_hasil("bahaya")


@pytest.mark.parametrize("tingkat", TINGKAT)
def test_halaman_bersama_menampilkan_penenang_dan_tindakan(tingkat):
    r = {"judul": JUDUL[tingkat], "alasan": "Alasan uji", "saran": SARAN[tingkat]}  # type: ignore[index]
    html = templates.get_template("bersama.html").render(
        {
            "r": r,
            "kelas": tingkat,
            "ikon": "!",
            "penenang": PENENANG[tingkat],  # type: ignore[index]
            "tindakan": TINDAKAN[tingkat],  # type: ignore[index]
            "domain": [],
            "disclaimer": "Hasil ini bantuan, bukan kepastian.",
        }
    )
    assert PENENANG[tingkat] in html  # type: ignore[index]
    for _, teks in TINDAKAN[tingkat]:  # type: ignore[index]
        assert teks in html
    assert "Alasan uji" in html


def _qris(**kw) -> HasilQris:
    isi = {
        "merchant": "Warung Fiktif",
        "kota": "Kota Fiktif",
        "crc_valid": True,
        "alasan_crc": None,
        "dinamis": False,
        "nominal": None,
        "mata_uang": "360",
        "negara": "ID",
        "qris_nasional": True,
        "nama_dibersihkan": False,
    }
    return HasilQris(**{**isi, **kw})


def _render_qris(q: HasilQris | None, **tambahan) -> str:
    konteks = {**konteks_qris(q), "isi_mentah": "000201...", "jumlah_qr": 1, **tambahan}
    return templates.get_template("_hasil_qris.html").render(konteks)


def test_kartu_qris_netral_tanpa_putusan_dan_bagikan():
    html = _render_qris(_qris())
    assert "Warung Fiktif" in html and "Kota Fiktif" in html and "QRIS nasional" in html
    assert "Pastikan nama ini sama dengan toko tempat kamu membayar." in html
    assert 'id="judul-hasil" tabindex="-1"' in html
    for kata in ("putusan-", "kartu-bahaya", "Bagikan", "kotak waspada"):
        assert kata not in html
    assert "Isi QR:" not in html
    assert "Isi kode mentah" in html and "000201..." in html
    _tanpa_inline(html)


def test_kartu_qris_peringatan_crc_nama_dan_rusak():
    html = _render_qris(_qris(crc_valid=False, nama_dibersihkan=True))
    assert html.count('class="kotak waspada"') == 2
    assert "Kode ini rusak atau isinya sudah diubah." in html
    assert "karakter tersembunyi" in html
    rusak = _render_qris(None)
    assert "Kode pembayaran ini tidak bisa dibaca dengan benar." in rusak
    assert 'id="judul-hasil"' in rusak and "Pastikan nama ini" not in rusak


def test_kartu_qris_catatan_jumlah_qr():
    assert "Ada 3 kode QR; yang diperiksa yang pertama." in _render_qris(_qris(), jumlah_qr=3)
    assert "Ada " not in _render_qris(_qris(), jumlah_qr=1)


def test_hasil_pesan_dari_qr_memuat_baris_isi_qr_di_escape():
    hasil = SimpleNamespace(putusan=_putusan("bahaya"), hasil_url=[], pemeriksaan_id=uuid.uuid4())
    konteks = {**konteks_hasil(hasil), "isi_qr": "<i>x</i>", "jumlah_qr": 2}  # type: ignore[arg-type]
    html = templates.get_template("_hasil.html").render(konteks)
    assert "Isi QR:" in html and "&lt;i&gt;x&lt;/i&gt;" in html and "<i>x</i>" not in html
    assert "Ada 2 kode QR; yang diperiksa yang pertama." in html
    assert "Isi QR:" not in _render_hasil("bahaya")


@pytest.mark.parametrize(
    ("nominal", "mata_uang", "harapan"),
    [
        ("25000", "360", "Rp25.000"),
        ("1500000", "360", "Rp1.500.000"),
        ("10000.50", "360", "Rp10.000,50"),
        ("10000.00", "360", "Rp10.000"),
        ("5", "840", "5 (kode mata uang 840)"),
        ("", "360", None),
        (None, "360", None),
        ("1E999999999", "360", "1E999999999"),
        ("<b>", "360", "<b>"),
    ],
)
def test_format_nominal(nominal, mata_uang, harapan):
    assert format_nominal(nominal, mata_uang) == harapan


def test_ringkas_isi_buang_karakter_tersembunyi_dan_potong():
    assert ringkas_isi("a\u202eb\u200bc\x00d\n  e") == "a b c d e"
    panjang = ringkas_isi("x" * 500)
    assert len(panjang) == PANJANG_ISI_TAMPIL and panjang.endswith("…")
    assert ringkas_isi("pendek") == "pendek"


def test_beranda_memuat_dua_panel_dan_panel_qr_disembunyikan_hanya_oleh_js():
    html = TestClient(app).get("/").text
    assert 'id="panel-teks"' in html and 'id="panel-qr"' in html
    assert re.search(r'<section id="panel-qr"[^>]*data-tidak-aktif', html)
    assert not re.search(r'<section id="panel-teks"[^>]*data-tidak-aktif', html)


def _tanpa_inline(html: str) -> None:
    assert not re.search(r"\sstyle\s*=", html, re.I)
    assert not re.search(r"<style[\s>]", html, re.I)
    assert not re.search(r"\son[a-z]+\s*=", html, re.I)
    for tag in re.findall(r"<script\b[^>]*>", html, re.I):
        assert re.search(r"\ssrc=", tag), f"skrip inline: {tag}"
    assert not re.search(r"<script\b(?![^>]*\ssrc=)[^>]*>", html, re.I)


@pytest.mark.parametrize("tingkat", TINGKAT)
def test_hasil_tanpa_gaya_atau_skrip_inline(tingkat):
    _tanpa_inline(_render_hasil(tingkat))


def test_beranda_dan_halaman_lain_tanpa_gaya_atau_skrip_inline():
    klien = TestClient(app)
    for path in ("/", "/tentang-model"):
        r = klien.get(path)
        assert r.status_code == 200
        _tanpa_inline(r.text)
    r = klien.get("/")
    assert "Cek sekarang" in r.text and 'role="status"' in r.text
    assert "Sedang memeriksa" in r.text and "umur domain" in r.text


def test_sprite_ikon_tersaji_dan_semua_rujukan_ada():
    r = TestClient(app).get("/static/ikon.svg")
    assert r.status_code == 200
    ada = set(re.findall(r'<symbol id="([a-z-]+)"', r.text))
    assert ada == set(re.findall(r'<symbol id="([a-z-]+)"', BERKAS_IKON.read_text()))
    dirujuk = set(IKON_DINAMIS)
    for berkas in DIR_TEMPLAT.glob("*.html"):
        dirujuk |= set(re.findall(r"ikon\.svg#([a-z-]+)", berkas.read_text(encoding="utf-8")))
    for tindakan in TINDAKAN.values():
        dirujuk |= {ikon_id for ikon_id, _ in tindakan}
    assert dirujuk - ada == set()
    for wajib in ("perisai", "kaca-pembesar", "panah-kiri", "segitiga-peringatan", "info"):
        assert wajib in ada


# ------------------------------------------------------------------ kontras WCAG


def _heks(nilai: str) -> tuple[int, int, int]:
    n = nilai.lstrip("#")
    return int(n[0:2], 16), int(n[2:4], 16), int(n[4:6], 16)


def _luminans(nilai: str) -> float:
    def kanal(c: int) -> float:
        s = c / 255
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = (kanal(c) for c in _heks(nilai))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def rasio_kontras(a: str, b: str) -> float:
    la, lb = sorted((_luminans(a), _luminans(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def _token_dokumen() -> dict[str, tuple[str, str]]:
    """Token dari tabel docs/desain-ui.md: nama -> (terang, gelap)."""
    hasil: dict[str, tuple[str, str]] = {}
    for baris in DOKUMEN_UI.read_text(encoding="utf-8").splitlines():
        if not baris.startswith("| `--"):
            continue
        sel = [s.strip() for s in baris.strip("|").split("|")]
        nama = re.findall(r"`(--[a-z-]+)`", sel[0])
        warna_terang = re.findall(r"#[0-9A-Fa-f]{6}", sel[1])
        warna_gelap = re.findall(r"#[0-9A-Fa-f]{6}", sel[2])
        assert len(nama) == len(warna_terang) == len(warna_gelap), baris
        for n, t, g in zip(nama, warna_terang, warna_gelap, strict=True):
            hasil[n] = (t.upper(), g.upper())
    return hasil


def _token_css() -> tuple[dict[str, str], dict[str, str]]:
    css = BERKAS_CSS.read_text(encoding="utf-8")
    pola = r':root\s*\{(.*?)\}\s*/\*[^*]*\*/\s*:root\[data-tema="gelap"\]\s*\{(.*?)\}'
    cocok = re.search(pola, css, re.S)
    assert cocok

    def baca(blok: str) -> dict[str, str]:
        return {k: v.upper() for k, v in re.findall(r"(--[a-z-]+):\s*(#[0-9A-Fa-f]{6})", blok)}

    return baca(cocok.group(1)), baca(cocok.group(2))


TOKEN_GELAP = {
    "--latar": "#0F1520",
    "--kartu": "#172030",
    "--teks": "#E9EEF5",
    "--redup": "#A7B3C4",
    "--garis": "#2B3648",
    "--aksen": "#7EA8FF",
    "--aksen-teks": "#0A1631",
    "--bahaya-bg": "#3B171A",
    "--bahaya-fg": "#FFB4AE",
    "--waspada-bg": "#382A0C",
    "--waspada-fg": "#FFD27D",
    "--aman-bg": "#0E2E22",
    "--aman-fg": "#8EDFB3",
}

PASANGAN = [
    ("--teks", "--latar"),
    ("--redup", "--latar"),
    ("--teks", "--kartu"),
    ("--redup", "--kartu"),
    ("--aksen", "--latar"),
    ("--aksen", "--kartu"),
    ("--aksen-teks", "--aksen"),
    ("--teks", "--garis"),
    ("--bahaya-fg", "--bahaya-bg"),
    ("--waspada-fg", "--waspada-bg"),
    ("--aman-fg", "--aman-bg"),
]


def test_css_memakai_token_yang_sama_dengan_dokumen():
    # Token terang tidak berubah dan masih sama dengan dokumen. Token gelap sudah diganti
    # (biru-batu) sehingga nilainya dikunci di TOKEN_GELAP sampai dokumen diperbarui.
    dok = _token_dokumen()
    terang, gelap = _token_css()
    for nama, (t, _) in dok.items():
        assert terang[nama] == t, nama
    assert gelap == TOKEN_GELAP


@pytest.mark.parametrize("mode", ["terang", "gelap"])
@pytest.mark.parametrize(("depan", "belakang"), PASANGAN)
def test_kontras_pasangan_warna_minimal_4_5(mode, depan, belakang):
    terang, gelap = _token_css()
    warna = terang if mode == "terang" else gelap
    assert rasio_kontras(warna[depan], warna[belakang]) >= 4.5, (mode, depan, belakang)


# ------------------------------------------------------------------ Riwayat dan Edukasi


def _baris(**kw) -> BarisRiwayat:
    isi = {
        "waktu": "3 Des 2026, 14.05",
        "jenis": "Pesan",
        "ikon_jenis": "pesan",
        "judul": "Waspada: jangan klik",
        "kelas": "waspada",
        "nama_tingkat": "Waspada",
        "ikon_tingkat": "perisai-tanda-seru",
        "domain": ["ha********.xyz"],
    }
    return BarisRiwayat(**{**isi, **kw})


def _render_halaman_baru() -> dict[str, str]:
    isi = baca_isi(
        '{"ringkasan": "R", "ciri": ["c"], "yang_harus_dilakukan": ["y"],'
        ' "sumber": [{"nama": "N", "url": "https://contoh.id/x"}]}'
    )
    konteks_riwayat = {"baris": [_baris()], "dihapus": True, "hari": 30, "baris_maks": 50}
    kartu = [{"id": 1, "judul": "J", "ikon": "pesan", "ringkasan": "R"}]
    return {
        "riwayat": templates.get_template("riwayat.html").render(konteks_riwayat),
        "riwayat_kosong": templates.get_template("riwayat.html").render(
            {**konteks_riwayat, "baris": [], "dihapus": False}
        ),
        "hapus": templates.get_template("riwayat_hapus.html").render({}),
        "edukasi": templates.get_template("edukasi.html").render({"kartu": kartu}),
        "edukasi_kosong": templates.get_template("edukasi.html").render({"kartu": []}),
        "artikel": templates.get_template("edukasi_artikel.html").render(
            {"judul": "J", "ikon": "pesan", "isi": isi}
        ),
    }


def test_halaman_riwayat_dan_edukasi_tanpa_gaya_atau_skrip_inline():
    for html in _render_halaman_baru().values():
        _tanpa_inline(html)


def test_riwayat_menampilkan_tingkat_dengan_ikon_dan_teks_bukan_warna_saja():
    html = _render_halaman_baru()["riwayat"]
    assert "ikon.svg#perisai-tanda-seru" in html and ">Waspada<" in html
    assert "kartu-waspada" in html and "ha********.xyz" in html
    assert "Hapus riwayat saya" in html and "Riwayat hanya tersimpan di browser ini" in html
    assert "Teks pesan yang kamu cek tidak disimpan" in html


def test_riwayat_kosong_ramah_dengan_tautan_ke_cek():
    html = _render_halaman_baru()["riwayat_kosong"]
    assert "Belum ada riwayat" in html and 'href="/"' in html
    assert "Hapus riwayat saya" not in html


def test_artikel_edukasi_tautan_sumber_aman():
    html = _render_halaman_baru()["artikel"]
    assert 'href="https://contoh.id/x" rel="noopener noreferrer"' in html
    for judul in ("Ciri-cirinya", "Yang sebaiknya kamu lakukan", "Sumber"):
        assert judul in html


def test_nav_utama_punya_lima_tautan():
    html = templates.get_template("base.html").render({})
    nav = re.search(r"<nav.*?</nav>", html, re.S)
    assert nav
    assert re.findall(r'<a href="([^"]+)">', nav.group(0)) == [
        "/",
        "/riwayat",
        "/edukasi",
        "/statistik",
        "/tentang-model",
    ]


def test_hasil_apk_berbahaya_menautkan_ke_artikel_apk_tanpa_menyentuh_yang_lain():
    def render(tingkat: str, ada_apk: bool) -> str:
        p = replace(_putusan(tingkat), ada_apk=ada_apk)
        hasil = SimpleNamespace(putusan=p, hasil_url=[], pemeriksaan_id=uuid.uuid4())
        return templates.get_template("_hasil.html").render(konteks_hasil(hasil))  # type: ignore[arg-type]

    assert 'href="/edukasi/apk"' in render("bahaya", True)
    assert 'href="/edukasi/apk"' in render("waspada", True)
    assert "/edukasi/apk" not in render("bahaya", False)
    assert "/edukasi/apk" not in render("aman", True)


# ------------------------------------------------------------------ Tema terang/gelap


def test_base_memuat_tema_js_sinkron_di_head():
    html = TestClient(app).get("/").text
    kepala = html[: html.index("</head>")]
    tag = re.search(r'<script\b[^>]*src="/static/js/tema\.js"[^>]*>', kepala)
    assert tag, "tema.js harus ada di <head>"
    assert not re.search(r"\b(defer|async)\b", tag.group(0))
    assert '<meta name="color-scheme" content="light dark">' in kepala
    assert kepala.index("tema.js") < kepala.index("app.css")
    assert (ROOT / "app" / "static" / "js" / "tema.js").exists()


def test_tombol_ganti_tema_ada_di_header_utama_dan_admin():
    pola = (
        r'<button type="button" class="ganti-tema" data-ganti-tema '
        r'aria-pressed="false" aria-label="Ganti ke tema gelap">'
    )
    assert re.search(pola, TestClient(app).get("/").text)
    dasar = (DIR_TEMPLAT / "admin" / "_dasar.html").read_text(encoding="utf-8")
    assert re.search(pola, dasar)
    for ikon in ("bulan", "matahari"):
        assert f"ikon.svg#{ikon}" in dasar


def test_sprite_memuat_bulan_dan_matahari():
    ada = set(re.findall(r'<symbol id="([a-z-]+)"', BERKAS_IKON.read_text()))
    assert {"bulan", "matahari"} <= ada


def test_css_tema_lewat_atribut_bukan_prefers_color_scheme():
    css = BERKAS_CSS.read_text(encoding="utf-8")
    assert "prefers-color-scheme" not in css
    assert ':root[data-tema="gelap"]' in css
    assert "color-scheme: light" in css and "color-scheme: dark" in css
    assert "html:not(.js) .ganti-tema" in css


def test_tema_js_memakai_penyimpanan_aman_dan_kunci_yang_disepakati():
    js = (ROOT / "app" / "static" / "js" / "tema.js").read_text(encoding="utf-8")
    assert "cekdulu-tema" in js and "try" in js and "data-ganti-tema" in js
    assert "Ganti ke tema terang" in js and "Ganti ke tema gelap" in js


KALIMAT_KAKI = (
    "CekDulu hanya alat bantu, bukan kepastian. Kalau sudah telanjur jadi korban, "
    "segera hubungi bank kamu dan lapor lewat iasc.ojk.go.id atau OJK 157."
)


def _periksa_kaki(html: str) -> None:
    kaki = re.search(r'<footer class="kaki">(.*?)</footer>', html, re.S)
    assert kaki, "footer tidak ada"
    teks = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", kaki.group(1))).strip()
    assert teks == KALIMAT_KAKI
    assert re.search(
        r'<a href="https://iasc\.ojk\.go\.id" rel="noopener noreferrer">iasc\.ojk\.go\.id</a>',
        kaki.group(1),
    )
    assert '<a href="tel:157">OJK 157</a>' in kaki.group(1)
    _tanpa_inline(html)


def test_kaki_pelaporan_muncul_di_semua_halaman_berbasis_base():
    klien = TestClient(app)
    for path in ("/", "/tentang-model"):
        r = klien.get(path)
        assert r.status_code == 200, path
        _periksa_kaki(r.text)
    # /edukasi, /statistik, /riwayat butuh basis data; render templatnya langsung.
    _periksa_kaki(templates.get_template("statistik.html").render({"keadaan": "kosong"}))
    for html in _render_halaman_baru().values():
        _periksa_kaki(html)


def test_kaki_pelaporan_tidak_ada_di_halaman_bersama_yang_sengaja_polos():
    # Halaman /h/<token> dan Admin menimpa blok kaki; halaman bersama memuat disclaimer sendiri.
    html = templates.get_template("bersama.html").render(
        {
            "r": {"judul": "J", "alasan": "A", "saran": "S"},
            "kelas": "aman",
            "ikon": "i",
            "penenang": "P",
            "tindakan": [],
            "domain": [],
            "disclaimer": "D",
        }
    )
    assert '<footer class="kaki">' not in html
