"""Logika murni Function CekDulu: validasi event, agregasi harian, dan pembacaan statistik.

Tanpa impor azure-functions maupun azure-cosmos, sehingga bisa diuji di CI biasa dengan
container Cosmos palsu. `function_app.py` hanya menyambungkan modul ini ke pemicu HTTP/timer.

"Container" di sini adalah objek apa pun yang punya `create_item(body=...)`,
`upsert_item(body=...)`, dan `query_items(query=..., parameters=..., **kwargs)` seperti
`azure.cosmos.ContainerProxy`.

Rancangan §8 "Cosmos DB": `events` dan `statistik`, keduanya dengan partition key `/tanggal`.
Event tidak pernah memuat teks pesan, URL lengkap, atau IP pengguna.
"""

from __future__ import annotations

import json
import re
import uuid
from collections import Counter
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

# --- Konstanta (sumber: brief Fase 7, rancangan §8 "Cosmos DB") ---
BATAS_BODY_BYTE = 2 * 1024  # brief: body > 2 KB ditolak (400)
BATAS_DOMAIN = 253  # brief; panjang maksimum nama DNS (RFC 1035)
LATENSI_MAKS_MS = 600_000  # brief: 0..600000
JUMLAH_DOMAIN_TERATAS = 10  # brief: 10 domain terbanyak
HARI_STATISTIK = 28  # brief: 28 hari terakhir
HARI_AGREGASI = 2  # brief: hari ini dan kemarin (UTC)

JENIS = frozenset({"pesan", "qr"})
TINGKAT = ("aman", "waspada", "bahaya")
TINGKAT_RISIKO = frozenset({"waspada", "bahaya"})
LABEL = ("normal", "penipuan", "promo")
JENIS_URUT = ("pesan", "qr")
FIELD_EVENT = frozenset({"jenis", "tingkat", "label", "domain", "ada_apk", "latensi_ms"})

NAMA_EVENTS = "events"
NAMA_STATISTIK = "statistik"

_POLA_DOMAIN = re.compile(r"[a-z0-9.-]+")
_POLA_TANGGAL = re.compile(r"\d{4}-\d{2}-\d{2}")

type Container = Any
type Jam = Callable[[], datetime]


class EventTidakValid(ValueError):
    """Isi event tidak lolos validasi. Pesannya tidak memuat nilai dari klien."""


def _jam_utc() -> datetime:
    return datetime.now(UTC)


def _adalah_int(nilai: object) -> bool:
    return isinstance(nilai, int) and not isinstance(nilai, bool)


def _domain_sah(nilai: object) -> bool:
    if not isinstance(nilai, str) or not nilai or len(nilai) > BATAS_DOMAIN:
        return False
    if not _POLA_DOMAIN.fullmatch(nilai) or "." not in nilai:
        return False
    # Tanpa label kosong ("a..b", ".a.b", "a.b.") dan tanpa label berawal/berakhir "-".
    return all(b and not b.startswith("-") and not b.endswith("-") for b in nilai.split("."))


def validasi_event(body: bytes) -> dict[str, Any]:
    """Uraikan dan validasi body event. Mengembalikan hanya enam field yang dikenal.

    Raises:
        EventTidakValid: body terlalu besar, bukan JSON objek, ada field asing atau kurang,
            atau ada nilai yang tipe/rentangnya salah.
    """
    if len(body) > BATAS_BODY_BYTE:
        raise EventTidakValid("Body terlalu besar")
    try:
        data = json.loads(body)
    except (ValueError, RecursionError) as galat:
        raise EventTidakValid("Body bukan JSON yang sah") from galat
    if not isinstance(data, dict):
        raise EventTidakValid("Body harus berupa objek JSON")
    if set(data) != FIELD_EVENT:
        raise EventTidakValid("Field tidak sesuai: harus tepat " + ", ".join(sorted(FIELD_EVENT)))

    # Cek tipe dulu: list/dict tidak hashable dan akan melempar TypeError pada `in frozenset`.
    if not isinstance(data["jenis"], str) or data["jenis"] not in JENIS:
        raise EventTidakValid("Field 'jenis' tidak valid")
    if not isinstance(data["tingkat"], str) or data["tingkat"] not in TINGKAT:
        raise EventTidakValid("Field 'tingkat' tidak valid")
    if data["label"] is not None and (
        not isinstance(data["label"], str) or data["label"] not in LABEL
    ):
        raise EventTidakValid("Field 'label' tidak valid")
    if data["domain"] is not None and not _domain_sah(data["domain"]):
        raise EventTidakValid("Field 'domain' tidak valid")
    if not isinstance(data["ada_apk"], bool):
        raise EventTidakValid("Field 'ada_apk' harus boolean")
    latensi = data["latensi_ms"]
    if not _adalah_int(latensi) or not 0 <= latensi <= LATENSI_MAKS_MS:
        raise EventTidakValid("Field 'latensi_ms' tidak valid")
    return {k: data[k] for k in sorted(FIELD_EVENT)}


