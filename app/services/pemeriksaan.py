"""Pemeriksaan teks/tautan dari awal sampai tersimpan (rancangan §2, §4, §5, §8).

Alur: validasi panjang, model teks (jika ada), analisis tautan, putusan, lalu simpan baris
`pemeriksaan` dan `hasil_url`. Teks pesan tidak pernah disimpan atau dicatat di log (§8);
yang tersimpan hanya label, skor, fitur tautan, dan `ringkasan` aman dari `susun_ringkasan`.

Kontrak transaksi: `periksa_teks` meng-`commit` sesi yang diberikan di akhir unit kerja.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast
from urllib.parse import unquote, urlsplit

from sqlalchemy.ext.asyncio import AsyncSession

from app.ml.praproses import TOKEN_ANGKA, TOKEN_TELEPON, TOKEN_URL, praproses
from app.models import HasilQr, HasilUrl, Pemeriksaan
from app.services.analisis_tautan import HasilAnalisisUrl, analisis_pesan_tautan
from app.services.bersama import susun_ringkasan
from app.services.fitur_url import ekstrak_url
from app.services.privasi import PENANDA, saring_data_pribadi
from app.services.putusan import HasilTeks, LabelTeks, Putusan, putuskan

if TYPE_CHECKING:
    from app.ml.model import ModelKlasifikasi

logger = logging.getLogger(__name__)

# Keputusan desain (brief Fase 3): panjang teks 1-5000 karakter.
PANJANG_TEKS_MIN = 1
PANJANG_TEKS_MAKS = 5000
# Jumlah kata pemicu yang diminta dari model; putusan menampilkan paling banyak PEMICU_MAKS.
PEMICU_DIMINTA = 5

PESAN_KOSONG = "Tempelkan pesan atau tautan yang ingin diperiksa."
PESAN_TERLALU_PANJANG = f"Teks terlalu panjang. Maksimal {PANJANG_TEKS_MAKS} karakter."


class TeksTidakValid(ValueError):
    """Teks kosong atau melewati batas panjang. Pesannya aman ditampilkan ke pengguna."""


@dataclass
class HasilPemeriksaan:
    pemeriksaan_id: uuid.UUID
    jenis: str
    putusan: Putusan
    hasil_url: list[HasilAnalisisUrl]


def hash_sesi(token: str) -> str:
    """Hash SHA-256 token sesi browser; hanya hash yang disimpan di DB."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def validasi_teks(teks: str) -> str:
    """Kembalikan teks yang sudah dirapikan, atau lempar `TeksTidakValid`."""
    rapi = teks.replace("\x00", "").strip()
    if len(rapi) < PANJANG_TEKS_MIN:
        raise TeksTidakValid(PESAN_KOSONG)
    if len(rapi) > PANJANG_TEKS_MAKS:
        raise TeksTidakValid(PESAN_TERLALU_PANJANG)
    return rapi


def _hanya_url(teks: str) -> bool:
    """True jika setiap kata di teks adalah URL (jenis pemeriksaan 'tautan')."""
    kata = teks.split()
    return bool(kata) and all(ekstrak_url(k, maks=1) for k in kata)


_TOKEN_PENGGANTI = frozenset({TOKEN_URL, TOKEN_TELEPON, TOKEN_ANGKA})


def _hanya_tautan(teks: str) -> bool:
    """True jika setelah praproses hanya tersisa token pengganti dan ada tautan di dalamnya.

    Model hanya akan melihat `urltoken` (dan angka/nomor), jadi skornya tidak bermakna; putusan
    diambil dari analisis tautan saja (rancangan §6: URL masuk analisis tautan, teks ke model).
    """
    kata = praproses(teks).split()
    return TOKEN_URL in kata and all(k in _TOKEN_PENGGANTI for k in kata)


def _jalankan_model(model: ModelKlasifikasi, teks: str) -> HasilTeks:
    prediksi = model.prediksi(teks)
    pemicu = [token for token, _ in model.jelaskan(teks, k=PEMICU_DIMINTA)]
    return HasilTeks(
        label=cast(LabelTeks, prediksi.label),
        probabilitas=prediksi.probabilitas,
        pemicu=pemicu,
    )


async def _hasil_teks(model: ModelKlasifikasi | None, teks: str) -> HasilTeks | None:
    if model is None:
        return None
    try:
        return await asyncio.to_thread(_jalankan_model, model, teks)
    except Exception as galat:  # noqa: BLE001  # model rusak tidak boleh menjatuhkan pemeriksaan
        # Hanya nama jenis galat; pesan galat dan traceback bisa memuat potongan teks.
        logger.warning("Model teks gagal dijalankan (%s); lanjut tanpa model", type(galat).__name__)
        return None


