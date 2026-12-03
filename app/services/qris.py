"""Parser QRIS (EMVCo Merchant-Presented Mode), murni tanpa I/O.

Rancangan: docs/rancangan/CekDulu_Senpro.md §6. Spesifikasi: docs/riset/qris.md
(sumber sekunder, menunggu verifikasi primer dari teks EMVCo/BI). Aplikasi hanya
menampilkan nama merchant dan kota; tidak menilai keaslian merchant.

Escape HTML adalah urusan Jinja, bukan modul ini.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

# Nomor tag. Sumber: docs/riset/qris.md (sekunder, menunggu verifikasi primer).
TAG_FORMAT = "00"
TAG_INISIASI = "01"  # '11' statis, '12' dinamis
TAG_TEMPLATE_AWAL = 26  # Merchant Account Information, rentang 26-51
TAG_TEMPLATE_AKHIR = 51
TAG_MATA_UANG = "53"
TAG_NOMINAL = "54"
TAG_NEGARA = "58"
TAG_MERCHANT = "59"
TAG_KOTA = "60"
TAG_CRC = "63"
SUBTAG_GUI = "00"
GUI_QRIS_NASIONAL = "ID.CO.QRIS.WWW"
AWAL_QRIS = "000201"
INISIASI_STATIS = "11"
INISIASI_DINAMIS = "12"
PANJANG_NILAI_CRC = 4
MAKS_PANJANG_NAMA = 99


class QrisTidakValid(Exception):  # noqa: N818 - nama ditetapkan brief
    """Payload bukan QRIS atau struktur TLV-nya rusak."""


@dataclass(frozen=True)
class HasilQris:
    merchant: str | None
    kota: str | None
    crc_valid: bool
    alasan_crc: str | None
    dinamis: bool | None
    nominal: str | None
    mata_uang: str | None
    negara: str | None
    qris_nasional: bool
    nama_dibersihkan: bool


def adalah_qris(teks: str) -> bool:
    return teks.startswith(AWAL_QRIS)


def _bangun_tabel_crc() -> tuple[int, ...]:
    tabel = []
    for i in range(256):
        crc = i << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else (crc << 1)
            crc &= 0xFFFF
        tabel.append(crc)
    return tuple(tabel)


_TABEL_CRC = _bangun_tabel_crc()


def crc16_ccitt_false(data: bytes) -> int:
    """CRC-16/CCITT-FALSE: poly 0x1021, init 0xFFFF, tanpa refleksi, xorout 0."""
    crc = 0xFFFF
    for b in data:
        crc = ((crc << 8) & 0xFFFF) ^ _TABEL_CRC[((crc >> 8) ^ b) & 0xFF]
    return crc


def _digit_ascii(s: str) -> bool:
    return s.isascii() and s.isdigit()


def urai_tlv(teks: str) -> list[tuple[str, str]]:
    """Urai objek ID(2 digit) + panjang(2 digit desimal) + nilai. Ketat.

    Panjang dihitung dalam KARAKTER Python. Riset belum memastikan apakah
    spesifikasi menghitung per karakter atau per byte untuk teks non-ASCII
    ([belum terverifikasi] di docs/riset/qris.md); ini dugaan yang bisa berubah.
    """
    hasil: list[tuple[str, str]] = []
    n = len(teks)
    pos = 0
    while pos < n:
        if pos + 4 > n:
            raise QrisTidakValid("sisa karakter tidak cukup untuk ID dan panjang")
        id_ = teks[pos : pos + 2]
        panjang_teks = teks[pos + 2 : pos + 4]
        if not _digit_ascii(id_):
            raise QrisTidakValid("ID objek bukan 2 digit")
        if not _digit_ascii(panjang_teks):
            raise QrisTidakValid("panjang objek bukan 2 digit")
        akhir = pos + 4 + int(panjang_teks)
        if akhir > n:
            raise QrisTidakValid("nilai melewati ujung teks")
        hasil.append((id_, teks[pos + 4 : akhir]))
        pos = akhir
    return hasil


def _periksa_crc(teks: str, objek: list[tuple[str, str]]) -> tuple[bool, str | None]:
    ada = [i for i, (id_, _) in enumerate(objek) if id_ == TAG_CRC]
    if not ada:
        return False, "tag 63 tidak ada"
    if ada[-1] != len(objek) - 1 or len(ada) > 1:
        return False, "tag 63 bukan objek terakhir"
    nilai = objek[-1][1]
    if len(nilai) != PANJANG_NILAI_CRC:
        return False, "panjang tag 63 bukan 04"
    hitung = crc16_ccitt_false(teks[:-PANJANG_NILAI_CRC].encode("utf-8"))
    if nilai.upper() != f"{hitung:04X}":
        return False, "CRC tidak cocok"
    return True, None


def _bersihkan_nama(nilai: str | None) -> tuple[str | None, bool]:
    if nilai is None:
        return None, False
    teks = unicodedata.normalize("NFKC", nilai)
    keluar: list[str] = []
    dibuang = False
    for ch in teks:
        if ch.isspace():
            keluar.append(" ")
        elif unicodedata.category(ch) in ("Cc", "Cf"):
            dibuang = True
        else:
            keluar.append(ch)
    rapi = " ".join("".join(keluar).split())[:MAKS_PANJANG_NAMA].rstrip()
    return (rapi or None), dibuang


def _ada_gui_nasional(objek: list[tuple[str, str]]) -> bool:
    for id_, nilai in objek:
        if not (TAG_TEMPLATE_AWAL <= int(id_) <= TAG_TEMPLATE_AKHIR):
            continue
        try:
            sub = urai_tlv(nilai)
        except QrisTidakValid:
            continue  # template aneh tidak menggagalkan seluruh proses
        for sid, snilai in sub:
            if sid == SUBTAG_GUI and snilai.upper() == GUI_QRIS_NASIONAL:
                return True
    return False


def urai_qris(teks: str) -> HasilQris:
    if not adalah_qris(teks):
        raise QrisTidakValid("teks tidak diawali 000201")
    objek = urai_tlv(teks)
    nilai: dict[str, str] = {}
    for id_, isi in objek:
        nilai.setdefault(id_, isi)  # kemunculan pertama yang dipakai

    crc_valid, alasan = _periksa_crc(teks, objek)
    merchant, b1 = _bersihkan_nama(nilai.get(TAG_MERCHANT))
    kota, b2 = _bersihkan_nama(nilai.get(TAG_KOTA))
    inisiasi = nilai.get(TAG_INISIASI)
    dinamis = {INISIASI_STATIS: False, INISIASI_DINAMIS: True}.get(inisiasi or "")
    return HasilQris(
        merchant=merchant,
        kota=kota,
        crc_valid=crc_valid,
        alasan_crc=alasan,
        dinamis=dinamis,
        nominal=nilai.get(TAG_NOMINAL),
        mata_uang=nilai.get(TAG_MATA_UANG),
        negara=nilai.get(TAG_NEGARA),
        qris_nasional=_ada_gui_nasional(objek),
        nama_dibersihkan=b1 or b2,
    )
