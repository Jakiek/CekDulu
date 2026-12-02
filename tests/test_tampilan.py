"""Tampilan: salinan teks per tingkat, tanpa gaya/skrip inline, sprite ikon, dan kontras warna.

Tanpa DB dan tanpa jaringan: templat dirender langsung dengan konteks buatan.
"""

from __future__ import annotations

import re
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.routes import templates
from app.routes.halaman import konteks_hasil
from app.services.putusan import JUDUL, PENENANG, SARAN, TINDAKAN, Putusan

ROOT = Path(__file__).resolve().parents[1]
DIR_TEMPLAT = ROOT / "app" / "templates"
BERKAS_IKON = ROOT / "app" / "static" / "ikon.svg"
BERKAS_CSS = ROOT / "app" / "static" / "css" / "app.css"
DOKUMEN_UI = ROOT / "docs" / "desain-ui.md"

TINGKAT = ("bahaya", "waspada", "aman")
# Ikon yang dipilih templat lewat variabel (tidak terlihat oleh regex literal).
IKON_DINAMIS = {"perisai-x", "perisai-tanda-seru", "perisai-centang"}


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
    pola = r":root\s*\{(.*?)\}\s*@media \(prefers-color-scheme: dark\)\s*\{\s*:root\s*\{(.*?)\}"
    cocok = re.search(pola, css, re.S)
    assert cocok

    def baca(blok: str) -> dict[str, str]:
        return {k: v.upper() for k, v in re.findall(r"(--[a-z-]+):\s*(#[0-9A-Fa-f]{6})", blok)}

    return baca(cocok.group(1)), baca(cocok.group(2))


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
    dok = _token_dokumen()
    terang, gelap = _token_css()
    for nama, (t, g) in dok.items():
        assert terang[nama] == t, nama
        assert gelap[nama] == g, nama


@pytest.mark.parametrize("mode", ["terang", "gelap"])
@pytest.mark.parametrize(("depan", "belakang"), PASANGAN)
def test_kontras_pasangan_warna_minimal_4_5(mode, depan, belakang):
    terang, gelap = _token_css()
    warna = terang if mode == "terang" else gelap
    assert rasio_kontras(warna[depan], warna[belakang]) >= 4.5, (mode, depan, belakang)
