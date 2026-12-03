"""Pemeriksaan gambar QR dari awal sampai tersimpan (rancangan §6 dan §8, Fase 5).

Alur: `periksa_gambar` (validasi + baca QR) lalu, menurut isi QR pertama:
- QRIS (`000201`): hanya diuraikan dan ditampilkan, tidak dinilai aman atau bahaya
  (aplikasi tidak punya daftar merchant resmi). Disimpan: baris `pemeriksaan` dan `hasil_qr`
  dengan nama merchant, kota, dan status CRC.
- selain itu (URL atau teks): alur cek pesan yang sama (`periksa_teks`), sehingga tautan
  masuk analisis tautan dan deteksi APK, dan teks dinilai model.

Gambar dan teks isi QR tidak pernah disimpan atau dicatat di log (§8).
Kontrak transaksi: meng-`commit` sesi yang diberikan, seperti `periksa_teks`.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import HasilQr, Pemeriksaan
from app.services.fitur_url import ekstrak_url
from app.services.gambar_qr import periksa_gambar
from app.services.pemeriksaan import HasilPemeriksaan, periksa_teks
from app.services.privasi import saring_data_pribadi
from app.services.qris import HasilQris, QrisTidakValid, adalah_qris, urai_qris, urai_tlv

if TYPE_CHECKING:
    from app.ml.model import ModelKlasifikasi

__all__ = ["HasilGambarQr", "periksa_gambar_qr", "ringkas_isi"]

# [placeholder: 120 karakter; panjang tampilan "Isi QR: ..." di halaman hasil, ditetapkan
# eksekutor agar baris tetap ringkas di HP.]
PANJANG_ISI_TAMPIL = 120
# [placeholder: 100 karakter; batas nama merchant/kota yang disimpan. Parser sudah memotong
# di 99 karakter; ini hanya sabuk pengaman untuk kolom DB.]
PANJANG_KOLOM_QRIS = 100

_POLA_KONTROL_FORMAT = re.compile(
    "[\u200b-\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff\x00-\x1f\x7f-\x9f]"
)

StatusQr = Literal["tidak_terbaca", "qris", "qris_rusak", "isi"]


@dataclass
class HasilGambarQr:
    status: StatusQr
    jumlah_qr: int = 0
    isi_singkat: str = ""
    qris: HasilQris | None = None
    pemeriksaan_id: uuid.UUID | None = None
    pemeriksaan: HasilPemeriksaan | None = None
    # Payload berformat QRIS yang ternyata memuat tautan: diperiksa lewat alur pesan (status
    # "isi"); `qris` berisi uraian jika payload-nya sah, hanya sebagai keterangan tambahan.
    berformat_qris: bool = False


def ringkas_isi(isi: str, maks: int = PANJANG_ISI_TAMPIL) -> str:
    """Isi QR untuk ditampilkan: karakter kontrol dan tak terlihat (bidi, zero-width) diganti
    spasi karena bisa memutar urutan tampilan, spasi dirapikan, lalu dipotong."""
    rapi = " ".join(_POLA_KONTROL_FORMAT.sub(" ", isi).split())
    return rapi if len(rapi) <= maks else rapi[: maks - 1].rstrip() + "…"


_POLA_AWAL_URL = re.compile(r"(https?://|www\.)", re.IGNORECASE)
# Kedalaman template bersarang yang ditelusuri (tag 26-51, 62, 64 berisi objek di dalam objek).
_KEDALAMAN_TEMPLATE = 2
_TAG_CRC = "63"


def _nilai_payload(objek: list[tuple[str, str]], kedalaman: int = 0) -> list[str]:
    """Semua nilai daun payload QRIS (tanpa CRC), template bersarang ikut ditelusuri."""
    hasil: list[str] = []
    for id_, nilai in objek:
        if id_ == _TAG_CRC:
            continue
        if kedalaman < _KEDALAMAN_TEMPLATE:
            try:
                dalam = urai_tlv(nilai)
            except QrisTidakValid:
                dalam = []
            if dalam:
                hasil.extend(_nilai_payload(dalam, kedalaman + 1))
                continue
        hasil.append(nilai)
    return hasil


def teks_dari_payload_qris(isi: str) -> str:
    """Isi QR berawalan 000201 dijadikan teks yang bisa dicari URL-nya.

    Di payload TLV, URL didahului angka panjang (`28https://...`) sehingga `ekstrak_url` tidak
    melihatnya. Karena itu nilai-nilai dipisah spasi; payload yang gagal diurai diberi spasi
    di depan setiap `http(s)://` atau `www.`.
    """
    try:
        return " ".join(_nilai_payload(urai_tlv(isi)))
    except QrisTidakValid:
        return _POLA_AWAL_URL.sub(r" \1", isi)


def _kolom(nilai: str | None) -> str | None:
    if nilai is None:
        return None
    return saring_data_pribadi(nilai)[:PANJANG_KOLOM_QRIS] or None


async def _simpan_qris(
    sesi: AsyncSession, sesi_hash: str | None, qris: HasilQris | None
) -> uuid.UUID:
    pemeriksaan = Pemeriksaan(
        id=uuid.uuid4(),
        jenis="gambar_qr",
        jumlah_url=0,
        ada_apk=False,
        sesi_hash=sesi_hash,
        hasil_qr=[
            HasilQr(
                jenis_isi="qris",
                qris_merchant=_kolom(qris.merchant) if qris else None,
                qris_kota=_kolom(qris.kota) if qris else None,
                qris_crc_valid=qris.crc_valid if qris else None,
            )
        ],
    )
    sesi.add(pemeriksaan)
    await sesi.commit()
    return pemeriksaan.id


async def periksa_gambar_qr(
    sesi: AsyncSession,
    data: bytes,
    model: ModelKlasifikasi | None,
    sesi_hash: str | None,
) -> HasilGambarQr:
    """Baca QR dari `data` lalu periksa isi pertamanya.

    Raises:
        GambarDitolak: gambar tidak lolos validasi (pesannya aman ditampilkan).
        TeksTidakValid: isi QR kosong atau melewati batas panjang pesan.
    """
    isi_semua = await periksa_gambar(data)
    if not isi_semua:
        return HasilGambarQr(status="tidak_terbaca")
    isi = isi_semua[0]
    jumlah, singkat = len(isi_semua), ringkas_isi(isi)

    if adalah_qris(isi):
        try:
            qris = urai_qris(isi)
        except QrisTidakValid:
            qris = None
        # Tautan di dalam payload (QRIS sah maupun rusak) tidak boleh lolos dari analisis tautan
        # dan deteksi APK: putusan datang dari alur pesan, kartu QRIS hanya keterangan.
        teks_url = teks_dari_payload_qris(isi)
        if ekstrak_url(teks_url, maks=1):
            hasil = await periksa_teks(
                sesi, teks_url, model, sesi_hash, dari_qr=True, jenis_isi_qr="url"
            )
            return HasilGambarQr(
                "isi", jumlah, singkat, qris, hasil.pemeriksaan_id, hasil, berformat_qris=True
            )
        if qris is None:
            pid = await _simpan_qris(sesi, sesi_hash, None)
            return HasilGambarQr("qris_rusak", jumlah, singkat, None, pid)
        pid = await _simpan_qris(sesi, sesi_hash, qris)
        return HasilGambarQr("qris", jumlah, singkat, qris, pid)

    hasil = await periksa_teks(sesi, isi, model, sesi_hash, dari_qr=True)
    return HasilGambarQr("isi", jumlah, singkat, None, hasil.pemeriksaan_id, hasil)
