"""Layanan pemeriksaan: tanpa jaringan (analisis tautan di-monkeypatch) dan tanpa DB."""

from __future__ import annotations

import logging

import pytest

from app.ml.model import Prediksi
from app.models import HasilUrl, Pemeriksaan
from app.services import pemeriksaan as modul
from app.services.analisis_tautan import HasilAnalisisUrl
from app.services.fitur_url import ambil_fitur
from app.services.info_jaringan import InfoDns, InfoTls, InfoUmur
from app.services.pemeriksaan import (
    PANJANG_TEKS_MAKS,
    TeksTidakValid,
    hash_sesi,
    periksa_teks,
    validasi_teks,
)
from app.services.rantai import HasilRantai, Lompatan

RAHASIA = "RAHASIA-PENGGUNA-8812"


class SesiPalsu:
    def __init__(self) -> None:
        self.objek: list[object] = []
        self.jumlah_commit = 0

    def add(self, obj: object) -> None:
        self.objek.append(obj)

    def add_all(self, objek) -> None:
        self.objek.extend(objek)

    async def flush(self) -> None:
        return None

    async def commit(self) -> None:
        self.jumlah_commit += 1


class ModelPalsu:
    def __init__(self, label: str = "penipuan", pemicu: tuple[str, ...] = ("hadiah",)) -> None:
        self.label = label
        self.pemicu = pemicu

    def prediksi(self, teks: str) -> Prediksi:
        proba = {"normal": 0.05, "penipuan": 0.9, "promo": 0.05}
        if self.label != "penipuan":
            proba = {"normal": 0.9, "penipuan": 0.05, "promo": 0.05}
        return Prediksi(self.label, proba[self.label], proba)

    def jelaskan(self, teks: str, k: int = 5) -> list[tuple[str, float]]:
        return [(p, 1.0) for p in self.pemicu][:k]


class ModelRusak:
    def prediksi(self, teks: str):
        raise RuntimeError(f"gagal memproses {teks}")

    def jelaskan(self, teks: str, k: int = 5):
        raise RuntimeError(teks)


def hasil_url(
    alamat: str = "https://contoh.co.id/a?token=rahasia",
    apk: bool = False,
    akhir: str = "https://user:sandi@contoh.co.id/a?token=rahasia#bagian",
):
    return HasilAnalisisUrl(
        url=alamat,
        fitur=ambil_fitur(alamat),
        rantai=HasilRantai(
            url_awal=alamat,
            url_akhir=akhir,
            lompatan=[Lompatan(alamat, 301, None), Lompatan(alamat, 200, None)],
            header_akhir={"Content-Type": "text/html; charset=utf-8"},
        ),
        dns=InfoDns(ada=True, a=["93.184.216.34"]),
        tls=InfoTls(valid=True, penerbit="Contoh CA"),
        umur=InfoUmur(hari=400),
        apk=apk,
        alasan_apk=[],
        skor=1.0 if apk else 0.0,
        tingkat="bahaya" if apk else "aman_sementara",
        alasan=["alasan uji"],
    )


@pytest.fixture
def tanpa_jaringan(monkeypatch):
    daftar: list[HasilAnalisisUrl] = []

    async def palsu(teks: str, *a, **k):
        return list(daftar)

    monkeypatch.setattr(modul, "analisis_pesan_tautan", palsu)
    return daftar


def semua_nilai_teks(sesi: SesiPalsu) -> str:
    potongan: list[str] = []
    for obj in sesi.objek:
        kolom = obj.__table__.columns.keys()  # type: ignore[attr-defined]
        potongan.extend(repr(getattr(obj, k)) for k in kolom)
    return " ".join(potongan)


async def test_model_ada_menghasilkan_putusan_dan_menyimpan(tanpa_jaringan):
    sesi = SesiPalsu()
    hasil = await periksa_teks(sesi, f"Selamat menang hadiah {RAHASIA}", ModelPalsu(), "hash1")  # type: ignore[arg-type]
    assert hasil.putusan.tingkat == "bahaya"
    assert hasil.putusan.label_teks == "penipuan"
    assert any("hadiah" in a for a in hasil.putusan.alasan)
    assert sesi.jumlah_commit == 1
    baris = [o for o in sesi.objek if isinstance(o, Pemeriksaan)]
    assert len(baris) == 1
    p = baris[0]
    assert (p.jenis, p.label, p.sesi_hash, p.jumlah_url, p.ada_apk) == (
        "pesan",
        "penipuan",
        "hash1",
        0,
        False,
    )
    assert p.ringkasan is not None and p.ringkasan["tingkat"] == "bahaya"
    assert hasil.pemeriksaan_id == p.id


async def test_teks_pesan_tidak_tersimpan_di_kolom_mana_pun(tanpa_jaringan):
    tanpa_jaringan.append(hasil_url("https://contoh.co.id/a?token=rahasia"))
    sesi = SesiPalsu()
    teks = f"Transfer ke {RAHASIA} lewat https://contoh.co.id/a?token=rahasia sekarang"
    await periksa_teks(sesi, teks, ModelPalsu(pemicu=("transfer",)), None)  # type: ignore[arg-type]
    isi = semua_nilai_teks(sesi)
    assert RAHASIA not in isi
    assert teks not in isi
    # Query string, fragmen, dan userinfo URL juga tidak ikut tersimpan.
    assert "rahasia" not in isi.replace("RAHASIA", "")
    assert "sandi" not in isi
    baris = [o for o in sesi.objek if isinstance(o, HasilUrl)]
    assert len(baris) == 1
    assert baris[0].url_akhir == "https://contoh.co.id/a"
    assert baris[0].jumlah_redirect == 1
    assert baris[0].content_type_akhir == "text/html"
    assert (baris[0].tls_valid, baris[0].tls_issuer, baris[0].umur_domain_hari) == (
        True,
        "Contoh CA",
        400,
    )


