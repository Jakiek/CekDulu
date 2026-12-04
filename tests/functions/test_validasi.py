"""Validasi event dan penyimpanan (`event_ingest`): serangan dan kasus tepi."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta, timezone

import pytest

from functions import logika
from functions.logika import EventTidakValid, tangani_ingest, validasi_event
from tests.functions.wadah_palsu import WadahPalsu

SEKARANG = datetime(2026, 12, 4, 9, 30, 15, tzinfo=UTC)


def event_sah(**ubah) -> dict:
    dasar = {
        "jenis": "pesan",
        "tingkat": "bahaya",
        "label": "penipuan",
        "domain": "hadiah-gratis.xyz",
        "ada_apk": True,
        "latensi_ms": 840,
    }
    return {**dasar, **ubah}


def badan(data) -> bytes:
    return json.dumps(data).encode()


def test_event_sah_diterima_apa_adanya():
    assert validasi_event(badan(event_sah())) == event_sah()


def test_label_dan_domain_boleh_null():
    hasil = validasi_event(badan(event_sah(label=None, domain=None, tingkat="aman")))
    assert hasil["label"] is None and hasil["domain"] is None


@pytest.mark.parametrize("jenis", ["pesan", "qr"])
@pytest.mark.parametrize("tingkat", ["aman", "waspada", "bahaya"])
@pytest.mark.parametrize("label", ["normal", "penipuan", "promo", None])
def test_semua_nilai_enum_sah(jenis, tingkat, label):
    assert validasi_event(badan(event_sah(jenis=jenis, tingkat=tingkat, label=label)))


@pytest.mark.parametrize(
    "ubah",
    [
        {"jenis": "tautan"},
        {"jenis": "PESAN"},
        {"jenis": None},
        {"jenis": 1},
        {"jenis": ["pesan"]},
        {"jenis": {"a": "pesan"}},
        {"tingkat": "Bahaya"},
        {"tingkat": "aman_sementara"},
        {"tingkat": None},
        {"tingkat": ["aman"]},
        {"tingkat": {"a": 1}},
        {"label": "spam"},
        {"label": ""},
        {"label": ["normal"]},
        {"label": {"a": "normal"}},
        {"label": 5},
        {"ada_apk": 1},
        {"ada_apk": "true"},
        {"ada_apk": None},
        {"latensi_ms": True},
        {"latensi_ms": -1},
        {"latensi_ms": 600_001},
        {"latensi_ms": 12.5},
        {"latensi_ms": 5.0},
        {"latensi_ms": "840"},
        {"latensi_ms": None},
        {"latensi_ms": 10**30},
    ],
)
def test_nilai_salah_ditolak(ubah):
    with pytest.raises(EventTidakValid):
        validasi_event(badan(event_sah(**ubah)))


def test_batas_latensi_tepat_diterima():
    assert validasi_event(badan(event_sah(latensi_ms=0)))["latensi_ms"] == 0
    assert validasi_event(badan(event_sah(latensi_ms=600_000)))["latensi_ms"] == 600_000


@pytest.mark.parametrize(
    "domain",
    [
        "Contoh.com",  # huruf besar
        "contoh",  # tanpa titik
        "contoh .com",
        "contoh.com/path",
        "https://contoh.com",
        "contoh.com:8080",
        "user@contoh.com",
        "contoh.com?x=1",
        "a..b.com",
        ".contoh.com",
        "contoh.com.",
        "-contoh.com",
        "contoh-.com",
        "contoh_x.com",
        "müller.de",
        "contoh.com\n",
        "<script>.com",
        "",
        " ",
        123,
        ["contoh.com"],
        {"a": "b.com"},
    ],
)
def test_domain_aneh_ditolak(domain):
    with pytest.raises(EventTidakValid):
        validasi_event(badan(event_sah(domain=domain)))


def test_domain_253_karakter_diterima_dan_254_ditolak():
    sah = ".".join(["a" * 63] * 3 + ["a" * 61])
    assert len(sah) == 253
    assert validasi_event(badan(event_sah(domain=sah)))["domain"] == sah
    terlalu_panjang = ".".join(["a" * 63] * 3 + ["a" * 62])
    assert len(terlalu_panjang) == 254
    with pytest.raises(EventTidakValid):
        validasi_event(badan(event_sah(domain=terlalu_panjang)))


def test_domain_punycode_diterima():
    hasil = validasi_event(badan(event_sah(domain="xn--bcher-kva.example")))
    assert hasil["domain"] == "xn--bcher-kva.example"


@pytest.mark.parametrize("tambahan", ["teks", "url", "ip", "id", "tanggal", "waktu", "_ts", "x"])
def test_field_asing_ditolak(tambahan):
    with pytest.raises(EventTidakValid):
        validasi_event(badan({**event_sah(), tambahan: "isi"}))


def test_teks_pesan_tidak_bisa_diselundupkan():
    with pytest.raises(EventTidakValid):
        validasi_event(badan({**event_sah(), "teks": "Selamat Anda menang, klik tautan ini"}))


@pytest.mark.parametrize("hilang", sorted(logika.FIELD_EVENT))
def test_field_kurang_ditolak(hilang):
    data = event_sah()
    del data[hilang]
    with pytest.raises(EventTidakValid):
        validasi_event(badan(data))


@pytest.mark.parametrize(
    "mentah",
    [b"", b"bukan json", b"[]", b"null", b"123", b'"teks"', b"true", b"{", b"\xff\xfe", b"{}"],
)
def test_body_bukan_objek_json_ditolak(mentah):
    with pytest.raises(EventTidakValid):
        validasi_event(mentah)


def test_json_bersarang_dalam_ditolak_tanpa_crash():
    with pytest.raises(EventTidakValid):
        validasi_event(b"[" * 2000)


def test_body_di_atas_2_kb_ditolak_meski_isinya_sah():
    sah = badan(event_sah())
    assert len(sah) < logika.BATAS_BODY_BYTE
    tepat = sah + b" " * (logika.BATAS_BODY_BYTE - len(sah))
    assert len(tepat) == 2048
    assert validasi_event(tepat) == event_sah()
    with pytest.raises(EventTidakValid, match="terlalu besar"):
        validasi_event(tepat + b" ")


def test_body_besar_sekali_ditolak_sebelum_diurai(monkeypatch):
    def jangan_dipanggil(*_a, **_k):  # pragma: no cover
        raise AssertionError("JSON tidak boleh diurai untuk body besar")

    monkeypatch.setattr(logika.json, "loads", jangan_dipanggil)
    with pytest.raises(EventTidakValid):
        validasi_event(b"x" * 100_000)


# ------------------------------------------------------------------ tangani_ingest


def test_ingest_sah_menyimpan_dokumen_dengan_id_tanggal_waktu_dari_server():
    wadah = WadahPalsu()
    tetap = uuid.UUID("12345678-1234-4234-8234-123456789abc")
    status, isi = tangani_ingest(badan(event_sah()), wadah, lambda: SEKARANG, lambda: tetap)
    assert status == 201 and isi == {"status": "ok"}
    (dokumen,) = wadah.dokumen
    assert dokumen["id"] == str(tetap)
    assert dokumen["tanggal"] == "2026-12-04"
    assert dokumen["waktu"] == "2026-12-04T09:30:15Z"
    for kunci, nilai in event_sah().items():
        assert dokumen[kunci] == nilai
    # Hanya field yang dikenal (plus field sistem Cosmos dari wadah palsu).
    assert {k for k in dokumen if not k.startswith("_")} == {
        "id",
        "tanggal",
        "waktu",
        *logika.FIELD_EVENT,
    }


def test_id_default_adalah_uuid4_dan_unik():
    wadah = WadahPalsu()
    for _ in range(3):
        tangani_ingest(badan(event_sah()), wadah, lambda: SEKARANG)
    ids = [d["id"] for d in wadah.dokumen]
    assert len(set(ids)) == 3
    assert all(uuid.UUID(i).version == 4 for i in ids)


@pytest.mark.parametrize("kunci", ["tanggal", "id", "waktu"])
def test_klien_tidak_bisa_menentukan_tanggal_id_atau_waktu(kunci):
    wadah = WadahPalsu()
    status, isi = tangani_ingest(
        badan({**event_sah(), kunci: "2020-01-01"}), wadah, lambda: SEKARANG
    )
    assert status == 400 and "galat" in isi
    assert wadah.dokumen == []


def test_tanggal_memakai_utc_walau_jam_server_zona_lain():
    wib = timezone(timedelta(hours=7))
    jam = datetime(2026, 12, 5, 5, 0, tzinfo=wib)  # 22:00 UTC tanggal 4
    wadah = WadahPalsu()
    tangani_ingest(badan(event_sah()), wadah, lambda: jam)
    assert wadah.dokumen[0]["tanggal"] == "2026-12-04"
    assert wadah.dokumen[0]["waktu"] == "2026-12-04T22:00:00Z"


def test_ingest_tidak_sah_tidak_menulis_apa_pun():
    wadah = WadahPalsu()
    for mentah in (b"", b"[]", badan(event_sah(tingkat="x")), b"x" * 3000):
        status, isi = tangani_ingest(mentah, wadah, lambda: SEKARANG)
        assert status == 400 and set(isi) == {"galat"}
    assert wadah.dokumen == []


def test_pesan_galat_tidak_memantulkan_nilai_klien():
    rahasia = "RAHASIA-KLIEN-991"
    status, isi = tangani_ingest(badan(event_sah(label=rahasia)), WadahPalsu(), lambda: SEKARANG)
    assert status == 400 and rahasia not in json.dumps(isi)
    status, isi = tangani_ingest(badan({**event_sah(), rahasia: 1}), WadahPalsu(), lambda: SEKARANG)
    assert status == 400 and rahasia not in json.dumps(isi)
