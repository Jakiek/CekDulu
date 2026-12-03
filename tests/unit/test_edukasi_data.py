"""Berkas `app/data/edukasi.json`, pembaca isi artikel, dan penilaian asal request Riwayat."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.routes.edukasi import baca_isi
from app.routes.riwayat import PESAN_TIDAK_TERSEDIA, asal_sama
from app.tugas.isi_edukasi import DataEdukasiTidakValid, muat_artikel, validasi_artikel

ROOT = Path(__file__).resolve().parents[2]
DATASET = (ROOT / "docs" / "riset" / "dataset.md").read_text(encoding="utf-8")
MODUS_WAJIB = {"apk", "qris", "lowongan", "investasi", "judol", "hadiah"}
# Sengaja tanpa sumber: tidak ada baris riset yang khusus membahasnya (ditulis dari pola umum).
TANPA_SUMBER = {"hadiah"}


def test_enam_artikel_dengan_modus_yang_diharapkan():
    artikel = muat_artikel()
    assert {a["modus"] for a in artikel} == MODUS_WAJIB
    assert all(a["diterbitkan"] for a in artikel)


def test_setiap_artikel_punya_isi_lengkap_dan_sumber():
    for a in muat_artikel():
        isi = a["isi"]
        assert isi["ringkasan"] and isi["ciri"] and isi["yang_harus_dilakukan"], a["modus"]
        if a["modus"] in TANPA_SUMBER:
            assert isi["sumber"] == []
        else:
            assert len(isi["sumber"]) >= 1, a["modus"]


def test_semua_url_sumber_ada_di_riset_dataset():
    for a in muat_artikel():
        for s in a["isi"]["sumber"]:
            assert s["url"].startswith("https://")
            assert s["url"] in DATASET, f"{a['modus']}: {s['url']} tidak ada di dataset.md"
            assert s["nama"].strip()


def test_tidak_ada_html_mentah_di_berkas():
    for a in muat_artikel():
        semua = [a["isi"]["ringkasan"], *a["isi"]["ciri"], *a["isi"]["yang_harus_dilakukan"]]
        assert all("<" not in t and ">" not in t for t in semua), a["modus"]


@pytest.mark.parametrize(
    "rusak",
    [
        "bukan objek",
        {"modus": "", "judul": "J", "isi": {}},
        {"modus": "m", "judul": "J", "isi": {"ringkasan": "r"}},
        {
            "modus": "m",
            "judul": "J",
            "isi": {
                "ringkasan": "r",
                "ciri": ["c"],
                "yang_harus_dilakukan": ["y"],
                "sumber": [{"nama": "n", "url": "javascript:alert(1)"}],
            },
        },
    ],
)
def test_validasi_menolak_bentuk_salah(rusak):
    with pytest.raises(DataEdukasiTidakValid):
        validasi_artikel(rusak)


def test_baca_isi_menolak_skema_berbahaya_dan_bentuk_aneh():
    isi = baca_isi(
        json.dumps(
            {
                "ringkasan": "r",
                "ciri": ["a", 5, None],
                "yang_harus_dilakukan": "bukan daftar",
                "sumber": [
                    {"nama": "ok", "url": "https://contoh.id/a"},
                    {"nama": "jahat", "url": "javascript:alert(1)"},
                    {"nama": "http", "url": "http://contoh.id/a"},
                    "bukan objek",
                ],
            }
        )
    )
    assert isi.ciri == ["a"] and isi.yang_harus_dilakukan == []
    assert [s["nama"] for s in isi.sumber] == ["ok"]
    for tidak_valid in ("bukan json", "[]", "null", ""):
        kosong = baca_isi(tidak_valid)
        assert kosong.ringkasan == "" and kosong.ciri == [] and kosong.sumber == []


def _req(**header):
    return SimpleNamespace(headers={k.replace("_", "-"): v for k, v in header.items()})


def test_asal_sama_tanpa_header_atau_dari_host_sendiri():
    assert asal_sama(_req(host="uji"))
    assert asal_sama(_req(host="uji", origin="http://uji"))
    assert asal_sama(_req(host="uji", referer="http://uji/riwayat/hapus"))


def test_asal_sama_menolak_asing_null_dan_campuran(monkeypatch):
    monkeypatch.delenv("BASE_URL_PUBLIK", raising=False)
    assert not asal_sama(_req(host="uji", origin="http://jahat.example"))
    assert not asal_sama(_req(host="uji", origin="null"))
    assert not asal_sama(_req(host="uji", referer="https://jahat.example/x"))
    assert not asal_sama(_req(host="uji", origin="http://uji", referer="https://jahat.example/x"))
    assert not asal_sama(_req(host="uji", origin="http://uji.jahat.example"))


def test_asal_sama_menerima_host_publik_dari_env(monkeypatch):
    monkeypatch.setenv("BASE_URL_PUBLIK", "https://cekdulu.example")
    assert asal_sama(_req(host="10.0.0.4:8000", origin="https://cekdulu.example"))
    assert not asal_sama(_req(host="10.0.0.4:8000", origin="https://lain.example"))


def test_pesan_hasil_tidak_tersedia_konstan():
    assert PESAN_TIDAK_TERSEDIA == "Hasil tidak tersedia"
