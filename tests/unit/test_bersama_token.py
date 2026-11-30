"""Token bagikan, hash, penyamaran domain, dan ringkasan (rancangan §7). Tanpa DB."""

import json
import re
from datetime import datetime

import pytest

from app.services import bersama
from app.services.bersama import (
    KUNCI_RINGKASAN,
    PANJANG_ALASAN_MAKS,
    _saring_teks,
    buat_token,
    hash_token,
    samarkan_domain,
    susun_ringkasan,
)
from app.services.putusan import DISCLAIMER, JUDUL, SARAN, HasilTeks, Putusan, putuskan


def test_token_unik_dalam_1000_panggilan():
    assert len({buat_token() for _ in range(1000)}) == 1000


def test_token_urlsafe_dan_panjang_wajar():
    for _ in range(200):
        token = buat_token()
        assert re.fullmatch(r"[A-Za-z0-9_-]+", token)
        # 16 byte -> 22 karakter base64 urlsafe tanpa padding (128 bit).
        assert len(token) == 22
        assert len(token) == bersama.PANJANG_TOKEN


def test_hash_64_hex_dan_deterministik():
    token = buat_token()
    h = hash_token(token)
    assert re.fullmatch(r"[0-9a-f]{64}", h)
    assert h == hash_token(token)
    assert h != hash_token(token + "a")
    assert token not in h