# Penanda penyamaran (mis. "[nomor HP]") dikenali utuh agar spasi di dalamnya tidak ikut di-encode.
_POLA_PENANDA = re.compile("(" + "|".join(re.escape(m) for m in PENANDA) + ")")


def _encode_spasi_path(path: str) -> str:
    """Ganti spasi dengan %20, kecuali spasi di dalam penanda penyamaran."""
    bagian = _POLA_PENANDA.split(path)  # indeks ganjil = penanda
    return "".join(b if i % 2 else b.replace(" ", "%20") for i, b in enumerate(bagian))


def _url_tanpa_rahasia(url: str) -> str:
    """Buang userinfo, query, dan fragmen; saring path (email, deretan angka) sebelum disimpan.

    Path bisa memuat data pribadi (`/6281234567890`, `/u/budi@mail.com`), jadi disaring dengan
    penyaring yang sama dengan ringkasan Bagikan (rancangan §8).
    """
    try:
        p = urlsplit(url)
        host = p.hostname or ""
        port = f":{p.port}" if p.port else ""
    except ValueError:
        return ""
    if ":" in host:
        host = f"[{host}]"
    path = _encode_spasi_path(saring_data_pribadi(unquote(p.path)))
    return f"{p.scheme}://{host}{port}{path}"


def _content_type(header: dict[str, str]) -> str | None:
    for nama, nilai in header.items():
        if nama.lower() == "content-type":
            return nilai.split(";")[0].strip().lower()[:100] or None
    return None


def _baris_hasil_url(pemeriksaan_id: uuid.UUID, u: HasilAnalisisUrl) -> HasilUrl:
    return HasilUrl(
        pemeriksaan_id=pemeriksaan_id,
        domain=u.fitur.domain or u.fitur.host,
        url_akhir=_url_tanpa_rahasia(u.rantai.url_akhir or u.url),
        jumlah_redirect=max(0, len(u.rantai.lompatan) - 1),
        dns_ok=u.dns.ada,
        umur_domain_hari=u.umur.hari if u.umur else None,
        tls_valid=u.tls.valid if u.tls else None,
        tls_issuer=u.tls.penerbit if u.tls else None,
        content_type_akhir=_content_type(u.rantai.header_akhir),
        unduhan_apk=u.apk,
        skor_url=u.skor,
        alasan=[saring_data_pribadi(a) for a in u.alasan],
    )


async def periksa_teks(
    sesi: AsyncSession,
    teks: str,
    model: ModelKlasifikasi | None,
    sesi_hash: str | None,
    *,
    dari_qr: bool = False,
    jenis_isi_qr: str | None = None,
) -> HasilPemeriksaan:
    """Periksa satu teks/tautan, simpan hasilnya, dan kembalikan putusan untuk ditampilkan.

    `dari_qr=True` untuk isi QR (rancangan §6): jenisnya 'gambar_qr' dan satu baris `hasil_qr`
    ('url' jika isinya hanya tautan, selain itu 'teks') ikut disimpan. Teks isi QR tidak
    disimpan, sama seperti teks pesan. `jenis_isi_qr` menimpa pilihan otomatis itu.
    """
    teks = validasi_teks(teks)
    hasil_url = await analisis_pesan_tautan(teks)
    # Model dilewati hanya jika tautan benar-benar dianalisis; praproses (NFKC) dan `ekstrak_url`
    # (teks mentah) bisa tidak sepakat, mis. untuk huruf lebar penuh: saat itu model tetap jalan.
    hanya_tautan = bool(hasil_url) and _hanya_tautan(teks)
    hasil_teks = None if hanya_tautan else await _hasil_teks(model, teks)
    putusan = putuskan(teks, hasil_teks, hasil_url, hanya_tautan=hanya_tautan)

    hanya_url = _hanya_url(teks)
    jenis = "gambar_qr" if dari_qr else ("tautan" if hanya_url else "pesan")
    pemeriksaan = Pemeriksaan(
        id=uuid.uuid4(),
        jenis=jenis,
        label=hasil_teks.label if hasil_teks else None,
        skor=putusan.skor,
        jumlah_url=len(hasil_url),
        ada_apk=putusan.ada_apk,
        sesi_hash=sesi_hash,
        ringkasan=susun_ringkasan(putusan),
        hasil_qr=(
            [HasilQr(jenis_isi=jenis_isi_qr or ("url" if hanya_url else "teks"))] if dari_qr else []
        ),
    )
    sesi.add(pemeriksaan)
    await sesi.flush()
    sesi.add_all(_baris_hasil_url(pemeriksaan.id, u) for u in hasil_url)
    await sesi.commit()
    return HasilPemeriksaan(
        pemeriksaan_id=pemeriksaan.id, jenis=jenis, putusan=putusan, hasil_url=hasil_url
    )
