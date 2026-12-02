from __future__ import annotations

import pytest

from app.services.analisis_tautan import AMBANG_BAHAYA, HasilAnalisisUrl
from app.services.apk import PESAN_APK
from app.services.fitur_url import ambil_fitur
from app.services.info_jaringan import InfoDns
from app.services.putusan import (
    CATATAN_MODEL_MATI,
    CATATAN_PROMO,
    DISCLAIMER,
    SARAN,
    HasilTeks,
    putuskan,
)
from app.services.rantai import HasilRantai


def url(
    skor: float = 0.0,
    tingkat: str = "aman_sementara",
    apk: bool = False,
    alasan: list[str] | None = None,
    alamat: str = "https://contoh.co.id/a",
) -> HasilAnalisisUrl:
    return HasilAnalisisUrl(
        url=alamat,
        fitur=ambil_fitur(alamat),
        rantai=HasilRantai(url_awal=alamat, url_akhir=alamat),
        dns=InfoDns(ada=True, a=["93.184.216.34"]),
        tls=None,
        umur=None,
        apk=apk,
        alasan_apk=[],
        skor=skor,
        tingkat=tingkat,  # type: ignore[arg-type]
        alasan=alasan or [],
    )


def teks(label: str, p: float, pemicu: list[str] | None = None) -> HasilTeks:
    if label == "penipuan":
        prob = {"normal": 1 - p, "penipuan": p, "promo": 0.0}
    else:
        prob = {"normal": 0.0, "penipuan": 0.01, "promo": 0.0}
        prob[label] = p
    return HasilTeks(label=label, probabilitas=prob, pemicu=pemicu or [])  # type: ignore[arg-type]


def test_apk_mengalahkan_teks_normal() -> None:
    hasil = putuskan("halo", teks("normal", 0.99), [url(apk=True, skor=1.0)])
    assert hasil.tingkat == "bahaya"
    assert hasil.skor == 1.0
    assert hasil.alasan[0] == PESAN_APK
    assert hasil.ada_apk
    assert hasil.saran == SARAN["bahaya"]
    assert hasil.disclaimer == DISCLAIMER


def test_teks_penipuan_tanpa_url_bahaya_dengan_pemicu() -> None:
    hasil = putuskan("x", teks("penipuan", 0.9, ["hadiah", "transfer"]), [])
    assert hasil.tingkat == "bahaya"
    assert hasil.label_teks == "penipuan"
    assert hasil.keyakinan_teks == 0.9
    assert hasil.alasan[-1] == "Kata yang memicu: *hadiah*, *transfer*"
    assert "Kata yang memicu" not in hasil.alasan_utama
    assert hasil.catatan == []


def test_teks_normal_url_aman_hasilnya_aman() -> None:
    hasil = putuskan("x", teks("normal", 0.95), [url(0.05)])
    assert hasil.tingkat == "aman"
    assert hasil.judul == "Belum terlihat tanda penipuan"
    assert hasil.domain == ["contoh.co.id"]
    assert any("bukan berarti aman" in c for c in hasil.catatan)
    assert hasil.alasan_utama == hasil.alasan[0]


def test_url_waspada_teks_normal_waspada() -> None:
    hasil = putuskan(
        "x", teks("normal", 0.95), [url(0.4, "waspada", alasan=["Situs tidak memakai HTTPS"])]
    )
    assert hasil.tingkat == "waspada"
    assert hasil.alasan == ["Situs tidak memakai HTTPS"]
    assert hasil.saran == SARAN["waspada"]


def test_teks_menyebut_apk_skor_minimal_bahaya() -> None:
    hasil = putuskan("Buka Undangan.apk", teks("normal", 0.95), [])
    assert hasil.skor == AMBANG_BAHAYA
    assert hasil.tingkat == "bahaya"
    assert hasil.alasan[0] == "Pesan menyebut file aplikasi (.apk)"
    assert not hasil.ada_apk
    # Skor yang sudah lebih tinggi tidak diturunkan.
    assert putuskan("file.apk", teks("penipuan", 0.95), []).skor == 0.95


def test_regresi_pesan_kurir_apk_dinilai_promo_tetap_bahaya() -> None:
    pesan = "Kami dari kurir J&T, paket anda tertahan. Cek foto resi di file Resi_Paket.apk"
    model = HasilTeks("promo", {"promo": 0.79, "normal": 0.11, "penipuan": 0.10}, ["paket"])
    hasil = putuskan(pesan, model, [])
    assert hasil.tingkat == "bahaya"
    assert hasil.skor >= AMBANG_BAHAYA
    assert hasil.alasan[0] == "Pesan menyebut file aplikasi (.apk)"
    assert hasil.alasan_utama == "Pesan menyebut file aplikasi (.apk)"
    assert not hasil.ada_apk


