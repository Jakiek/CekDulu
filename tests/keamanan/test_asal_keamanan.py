"""`asal_sama`: satu implementasi untuk laporan, riwayat, dan Admin. Tanpa DB dan jaringan."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.routes import admin, asal, laporan, riwayat


def _req(**header: str):
    return SimpleNamespace(headers={k.replace("_", "-"): v for k, v in header.items()})


@pytest.fixture(autouse=True)
def _tanpa_env(monkeypatch):
    monkeypatch.delenv("BASE_URL_PUBLIK", raising=False)


def test_satu_implementasi_dipakai_semua_jalur():
    assert admin.asal_sama is asal.asal_sama
    assert riwayat.asal_sama is asal.asal_sama
    assert laporan.asal_sama is asal.asal_sama


@pytest.mark.parametrize(
    "nilai",
    [
        "http://[",  # urlsplit: ValueError "Invalid IPv6 URL"
        "http://[::1",
        "//[",
        "[",
        "http://℀.example",  # NFKC mengubahnya menjadi "a/c": ValueError
        "",
        "null",
    ],
)
@pytest.mark.parametrize("nama", ["origin", "referer"])
def test_header_cacat_ditolak_tanpa_melempar(nama, nilai):
    assert asal.asal_sama(_req(host="uji", **{nama: nilai})) is False


def test_origin_sah_dengan_referer_cacat_atau_asing_tetap_ditolak():
    assert not asal.asal_sama(_req(host="uji", origin="http://uji", referer="http://["))
    assert not asal.asal_sama(
        _req(host="uji", origin="http://uji", referer="http://jahat.example/")
    )
    assert not asal.asal_sama(
        _req(host="uji", origin="http://jahat.example", referer="http://uji/")
    )


def test_origin_dan_referer_sah_atau_tanpa_header_diterima():
    assert asal.asal_sama(_req(host="uji"))
    assert asal.asal_sama(_req(host="uji", origin="http://UJI", referer="http://uji/x?y=1"))
    assert asal.asal_sama(_req(host="uji:8000", origin="http://uji:8000"))


def test_host_cacat_tidak_membuat_semua_asal_sah():
    # Host tak terbaca: himpunan host sah kosong, jadi header apa pun ditolak.
    assert not asal.asal_sama(_req(host="[", origin="http://["))
    assert not asal.asal_sama(_req(host="", origin="http://uji"))
    assert asal.asal_sama(_req(host="[")) is True  # tanpa Origin/Referer tetap diterima


@pytest.mark.parametrize("publik", ["http://[", "http://[::1", "[", "℀", "not a url", ""])
def test_base_url_publik_cacat_dianggap_tidak_ada(monkeypatch, publik):
    monkeypatch.setenv("BASE_URL_PUBLIK", publik)
    assert asal.asal_sama(_req(host="uji", origin="http://uji"))
    assert not asal.asal_sama(_req(host="uji", origin="http://jahat.example"))
    assert not asal.asal_sama(_req(host="uji", origin="http://["))


def test_base_url_publik_sah_menambah_host(monkeypatch):
    monkeypatch.setenv("BASE_URL_PUBLIK", "https://cekdulu.example")
    assert asal.asal_sama(_req(host="10.0.0.4:8000", origin="https://cekdulu.example"))
    assert not asal.asal_sama(_req(host="10.0.0.4:8000", origin="https://lain.example"))