def test_hash_cocok_sha256_baku():
    # Vektor uji SHA-256 standar untuk "abc".
    assert hash_token("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


@pytest.mark.parametrize(
    ("masukan", "keluaran"),
    [
        ("hadiah-bri.xyz", "ha********.xyz"),
        ("bit.ly", "bi*.ly"),
        ("bri.co.id", "br*.co.id"),
        ("login.klikbca.co.id", "kl*****.co.id"),
        ("https://www.Hadiah-BRI.xyz/klaim?x=1", "ha********.xyz"),
        ("hadiah-bri.xyz:8080", "ha********.xyz"),
        ("a.id", "*.id"),
        ("ab.id", "a*.id"),
        ("abc.id", "ab*.id"),
        ("xn--80ak6aa92e.com", "xn************.com"),
        ("bücher.de", "bü****.de"),
        ("hadiah-bri.xyz.", "ha********.xyz"),
        ("192.168.1.5", "192.168.1.*"),
        ("http://8.8.8.8/x", "8.8.8.*"),
        ("[2001:db8::1]", "2001:0db8:0000:0000:0000:0000:0000:*"),
        ("2001:db8::1", "2001:0db8:0000:0000:0000:0000:0000:*"),
        ("localhost", "lo*******"),
        # akhiran tidak dikenal: seluruh host disamarkan, domain asli tidak tampil utuh
        ("login.evil.zzzz", "lo***.****.zzzz"),
        ("evil.zzzz", "ev**.zzzz"),
        ("https://login.evil.zzzz/x", "lo***.****.zzzz"),
        # IPv4-mapped IPv6 diperlakukan sebagai IPv4
        ("::ffff:192.168.1.5", "192.168.1.*"),
        ("[::ffff:8.8.8.8]", "8.8.8.*"),
        ("http://[::ffff:8.8.8.8]/x", "8.8.8.*"),
        # spasi dan karakter format Unicode dibuang
        ("hadiah bri.xyz", "ha*******.xyz"),  # spasi dibuang dulu
        ("hadiah​-bri.xyz", "ha********.xyz"),
        ("‮hadiah-bri.xyz‬", "ha********.xyz"),
        ("hadiah-bri.xyz⁦⁩", "ha********.xyz"),
        ("﻿bit.ly", "bi*.ly"),
        ("192.168.1.​5", "192.168.1.*"),
        ("", ""),
        ("http://[::1", ""),
        ("http:///x", ""),
        ("   ", ""),
        ("​‏", ""),
    ],
)
def test_samarkan_domain(masukan, keluaran):
    assert samarkan_domain(masukan) == keluaran


@pytest.mark.parametrize(
    "masukan", ["hadiah-bri.xyz", "bri.co.id", "a.id", "xn--80ak6aa92e.com", "login.evil.zzzz"]
)
def test_samarkan_domain_selalu_ada_bintang_dan_tidak_bisa_diklik(masukan):
    hasil = samarkan_domain(masukan)
    assert "*" in hasil
    assert hasil != masukan
    assert "://" not in hasil


def test_samarkan_domain_akhiran_tak_dikenal_tidak_menampilkan_domain_utuh():
    hasil = samarkan_domain("login.evil.zzzz")
    assert "evil" not in hasil
    assert "evil.zzzz" not in hasil


def _putusan(**kw) -> Putusan:
    args = {
        "tingkat": "bahaya",
        "judul": JUDUL["bahaya"],
        "skor": 1.0,
        "label_teks": "penipuan",
        "keyakinan_teks": 0.9,
        "alasan": ["Tautan mengunduh aplikasi Android."],
        "alasan_utama": "Tautan mengunduh aplikasi Android.",
        "saran": SARAN["bahaya"],
        "ada_apk": True,
        "domain": ["hadiah-bri.xyz"],
        "disclaimer": DISCLAIMER,
        "catatan": [],
    }
    args.update(kw)
    return Putusan(**args)


def test_ringkasan_bentuk_dan_isi():
    r = susun_ringkasan(_putusan())
    assert set(r) == KUNCI_RINGKASAN
    assert r["tingkat"] == "bahaya"
    assert r["judul"] == JUDUL["bahaya"]  # satu sumber judul: putusan.JUDUL
    assert r["alasan"] == "Tautan mengunduh aplikasi Android."
    assert r["saran"] == SARAN["bahaya"]
    assert r["domain_tersamar"] == ["ha********.xyz"]
    assert r["ada_apk"] is True


PESAN = (
    "Selamat Budi! Hubungi 0812-3456-7890 atau 0812 3456 7890, transfer ke rekening 1234567890 "
    "atas nama budi.santoso@gmail.com lalu klik https://hadiah-bri.xyz/klaim?id=1, "
    "www.bri-promo.top/x, atau bri-hadiah.id/login"
)
BOCOR = [
    "0812-3456-7890",
    "0812",
    "3456",
    "7890",
    "1234567890",
    "budi.santoso",
    "gmail.com",
    "@",
    "hadiah-bri",
    "bri-promo",
    "bri-hadiah",
    "/klaim",
    "http",
    "www.",
    ".top",
]


def test_ringkasan_tidak_memuat_teks_pesan_walau_masuk_ke_alasan():
    # Skenario terburuk: teks pesan sungguhan sampai ke alasan_utama, saran, dan judul.
    putusan = _putusan(alasan_utama=PESAN, saran=PESAN, judul=PESAN)
    r = susun_ringkasan(putusan)
    teks = json.dumps(r, ensure_ascii=False)
    for potongan in BOCOR:
        assert potongan not in teks, potongan
    assert "[tautan]" in teks
    assert "[angka]" in teks
    assert "[email]" in teks
    # Domain hanya muncul tersamar, dari putusan.domain.
    assert r["domain_tersamar"] == ["ha********.xyz"]


def test_ringkasan_dari_putuskan_sungguhan_tidak_memuat_pesan():
    hasil_teks = HasilTeks(
        label="penipuan",
        probabilitas={"normal": 0.05, "penipuan": 0.9, "promo": 0.05},
        pemicu=["transfer", "0812-3456-7890", "hadiah-bri.xyz"],
    )
    putusan = putuskan(PESAN, hasil_teks, [])
    teks = json.dumps(susun_ringkasan(putusan), ensure_ascii=False)
    for potongan in BOCOR:
        assert potongan not in teks, potongan
    assert "Kata yang memicu" not in teks


@pytest.mark.parametrize(
    ("masukan", "keluaran"),
    [
        ("Buka https://hadiah-bri.xyz/klaim sekarang", "Buka [tautan] sekarang"),
        ("Buka http://evil.zzzz/x.", "Buka [tautan]."),
        ("Buka www.evil.zzzz/x", "Buka [tautan]"),
        ("Buka bri-hadiah.id/login,", "Buka [tautan],"),
        ("Buka bit.ly/abc", "Buka [tautan]"),
        ("Unduh pesan.apk sekarang", "Unduh pesan.apk sekarang"),
        ("Buka http://192.168.1.5:8080/a", "Buka [tautan]"),
        ("Hubungi 0812-3456-7890", "Hubungi [angka]"),
        ("Hubungi 0812 3456 7890", "Hubungi [angka]"),
        ("Hubungi 0812.3456.7890", "Hubungi [angka]"),
        ("Hubungi +62 812 3456 7890", "Hubungi +[angka]"),
        ("Rekening 1234567890.", "Rekening [angka]."),
        ("Rekening 12345678", "Rekening [angka]"),
        ("Rekening １２３４５６７８", "Rekening [angka]"),
        ("Kontak a.b+c@mail.co.id ya", "Kontak [email] ya"),
        ("Kontak user@evil.zzzz ya", "Kontak [email] ya"),
        # karakter tak terlihat tidak boleh dipakai menyelundupkan teks
        ("0812​3456​7890", "[angka]"),
        ("http://evil​.com/x", "[tautan]"),
        ("hadiah-bri⁠.xyz", "[tautan]"),
        ("a‮b‬c", "abc"),
        # teks biasa tidak diubah
        ("Isi pesan mirip pola penipuan", "Isi pesan mirip pola penipuan"),
        ("Kode OTP 1234 jangan dibagikan", "Kode OTP 1234 jangan dibagikan"),
        ("Pesan menyebut file aplikasi (.apk)", "Pesan menyebut file aplikasi (.apk)"),
        ("satu\n\n  dua\x00tiga empat", "satu dua tiga empat"),
    ],
)
def test_saring_teks(masukan, keluaran):
    assert _saring_teks(masukan) == keluaran


def test_ringkasan_domain_unik_dan_dibatasi():
    domain = [f"{chr(97 + i) * 4}-situs.xyz" for i in range(9)]
    r = susun_ringkasan(_putusan(domain=["a-b.xyz", "a-b.xyz", *domain]))
    assert len(r["domain_tersamar"]) == bersama.DOMAIN_MAKS
    assert len(set(r["domain_tersamar"])) == len(r["domain_tersamar"])


def test_ringkasan_lewati_domain_tak_terbaca():
    r = susun_ringkasan(_putusan(domain=["", "  ", "hadiah-bri.xyz"]))
    assert r["domain_tersamar"] == ["ha********.xyz"]


def test_ringkasan_dipotong():
    r = susun_ringkasan(_putusan(alasan_utama="x" * 5000, saran="y" * 5000, judul="z" * 5000))
    assert len(r["alasan"]) == PANJANG_ALASAN_MAKS
    assert len(r["saran"]) == bersama.PANJANG_SARAN_MAKS
    assert len(r["judul"]) == PANJANG_ALASAN_MAKS
    assert r["alasan"].endswith("…")
    r = susun_ringkasan(_putusan(alasan_utama="x" * PANJANG_ALASAN_MAKS))
    assert r["alasan"] == "x" * PANJANG_ALASAN_MAKS


def test_ringkasan_tingkat_tak_dikenal_ditolak():
    with pytest.raises(ValueError):
        susun_ringkasan(_putusan(tingkat="<script>"))


def test_ringkasan_ada_apk_selalu_bool():
    assert susun_ringkasan(_putusan(ada_apk=1))["ada_apk"] is True
    aman = _putusan(ada_apk=0, tingkat="aman", judul=JUDUL["aman"])
    assert susun_ringkasan(aman)["ada_apk"] is False


@pytest.mark.parametrize(
    "token",
    [
        "",
        "../",
        "../../etc/passwd",
        "a" * 500,
        "a" * 15,
        "a" * 16,
        "a" * 21,
        "a" * 23,
        "a" * 65,
        "abc def" * 4,
        "a" * 21 + "\n",
        "a" * 22 + "\n",
        "a" * 21 + "%",
        "é" * 22,
        None,
        123,
    ],
)
def test_token_tak_wajar_ditolak(token):
    assert bersama._token_wajar(token) is False


def test_token_wajar_diterima():
    assert bersama._token_wajar(buat_token())
    assert bersama._token_wajar("a" * 22)
    assert bersama._token_wajar("A-_" * 7 + "a")


def test_waktu_naif_ditolak():
    with pytest.raises(ValueError):
        bersama._waktu(datetime(2026, 1, 1))
    assert bersama._waktu(None).tzinfo is not None