def test_teks_apk_tanpa_model_bahaya() -> None:
    hasil = putuskan("Install Resi.apk", None, [])
    assert hasil.tingkat == "bahaya"
    assert hasil.alasan[0] == "Pesan menyebut file aplikasi (.apk)"


def test_apk_di_url_alasan_pertama_pesan_apk() -> None:
    hasil = putuskan("unduh Resi.apk", teks("normal", 0.9), [url(apk=True, skor=1.0)])
    assert hasil.alasan[0] == PESAN_APK
    assert hasil.alasan[1] == "Pesan menyebut file aplikasi (.apk)"
    assert hasil.ada_apk


def test_promo_menyebut_apk_bahaya_tanpa_kata_pemicu() -> None:
    hasil = putuskan("Buka Resi_Paket.apk", teks("promo", 0.8, ["paket", "resi"]), [])
    assert hasil.tingkat == "bahaya"
    assert not any(a.startswith("Kata yang memicu") for a in hasil.alasan)


def test_normal_url_berskor_tinggi_tanpa_kata_pemicu() -> None:
    for skor, tingkat in [(0.4, "waspada"), (0.9, "bahaya")]:
        hasil = putuskan(
            "x",
            teks("normal", 0.95, ["halo"]),
            [url(skor, tingkat, alasan=["Situs tidak memakai HTTPS"])],
        )
        assert hasil.tingkat != "aman"
        assert not any(a.startswith("Kata yang memicu") for a in hasil.alasan)


def test_penipuan_dengan_pemicu_tetap_ada_kata_pemicu_bukan_alasan_utama() -> None:
    hasil = putuskan("x", teks("penipuan", 0.9, ["hadiah"]), [url(0.9, "bahaya", alasan=["Baru"])])
    assert any(a.startswith("Kata yang memicu") for a in hasil.alasan)
    assert not hasil.alasan_utama.startswith("Kata yang memicu")


def test_teks_tanpa_apk_tidak_terpengaruh() -> None:
    hasil = putuskan("Paket anda tiba besok", teks("normal", 0.95), [])
    assert hasil.tingkat == "aman"
    assert hasil.skor == pytest.approx(0.01)
    assert "Pesan menyebut file aplikasi (.apk)" not in hasil.alasan


def test_promo_aman_dengan_catatan() -> None:
    hasil = putuskan("diskon", teks("promo", 0.9, ["diskon"]), [])
    assert hasil.tingkat == "aman"
    assert CATATAN_PROMO in hasil.catatan
    assert all("Kata yang memicu" not in a for a in hasil.alasan)
    assert hasil.alasan == ["Tidak ada tanda mencurigakan yang ditemukan"]


def test_model_none_dengan_url_dari_url_saja() -> None:
    hasil = putuskan(
        "x", None, [url(0.7, "bahaya", alasan=["Situs ini baru didaftarkan sekitar 3 hari lalu"])]
    )
    assert hasil.tingkat == "bahaya"
    assert hasil.label_teks is None
    assert hasil.keyakinan_teks is None
    assert CATATAN_MODEL_MATI in hasil.catatan
    assert len(hasil.catatan) == 2


def test_model_none_tanpa_url_aman_dengan_catatan() -> None:
    hasil = putuskan("x", None, [])
    assert hasil.tingkat == "aman"
    assert hasil.catatan == [CATATAN_MODEL_MATI]


def test_alasan_utama_tidak_memuat_teks_pesan() -> None:
    rahasia = "zqxjvk-unik-8841"
    hasil = putuskan(rahasia, teks("normal", 0.9, [rahasia]), [url(0.4, "waspada")])
    assert rahasia not in hasil.alasan_utama
    hasil2 = putuskan(rahasia, teks("penipuan", 0.9, [rahasia]), [])
    assert rahasia not in hasil2.alasan_utama
    assert rahasia in hasil2.alasan[-1]


def test_pemicu_dibatasi_lima() -> None:
    kata = [f"k{i}" for i in range(8)]
    hasil = putuskan("x", teks("penipuan", 0.9, kata), [])
    pemicu = hasil.alasan[-1]
    assert pemicu.count("*") == 10
    assert "*k4*" in pemicu and "*k5*" not in pemicu


def test_domain_unik_dan_alasan_url_tanpa_duplikat() -> None:
    a = url(0.5, "waspada", alasan=["A"])
    b = url(0.4, "waspada", alasan=["A", "B"], alamat="https://contoh.co.id/b")
    hasil = putuskan("x", None, [b, a])
    assert hasil.domain == ["contoh.co.id"]
    assert hasil.alasan == ["A", "B"]
