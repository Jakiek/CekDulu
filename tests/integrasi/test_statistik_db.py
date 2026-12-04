"""Event statistik dari /cek dengan PostgreSQL sungguhan; Function diganti klien palsu."""

from __future__ import annotations

import json

import httpx
import pytest

from app.services import statistik as modul
from tests.unit.test_pemeriksaan import hasil_url

RAHASIA = "RAHASIA-PENGGUNA-5530"
URL = "https://fn-cekdulu.azurewebsites.net/api/event"


@pytest.fixture(autouse=True)
def bersih_env(monkeypatch):
    for nama in (modul.ENV_URL_EVENT, modul.ENV_URL_BACA, modul.ENV_KUNCI):
        monkeypatch.delenv(nama, raising=False)
    modul.kosongkan_cache()
    yield
    modul.kosongkan_cache()


def _klien_palsu(monkeypatch, handler) -> list[httpx.Request]:
    terlihat: list[httpx.Request] = []

    def tangani(request: httpx.Request) -> httpx.Response:
        terlihat.append(request)
        return handler(request)

    klien = httpx.AsyncClient(transport=httpx.MockTransport(tangani))

    async def tutup() -> None:
        return None

    monkeypatch.setattr(klien, "aclose", tutup)
    monkeypatch.setattr(modul, "buat_klien", lambda *a, **k: klien)
    return terlihat


async def test_cek_mengirim_event_anonim_setelah_hasil_tersimpan(
    klien, hasil_analisis, monkeypatch, fabrik
):
    monkeypatch.setenv(modul.ENV_URL_EVENT, URL)
    monkeypatch.setenv(modul.ENV_KUNCI, "kunci-uji")
    hasil_analisis.append(hasil_url("https://promo.hadiah-xyz.top/rahasia?t=1", apk=True))
    terlihat = _klien_palsu(monkeypatch, lambda r: httpx.Response(201))
    r = await klien.post(
        "/cek", data={"teks": f"Menang hadiah {RAHASIA} https://promo.hadiah-xyz.top"}
    )
    assert r.status_code == 200 and "Bahaya" in r.text
    (req,) = terlihat
    isi = json.loads(req.content)
    assert isi["jenis"] == "pesan" and isi["tingkat"] == "bahaya" and isi["ada_apk"] is True
    assert isi["domain"] == "hadiah-xyz.top"
    assert RAHASIA not in req.content.decode() and "rahasia" not in req.content.decode()


async def test_cek_tetap_berhasil_saat_function_mati(klien, hasil_analisis, monkeypatch):
    monkeypatch.setenv(modul.ENV_URL_EVENT, URL)

    def putus(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("mati")

    terlihat = _klien_palsu(monkeypatch, putus)
    r = await klien.post("/cek", data={"teks": "Halo, besok rapat jam 9"})
    assert r.status_code == 200
    assert len(terlihat) == 1


async def test_cek_tanpa_env_tidak_mengirim_apa_pun(klien, monkeypatch):
    terlihat = _klien_palsu(monkeypatch, lambda r: httpx.Response(201))
    assert (await klien.post("/cek", data={"teks": "Halo"})).status_code == 200
    assert terlihat == []


async def test_statistik_dari_function_lewat_aplikasi_penuh(klien, monkeypatch):
    monkeypatch.setenv(modul.ENV_URL_BACA, "https://fn-cekdulu.azurewebsites.net/api/statistik")
    _klien_palsu(monkeypatch, lambda r: httpx.Response(200, json=[]))
    r = await klien.get("/statistik")
    assert r.status_code == 200 and "Belum ada data" in r.text
    modul.kosongkan_cache()
    _klien_palsu(monkeypatch, lambda r: httpx.Response(500))
    r = await klien.get("/statistik")
    assert r.status_code == 200 and "Statistik sedang tidak tersedia" in r.text
