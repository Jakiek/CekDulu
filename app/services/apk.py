"""Deteksi APK dari header respons dan URL akhir (fungsi murni, tanpa jaringan).

Rancangan §5 "Deteksi APK di rantai redirect". Keterbatasan: "tidak terdeteksi APK"
tidak sama dengan aman. Server penipu bisa menyamarkan ``Content-Type`` atau memberi
respons berbeda untuk bot dan untuk HP (cloaking).

Keterbatasan lain: nama file yang dipecah dengan continuation RFC 2231
(``filename*0=...; filename*1=...``) tidak dikenali.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from urllib.parse import unquote, urlsplit

# Kalimat persis dari rancangan §5, "Deteksi APK", langkah 4.
PESAN_APK = (
    "Tautan ini mengunduh aplikasi Android (APK). Jangan dipasang. "
    "Bank dan kurir resmi tidak mengirim aplikasi lewat chat."
)

MIME_APK = "application/vnd.android.package-archive"
_EKSTENSI_APK = (".apk", ".xapk")

# filename="a.apk" | filename=a.apk | filename*=UTF-8''a%2Eapk (RFC 5987/6266).
_FILENAME = re.compile(
    r"""(?:^|;)\s*filename\s*(?P<bintang>\*?)\s*=\s*(?:"(?P<kutip>[^"]*)"|(?P<polos>[^;]*))""",
    re.IGNORECASE,
)

# Kata "apk"/"xapk" yang berdiri sendiri; bukan bagian kata lain ("kapak", "apakah").
_TEKS_APK = re.compile(r"(?<![^\W_])x?apk(?![^\W_])", re.IGNORECASE)


def _segmen_akhir_path(path: str) -> str:
    """Segmen terakhir path tanpa parameter ``;...`` dan tanpa garis miring penutup."""
    segmen = [bagian.split(";", 1)[0] for bagian in path.split("/")]
    segmen = [unquote(bagian) for bagian in segmen if bagian]
    return segmen[-1] if segmen else ""


def _berakhiran_apk(teks: str) -> bool:
    return teks.strip().strip("\"'").strip().lower().endswith(_EKSTENSI_APK)


def _nama_file_disposition(nilai: str) -> list[str]:
    hasil: list[str] = []
    for cocok in _FILENAME.finditer(nilai):
        mentah = cocok.group("kutip")
        if mentah is None:
            mentah = cocok.group("polos") or ""
        if cocok.group("bintang"):
            # Buang awalan charset'bahasa' dari RFC 5987, mis. UTF-8''.
            mentah = mentah.split("'", 2)[-1]
        hasil.append(unquote(mentah))
    return hasil


def deteksi_apk(url_akhir: str, header: Mapping[str, str]) -> tuple[bool, list[str]]:
    """Kembalikan (terdeteksi, alasan) berdasarkan header dan URL di ujung rantai."""
    header_kecil = {nama.lower(): nilai for nama, nilai in header.items()}
    alasan: list[str] = []

    tipe = header_kecil.get("content-type", "").split(";", 1)[0].strip().lower()
    if tipe == MIME_APK:
        alasan.append("Content-Type menyatakan paket aplikasi Android")

    disposisi = header_kecil.get("content-disposition", "")
    if any(_berakhiran_apk(nama) for nama in _nama_file_disposition(disposisi)):
        alasan.append("Nama file unduhan berakhiran .apk atau .xapk")

    if _berakhiran_apk(_segmen_akhir_path(urlsplit(url_akhir).path)):
        alasan.append("Alamat akhir berakhiran .apk atau .xapk")

    return bool(alasan), alasan


def teks_menyebut_apk(teks: str) -> bool:
    """True jika pesan menyebut file APK sebagai kata (mis. "Undangan.apk", "file APK")."""
    return _TEKS_APK.search(teks) is not None