def bangun_dokumen(
    event: dict[str, Any],
    sekarang: datetime,
    id_baru: Callable[[], uuid.UUID] = uuid.uuid4,
) -> dict[str, Any]:
    """Dokumen `events`: id, tanggal, dan waktu selalu dari server, bukan dari klien."""
    sekarang = sekarang.astimezone(UTC)
    return {
        "id": str(id_baru()),
        "tanggal": sekarang.date().isoformat(),
        "waktu": sekarang.strftime("%Y-%m-%dT%H:%M:%SZ"),
        **event,
    }


def tangani_ingest(
    body: bytes,
    events: Container,
    jam: Jam = _jam_utc,
    id_baru: Callable[[], uuid.UUID] = uuid.uuid4,
) -> tuple[int, dict[str, Any]]:
    """Validasi lalu simpan satu event. Hasil: (status HTTP, isi JSON)."""
    try:
        event = validasi_event(body)
    except EventTidakValid as galat:
        return 400, {"galat": str(galat)}
    events.create_item(body=bangun_dokumen(event, jam(), id_baru))
    return 201, {"status": "ok"}


# ------------------------------------------------------------------ agregasi


def hitung_statistik(events: Iterable[dict[str, Any]], tanggal: str, jam: datetime) -> dict:
    """Satu dokumen `statistik` dari event satu hari. Murni: urutan event tidak berpengaruh."""
    total = 0
    per_tingkat = dict.fromkeys(TINGKAT, 0)
    per_label = dict.fromkeys(LABEL, 0)
    per_jenis = dict.fromkeys(JENIS_URUT, 0)
    jumlah_apk = 0
    domain: Counter[str] = Counter()
    for e in events:
        total += 1
        if e.get("tingkat") in per_tingkat:
            per_tingkat[e["tingkat"]] += 1
        if e.get("label") in per_label:
            per_label[e["label"]] += 1
        if e.get("jenis") in per_jenis:
            per_jenis[e["jenis"]] += 1
        if e.get("ada_apk") is True:
            jumlah_apk += 1
        if e.get("tingkat") in TINGKAT_RISIKO and isinstance(e.get("domain"), str):
            domain[e["domain"]] += 1
    # Urutan tetap (jumlah turun, lalu nama) supaya hasil tidak bergantung urutan baca.
    teratas = sorted(domain.items(), key=lambda kv: (-kv[1], kv[0]))[:JUMLAH_DOMAIN_TERATAS]
    return {
        "id": tanggal,
        "tanggal": tanggal,
        "total": total,
        "per_tingkat": per_tingkat,
        "per_label": per_label,
        "per_jenis": per_jenis,
        "jumlah_apk": jumlah_apk,
        "domain_teratas": [[d, n] for d, n in teratas],
        "diperbarui": jam.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def tanggal_diagregasi(sekarang: datetime) -> list[str]:
    """Hari ini dan kemarin menurut UTC, yang lama dulu."""
    hari = sekarang.astimezone(UTC).date()
    return [(hari - timedelta(days=n)).isoformat() for n in range(HARI_AGREGASI - 1, -1, -1)]


def agregasi_harian(events: Container, statistik: Container, jam: Jam = _jam_utc) -> list[str]:
    """Hitung ulang dokumen `statistik` untuk hari ini dan kemarin. Idempoten (upsert)."""
    sekarang = jam()
    selesai: list[str] = []
    for tanggal in tanggal_diagregasi(sekarang):
        baris = events.query_items(
            query=(
                "SELECT c.jenis, c.tingkat, c.label, c.domain, c.ada_apk "
                "FROM c WHERE c.tanggal = @tanggal"
            ),
            parameters=[{"name": "@tanggal", "value": tanggal}],
            partition_key=tanggal,
        )
        statistik.upsert_item(body=hitung_statistik(baris, tanggal, sekarang))
        selesai.append(tanggal)
    return selesai


# ------------------------------------------------------------------ baca


def _bersihkan(dokumen: dict[str, Any]) -> dict[str, Any]:
    """Buang field sistem Cosmos (`_rid`, `_etag`, `_ts`, ...)."""
    return {k: v for k, v in dokumen.items() if not k.startswith("_")}


def baca_statistik(statistik: Container, jam: Jam = _jam_utc) -> list[dict[str, Any]]:
    """Dokumen statistik 28 hari terakhir (termasuk hari ini), terurut tanggal naik."""
    hari = jam().astimezone(UTC).date()
    dari = (hari - timedelta(days=HARI_STATISTIK - 1)).isoformat()
    sampai = hari.isoformat()
    baris = statistik.query_items(
        query="SELECT * FROM c WHERE c.tanggal >= @dari AND c.tanggal <= @sampai",
        parameters=[{"name": "@dari", "value": dari}, {"name": "@sampai", "value": sampai}],
        enable_cross_partition_query=True,
    )
    hasil = [
        _bersihkan(d)
        for d in baris
        if isinstance(d.get("tanggal"), str) and _POLA_TANGGAL.fullmatch(d["tanggal"])
    ]
    hasil.sort(key=lambda d: d["tanggal"])
    return hasil