async def test_model_none_tetap_menghasilkan_putusan(tanpa_jaringan):
    tanpa_jaringan.append(hasil_url(apk=True))
    sesi = SesiPalsu()
    hasil = await periksa_teks(sesi, "https://contoh.co.id/a", None, "h")
    assert hasil.putusan.tingkat == "bahaya"
    assert hasil.jenis == "tautan"
    p = next(o for o in sesi.objek if isinstance(o, Pemeriksaan))
    assert p.label is None and p.jenis == "tautan" and p.ada_apk is True


async def test_model_none_tanpa_tautan_aman_dengan_catatan(tanpa_jaringan):
    hasil = await periksa_teks(SesiPalsu(), "Besok rapat jam 9", None, None)  # type: ignore[arg-type]
    assert hasil.putusan.tingkat == "aman"
    assert hasil.putusan.label_teks is None
    assert hasil.putusan.catatan


async def test_galat_model_dicatat_tanpa_isi_teks_lalu_dianggap_none(tanpa_jaringan, caplog):
    caplog.set_level(logging.DEBUG)
    hasil = await periksa_teks(SesiPalsu(), f"pesan {RAHASIA}", ModelRusak(), None)  # type: ignore[arg-type]
    assert hasil.putusan.label_teks is None
    assert "RuntimeError" in caplog.text
    assert RAHASIA not in caplog.text


@pytest.mark.parametrize("teks", ["", "   \n\t ", "\x00\x00"])
async def test_teks_kosong_ditolak(tanpa_jaringan, teks):
    sesi = SesiPalsu()
    with pytest.raises(TeksTidakValid):
        await periksa_teks(sesi, teks, None, None)  # type: ignore[arg-type]
    assert sesi.objek == [] and sesi.jumlah_commit == 0


async def test_batas_panjang_5000():
    assert validasi_teks("a" * PANJANG_TEKS_MAKS) == "a" * PANJANG_TEKS_MAKS
    with pytest.raises(TeksTidakValid):
        validasi_teks("a" * (PANJANG_TEKS_MAKS + 1))
    assert PANJANG_TEKS_MAKS == 5000


def test_hash_sesi_sha256():
    h = hash_sesi("abc")
    assert len(h) == 64 and h != "abc"
    assert h == hash_sesi("abc")


@pytest.mark.parametrize(
    ("akhir", "terlarang", "diharapkan"),
    [
        ("https://wa.me/6281234567890", "6281234567890", "https://wa.me/[nomor HP]"),
        (
            "https://situs.co.id/halo dunia/6281234567890",
            "6281234567890",
            "https://situs.co.id/halo%20dunia/[nomor HP]",
        ),
        ("https://situs.co.id/u/budi@mail.com", "budi@mail.com", "https://situs.co.id/u/[email]"),
        ("https://situs.co.id/u/budi%40mail.com", "budi", "https://situs.co.id/u/[email]"),
        ("https://bank.co.id/rekening/1234567890123", "1234567890123", None),
        ("https://bank.co.id/r/1234-5678-9012", "5678", None),
        ("https://bank.co.id/r/1234 5678 9012?x=1#y", "5678", None),
    ],
)
async def test_path_url_disaring_dari_data_pribadi(tanpa_jaringan, akhir, terlarang, diharapkan):
    tanpa_jaringan.append(hasil_url(akhir, akhir=akhir))
    sesi = SesiPalsu()
    await periksa_teks(sesi, akhir, None, None)  # type: ignore[arg-type]
    (baris,) = [o for o in sesi.objek if isinstance(o, HasilUrl)]
    assert terlarang not in baris.url_akhir
    assert "?" not in baris.url_akhir and "#" not in baris.url_akhir
    if diharapkan:
        assert baris.url_akhir == diharapkan
    assert terlarang not in semua_nilai_teks(sesi).replace(akhir, "")


@pytest.mark.parametrize(
    ("teks", "harapan"),
    [
        ("https://contoh.co.id/a", True),
        ("https://contoh.co.id/a https://contoh.id/b", True),
        ("https://contoh.co.id/a 081234567890", True),
        ("https://contoh.co.id/a Rp50.000", True),
        ("Selamat menang https://contoh.co.id/a", False),
        ("https://contoh.co.id/a klik", False),
        ("081234567890", False),  # tanpa tautan: model tetap dipakai
        ("Besok rapat jam 9", False),
    ],
)
def test_hanya_tautan(teks, harapan):
    from app.services.pemeriksaan import _hanya_tautan

    assert _hanya_tautan(teks) is harapan


async def test_url_lebar_penuh_tanpa_hasil_analisis_tetap_dinilai_model(tanpa_jaringan):
    sesi = SesiPalsu()
    hasil = await periksa_teks(
        sesi,  # type: ignore[arg-type]
        "\uff48\uff54\uff54\uff50://evil.example/login",
        ModelPalsu(),  # type: ignore[arg-type]
        None,
    )
    assert hasil.putusan.label_teks == "penipuan"
    assert "Isinya hanya tautan, jadi dinilai dari pemeriksaan tautan." not in hasil.putusan.catatan
