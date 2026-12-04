"""Statistik anonim lewat Azure Function dan Cosmos DB (rancangan §3 dan §8, P2, Fase 7).

Dua arah, keduanya opsional dan mati bila env kosong:
- Kirim: setelah pemeriksaan berhasil, satu event ringkas dikirim ke `STATISTIK_URL_EVENT`
  sebagai tugas latar belakang. Galat dicatat ringkas lalu diabaikan.
- Baca: halaman `/statistik` mengambil statistik dari `STATISTIK_URL_BACA` (cache 60 detik).

Isi event hanya: jenis, tingkat, label model, domain terdaftar (hanya bila tingkat waspada atau
bahaya), ada APK, dan latensi. Tidak pernah teks pesan, URL lengkap, path, query, atau IP.

Aturan proyek "semua request keluar lewat pelindung SSRF yang sama": kedua arah memakai
klien dari ``jaringan_aman.buat_klien``. Akibatnya URL Function harus bernama host publik di port
80 atau 443; ``http://localhost:7071`` sengaja ditolak.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from starlette.background import BackgroundTask

from app.format_id import BULAN_SINGKAT
from app.services.fitur_url import domain_terdaftar_dikenal
from app.services.jaringan_aman import buat_klien

if TYPE_CHECKING:
    from app.services.pemeriksaan import HasilPemeriksaan

logger = logging.getLogger(__name__)

# Sumber: brief Fase 7.
ENV_URL_EVENT = "STATISTIK_URL_EVENT"
ENV_URL_BACA = "STATISTIK_URL_BACA"
ENV_KUNCI = "STATISTIK_KUNCI"
HEADER_KUNCI = "x-functions-key"
BATAS_WAKTU_DETIK = 3.0  # timeout total kirim dan baca
TTL_CACHE_DETIK = 60.0  # cache statistik di memori
HARI_STATISTIK = 28  # 4 minggu, sama dengan yang dikembalikan Function
HARI_PER_MINGGU = 7
DOMAIN_TERATAS = 10
BATAS_DOMAIN = 253
LATENSI_MAKS_MS = 600_000
SKALA_LEBAR = 5  # lebar batang CSS dalam kelipatan 5 (kelas `lebar-0` ... `lebar-100`)

# Keputusan desain pelaksana (brief tidak menyebut): kegagalan Function di-cache sebentar supaya
# halaman tidak menunggu 3 detik pada setiap muat saat Function mati; balasan Function dibaca
# paling banyak 256 KiB (28 dokumen kecil, jauh di bawahnya).
TTL_CACHE_GAGAL_DETIK = 15.0
BATAS_RESPONS_BYTE = 256 * 1024

TINGKAT_RISIKO = frozenset({"waspada", "bahaya"})
TINGKAT = ("aman", "waspada", "bahaya")
NAMA_TINGKAT = {"aman": "Aman", "waspada": "Waspada", "bahaya": "Bahaya"}
LABEL = ("normal", "penipuan", "promo")
NAMA_LABEL = {"normal": "Pesan biasa", "penipuan": "Mirip penipuan", "promo": "Promosi"}

_POLA_DOMAIN = re.compile(r"[a-z0-9.-]+")


# ------------------------------------------------------------------ konfigurasi


@dataclass(frozen=True)
class Konfigurasi:
    url_event: str
    url_baca: str
    kunci: str


def konfigurasi() -> Konfigurasi:
    """Baca env setiap kali dipanggil (mudah diuji, dan tidak perlu restart saat dites)."""

    def baca(nama: str) -> str:
        return os.environ.get(nama, "").strip()

    return Konfigurasi(baca(ENV_URL_EVENT), baca(ENV_URL_BACA), baca(ENV_KUNCI))


def _header(kunci: str) -> dict[str, str]:
    return {HEADER_KUNCI: kunci} if kunci else {}


# ------------------------------------------------------------------ kirim event


def _domain_sah(nilai: str) -> bool:
    if not nilai or len(nilai) > BATAS_DOMAIN or not _POLA_DOMAIN.fullmatch(nilai):
        return False
    if "." not in nilai:
        return False
    return all(b and not b.startswith("-") and not b.endswith("-") for b in nilai.split("."))


def _domain_berisiko(hasil: HasilPemeriksaan) -> str | None:
    """Domain terdaftar (eTLD+1) dari tautan dengan skor tertinggi, atau None.

    Hanya nama domain: tanpa skema, path, query, atau port. Dikirim hanya bila suffix publiknya
    dikenali (daftar suffix publik); host internal seperti `id-8291.korban.lokal`, yang bisa
    memuat data pribadi, tidak pernah dikirim. Alamat IP mentah juga tidak.
    """
    kandidat = [u for u in hasil.hasil_url if u.fitur.host and not u.fitur.host_ip_mentah]
    if not kandidat:
        return None
    paling_berisiko = max(kandidat, key=lambda u: u.skor)
    domain = domain_terdaftar_dikenal(paling_berisiko.fitur.host)
    return domain if domain and _domain_sah(domain) else None


def bangun_event(jenis: str, hasil: HasilPemeriksaan, latensi_ms: int) -> dict[str, Any]:
    """Isi event dari hasil pemeriksaan. `jenis`: "pesan" atau "qr"."""
    putusan = hasil.putusan
    return {
        "jenis": jenis,
        "tingkat": putusan.tingkat,
        "label": putusan.label_teks if putusan.label_teks in LABEL else None,
        "domain": _domain_berisiko(hasil) if putusan.tingkat in TINGKAT_RISIKO else None,
        "ada_apk": bool(putusan.ada_apk),
        "latensi_ms": min(max(int(latensi_ms), 0), LATENSI_MAKS_MS),
    }


async def kirim_event(event: dict[str, Any], klien=None) -> bool:
    """Kirim satu event ke Function. True jika diterima (2xx).

    Raises:
        Exception: apa pun dari jaringan, pelindung SSRF (``AlamatDitolak``), atau tenggat.
            Pemanggil biasa memakai ``kirim_event_aman``.
    """
    cfg = konfigurasi()
    if not cfg.url_event:
        return False
    milik_sendiri = klien is None
    if klien is None:
        klien = buat_klien()
    try:
        async with asyncio.timeout(BATAS_WAKTU_DETIK):
            respons = await klien.post(
                cfg.url_event,
                json=event,
                headers=_header(cfg.kunci),
                timeout=BATAS_WAKTU_DETIK,
            )
        if not respons.is_success:
            logger.warning("Event statistik ditolak Function (status %s)", respons.status_code)
            return False
        return True
    finally:
        if milik_sendiri:
            await klien.aclose()


async def kirim_event_aman(event: dict[str, Any], klien=None) -> bool:
    """Seperti ``kirim_event`` tetapi tidak pernah melempar: galat dicatat ringkas lalu diabaikan.

    Yang dicatat hanya jenis galat; tanpa URL (memuat nama host Function) dan tanpa kunci.
    """
    try:
        return await kirim_event(event, klien)
    except Exception as galat:  # noqa: BLE001  # event tidak boleh mengganggu pengguna
        logger.warning("Event statistik tidak terkirim (%s)", type(galat).__name__)
        return False


def tugas_event(jenis: str, hasil: HasilPemeriksaan, latensi_ms: float) -> BackgroundTask | None:
    """Tugas latar belakang untuk dipasang di respons, atau None bila fitur mati.

    ``latensi_ms`` boleh pecahan; dibulatkan. Dijalankan Starlette setelah respons terkirim,
    jadi pengguna tidak menunggu Function.
    """
    if not konfigurasi().url_event:
        return None
    try:
        event = bangun_event(jenis, hasil, round(latensi_ms))
    except Exception as galat:  # noqa: BLE001  # bentuk hasil tak terduga: lewati, jangan gagal
        logger.warning("Event statistik tidak dibangun (%s)", type(galat).__name__)
        return None
    return BackgroundTask(kirim_event_aman, event)


# ------------------------------------------------------------------ baca statistik


async def _unduh_statistik() -> Any:
    cfg = konfigurasi()
    klien = buat_klien()
    try:
        async with asyncio.timeout(BATAS_WAKTU_DETIK):
            async with klien.stream(
                "GET", cfg.url_baca, headers=_header(cfg.kunci), timeout=BATAS_WAKTU_DETIK
            ) as respons:
                if not respons.is_success:
                    raise ValueError(f"status {respons.status_code}")
                potongan: list[bytes] = []
                ukuran = 0
                async for bagian in respons.aiter_bytes():
                    ukuran += len(bagian)
                    if ukuran > BATAS_RESPONS_BYTE:
                        raise ValueError("balasan terlalu besar")
                    potongan.append(bagian)
        return json.loads(b"".join(potongan))
    finally:
        await klien.aclose()


_cache: tuple[float, list[dict[str, Any]] | None] | None = None
# Mencegah banyak permintaan bersamaan memanggil Function saat cache kedaluwarsa. Dibuat per
# event loop (lock asyncio terikat ke loop yang memakainya; test memakai loop berbeda-beda).
_kunci: dict[asyncio.AbstractEventLoop, asyncio.Lock] = {}


def kosongkan_cache() -> None:
    global _cache
    _cache = None
    _kunci.clear()


def _kunci_loop() -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    kunci = _kunci.get(loop)
    if kunci is None:
        _kunci.clear()  # loop lama sudah tidak dipakai; jangan menimbun
        kunci = _kunci[loop] = asyncio.Lock()
    return kunci


def _sekarang() -> float:
    # Jam cache sendiri, supaya test bisa membekukannya tanpa membekukan jam event loop asyncio.
    return time.monotonic()


def _cache_berlaku() -> bool:
    return _cache is not None and _cache[0] > _sekarang()


async def ambil_statistik() -> list[dict[str, Any]] | None:
    """Dokumen statistik harian dari Function, atau None bila tidak bisa diambil.

    Hasil (juga kegagalan, lebih singkat) di-cache di memori per proses. Permintaan bersamaan
    saat cache kedaluwarsa menunggu satu pengambilan saja (double-checked locking).
    """
    if _cache_berlaku():
        return _cache[1]  # type: ignore[index]
    async with _kunci_loop():
        if _cache_berlaku():
            return _cache[1]  # type: ignore[index]
        return await _segarkan()


async def _segarkan() -> list[dict[str, Any]] | None:
    global _cache
    sekarang = _sekarang()
    try:
        data = await _unduh_statistik()
    except Exception as galat:  # noqa: BLE001
        logger.warning("Statistik tidak bisa diambil (%s)", type(galat).__name__)
        _cache = (sekarang + TTL_CACHE_GAGAL_DETIK, None)
        return None
    if not isinstance(data, list):
        logger.warning("Statistik tidak bisa diambil (bentuk balasan tidak dikenal)")
        _cache = (sekarang + TTL_CACHE_GAGAL_DETIK, None)
        return None
    dokumen = [d for d in data if isinstance(d, dict)]
    _cache = (sekarang + TTL_CACHE_DETIK, dokumen)
    return dokumen


# ------------------------------------------------------------------ ringkasan untuk halaman


def _angka(nilai: object) -> int:
    return nilai if isinstance(nilai, int) and not isinstance(nilai, bool) and nilai > 0 else 0


def _peta(nilai: object) -> dict[str, Any]:
    return nilai if isinstance(nilai, dict) else {}


def lebar_batang(jumlah: int, maksimum: int) -> int:
    """Lebar batang 0..100 dalam kelipatan 5; nilai > 0 minimal 5 supaya tetap terlihat."""
    if jumlah <= 0 or maksimum <= 0:
        return 0
    langkah = round(jumlah / maksimum * 100 / SKALA_LEBAR) * SKALA_LEBAR
    return min(100, max(SKALA_LEBAR, langkah))


@dataclass
class BatangTingkat:
    kelas: str
    nama: str
    jumlah: int
    lebar: int = 0


@dataclass
class BatangLabel:
    nama: str
    jumlah: int
    lebar: int = 0


@dataclass
class Minggu:
    rentang: str
    terbaru: bool
    total: int
    batang: list[BatangTingkat] = field(default_factory=list)


@dataclass
class Ringkasan:
    ada_data: bool
    total: int
    minggu: list[Minggu]
    label: list[BatangLabel]
    jumlah_apk: int
    domain: list[tuple[str, int]]


def _rentang(awal: date, akhir: date) -> str:
    def bagian(d: date) -> str:
        return f"{d.day} {BULAN_SINGKAT[d.month - 1]}"

    return f"{bagian(awal)} – {bagian(akhir)}"


def _domain_dari(dokumen: dict[str, Any]) -> list[tuple[str, int]]:
    hasil: list[tuple[str, int]] = []
    daftar = dokumen.get("domain_teratas")
    for item in daftar if isinstance(daftar, list) else []:
        if (
            isinstance(item, list | tuple)
            and len(item) == 2
            and isinstance(item[0], str)
            and _domain_sah(item[0])
        ):
            jumlah = _angka(item[1])
            if jumlah:
                hasil.append((item[0], jumlah))
    return hasil


def ringkas_statistik(dokumen: list[dict[str, Any]], hari_ini: date) -> Ringkasan:
    """Susun empat minggu terakhir (tiap 7 hari, minggu terbaru berakhir di `hari_ini`).

    Dokumen di luar 28 hari terakhir atau dengan tanggal tidak sah diabaikan; angka yang
    bukan bilangan bulat tak negatif dianggap 0.
    """
    awal_jendela = hari_ini - timedelta(days=HARI_STATISTIK - 1)
    per_minggu_tingkat = [dict.fromkeys(TINGKAT, 0) for _ in range(HARI_STATISTIK // 7)]
    per_minggu_total = [0] * len(per_minggu_tingkat)
    jumlah_label = dict.fromkeys(LABEL, 0)
    jumlah_apk = 0
    total = 0
    domain: Counter[str] = Counter()

    for d in dokumen:
        try:
            tanggal = date.fromisoformat(str(d.get("tanggal")))
        except ValueError:
            continue
        if not awal_jendela <= tanggal <= hari_ini:
            continue
        indeks = (tanggal - awal_jendela).days // HARI_PER_MINGGU
        tingkat = _peta(d.get("per_tingkat"))
        for nama in TINGKAT:
            per_minggu_tingkat[indeks][nama] += _angka(tingkat.get(nama))
        jumlah_hari = _angka(d.get("total"))
        per_minggu_total[indeks] += jumlah_hari
        total += jumlah_hari
        label = _peta(d.get("per_label"))
        for nama in LABEL:
            jumlah_label[nama] += _angka(label.get(nama))
        jumlah_apk += _angka(d.get("jumlah_apk"))
        for nama_domain, jumlah in _domain_dari(d):
            domain[nama_domain] += jumlah

    maks_tingkat = max((n for t in per_minggu_tingkat for n in t.values()), default=0)
    minggu: list[Minggu] = []
    for i, tingkat in enumerate(per_minggu_tingkat):
        awal = awal_jendela + timedelta(days=i * HARI_PER_MINGGU)
        akhir = awal + timedelta(days=HARI_PER_MINGGU - 1)
        minggu.append(
            Minggu(
                rentang=_rentang(awal, akhir),
                terbaru=i == len(per_minggu_tingkat) - 1,
                total=per_minggu_total[i],
                batang=[
                    BatangTingkat(
                        n, NAMA_TINGKAT[n], tingkat[n], lebar_batang(tingkat[n], maks_tingkat)
                    )
                    for n in TINGKAT
                ],
            )
        )
    maks_label = max(jumlah_label.values(), default=0)
    teratas = sorted(domain.items(), key=lambda kv: (-kv[1], kv[0]))[:DOMAIN_TERATAS]
    return Ringkasan(
        ada_data=total > 0,
        total=total,
        minggu=minggu,
        label=[
            BatangLabel(NAMA_LABEL[n], jumlah_label[n], lebar_batang(jumlah_label[n], maks_label))
            for n in LABEL
        ],
        jumlah_apk=jumlah_apk,
        domain=teratas,
    )


def hari_ini_utc() -> date:
    return datetime.now(UTC).date()
