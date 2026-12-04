"""Uji beban sederhana CekDulu (rancangan §11 Fase 8). Bukan bagian dari pytest.

Butuh ``httpx`` (``pip install httpx``; sudah ada di dependensi pengembangan).
Contoh: ``python tests/beban/uji_beban.py --target http://localhost:8000 --keluaran hasil.json``

Tiga skenario, berurutan:
  a. baseline  : GET /healthz dan GET /
  c. ratelimit : satu klien menembak POST /cek sampai 429
  b. cek_pesan : POST /cek dengan 5 pesan TANPA tautan, konkurensi bertahap
Skenario c dijalankan sebelum b agar jatah pembatas masih utuh; sebelum b, skrip menunggu
jendela pembatas reset. Tidak ada tautan di pesan, jadi tidak ada akses jaringan keluar
dari server ke pihak ketiga. Semua permintaan berasal dari satu IP, sehingga 429 menunjukkan
pembatas bekerja, bukan kapasitas maksimum server.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections import Counter
from itertools import cycle

import httpx

# Pesan A, C, D, E dari docs/panduan-demo.md, ditambah satu pesan tanpa tautan. Tanpa "http".
PESAN = [
    "Selamat! Nomor Anda terpilih mendapat hadiah Rp50.000.000 dari program undian. "
    "Segera transfer biaya admin Rp500.000 ke rekening 1234567890 lalu hubungi 0812-0000-1111.",
    "Paket kamu tertahan. Pasang aplikasi kurir.apk dari link yang kami kirim untuk melihat "
    "foto paket.",
    "Besok rapat kelompok jam 10 di perpustakaan ya. Jangan lupa bawa laptop.",
    "Diskon 30% semua menu akhir pekan ini di kafe kami. Tunjukkan pesan ini ke kasir.",
    "Halo, rapat proyek dimajukan ke jam 9 pagi. Mohon konfirmasi kehadiran ya.",
]

BATAS_TOTAL_PERMINTAAN = 3000
BATAS_DURASI_TAHAP = 60.0
BATAS_KONKURENSI = 50


def persen(data: list[float], p: float) -> float:
    if not data:
        return 0.0
    urut = sorted(data)
    return urut[min(len(urut) - 1, int(round(p / 100 * (len(urut) - 1))))]


def ringkas(sampel: list[tuple[int, float]], lama: float) -> dict:
    """sampel: (status, latensi detik). Latensi dilaporkan per kelompok status (200 vs 429)."""
    status = Counter(s for s, _ in sampel)
    semua = [t * 1000 for _, t in sampel]
    ok = [t * 1000 for s, t in sampel if s == 200]
    n = len(sampel)
    return {
        "permintaan": n,
        "lama_detik": round(lama, 2),
        "req_per_detik": round(n / lama, 1) if lama > 0 else 0.0,
        "status": {str(k): v for k, v in sorted(status.items())},
        "persen_429": round(100 * status.get(429, 0) / n, 1) if n else 0.0,
        "p50_ms": round(persen(semua, 50), 1),
        "p95_ms": round(persen(semua, 95), 1),
        "p99_ms": round(persen(semua, 99), 1),
        "p50_ms_200": round(persen(ok, 50), 1),
        "p95_ms_200": round(persen(ok, 95), 1),
    }


class Anggaran:
    """Sisa permintaan global; mencegah total melebihi BATAS_TOTAL_PERMINTAAN."""

    def __init__(self, total: int) -> None:
        self.sisa = total

    def ambil(self) -> bool:
        if self.sisa <= 0:
            return False
        self.sisa -= 1
        return True


async def satu(klien: httpx.AsyncClient, metode: str, path: str, **kw) -> tuple[int, float, dict]:
    mulai = time.perf_counter()
    try:
        r = await klien.request(metode, path, **kw)
        return r.status_code, time.perf_counter() - mulai, dict(r.headers)
    except httpx.HTTPError:
        return 0, time.perf_counter() - mulai, {}  # 0 = galat jaringan/timeout


async def pekerja(klien, anggaran, selesai_pada, buat, sampel) -> None:
    while time.perf_counter() < selesai_pada and anggaran.ambil():
        metode, path, kw = buat()
        status, t, _ = await satu(klien, metode, path, **kw)
        sampel.append((status, t))


async def tahap(target, anggaran, konkurensi, durasi, buat, maks_permintaan=None) -> dict:
    konkurensi = max(1, min(konkurensi, BATAS_KONKURENSI))
    durasi = min(durasi, BATAS_DURASI_TAHAP)
    if maks_permintaan is not None:
        anggaran = Anggaran(min(anggaran.sisa, maks_permintaan))
    sampel: list[tuple[int, float]] = []
    batas = httpx.Limits(max_connections=konkurensi, max_keepalive_connections=konkurensi)
    async with httpx.AsyncClient(base_url=target, timeout=30, limits=batas) as klien:
        mulai = time.perf_counter()
        await asyncio.gather(
            *(pekerja(klien, anggaran, mulai + durasi, buat, sampel) for _ in range(konkurensi))
        )
        lama = time.perf_counter() - mulai
    hasil = ringkas(sampel, lama)
    hasil["konkurensi"] = konkurensi
    return hasil


def pembuat_get(path: str):
    return lambda: ("GET", path, {})


def pembuat_cek():
    pesan = cycle(PESAN)
    return lambda: ("POST", "/cek", {"data": {"teks": next(pesan)}})


async def skenario_baseline(target, anggaran, n, konkurensi) -> dict:
    keluaran = {}
    for path in ("/healthz", "/"):
        sampel: list[tuple[int, float]] = []
        sisa = Anggaran(min(n, anggaran.sisa))
        anggaran.sisa -= min(n, anggaran.sisa)
        batas = httpx.Limits(max_connections=konkurensi, max_keepalive_connections=konkurensi)
        async with httpx.AsyncClient(base_url=target, timeout=30, limits=batas) as klien:
            mulai = time.perf_counter()
            await asyncio.gather(
                *(
                    pekerja(klien, sisa, mulai + BATAS_DURASI_TAHAP, pembuat_get(path), sampel)
                    for _ in range(konkurensi)
                )
            )
            lama = time.perf_counter() - mulai
        hasil = ringkas(sampel, lama)
        hasil["konkurensi"] = konkurensi
        keluaran[f"GET {path}"] = hasil
    return keluaran


async def skenario_ratelimit(target, anggaran, maks=60) -> dict:
    """Satu klien, berurutan, sampai 429 pertama."""
    async with httpx.AsyncClient(base_url=target, timeout=30) as klien:
        buat = pembuat_cek()
        for i in range(1, maks + 1):
            if not anggaran.ambil():
                break
            metode, path, kw = buat()
            status, _, header = await satu(klien, metode, path, **kw)
            if status == 429:
                return {
                    "permintaan_ke": i,
                    "retry_after": header.get("retry-after"),
                    "catatan": "Semua permintaan dari satu IP: 429 menunjukkan pembatas "
                    "bekerja, bukan kapasitas maksimum.",
                }
    return {"permintaan_ke": None, "retry_after": None, "catatan": f"Tidak ada 429 dalam {maks}."}


async def skenario_cek_pesan(target, anggaran, tahapan, durasi, per_tahap) -> list[dict]:
    keluaran = []
    for c in tahapan:
        if anggaran.sisa <= 0:
            break
        keluaran.append(await tahap(target, anggaran, c, durasi, pembuat_cek(), per_tahap))
    return keluaran


def tabel(judul: str, baris: list[dict], kolom: list[str]) -> str:
    teks = [f"\n### {judul}\n", "| " + " | ".join(kolom) + " |", "|" + "---|" * len(kolom)]
    for b in baris:
        teks.append("| " + " | ".join(str(b.get(k, "")) for k in kolom) + " |")
    return "\n".join(teks)


async def utama(args) -> int:
    anggaran = Anggaran(min(args.maks_total, BATAS_TOTAL_PERMINTAAN))
    hasil: dict = {"target": args.target, "waktu": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    kolom = [
        "nama", "konkurensi", "permintaan", "req_per_detik", "p50_ms", "p95_ms", "p99_ms",
        "status", "persen_429",
    ]  # fmt: skip

    print(f"Target: {args.target}", file=sys.stderr)
    hasil["baseline"] = await skenario_baseline(
        args.target, anggaran, args.n, min(args.konkurensi, BATAS_KONKURENSI)
    )
    print(
        tabel(
            "a. Baseline",
            [{"nama": k, **v} for k, v in hasil["baseline"].items()],
            kolom,
        )
    )

    hasil["rate_limit"] = await skenario_ratelimit(args.target, anggaran)
    rl = hasil["rate_limit"]
    print(f"\n### c. Efek rate limit\n\n429 pertama pada permintaan ke-{rl['permintaan_ke']}.")
    print(f"Retry-After: {rl['retry_after']}. {rl['catatan']}")

    if rl["permintaan_ke"] is not None and args.tunggu_reset > 0:
        print(f"Menunggu {args.tunggu_reset} detik agar jendela pembatas reset...", file=sys.stderr)
        await asyncio.sleep(args.tunggu_reset)

    tahapan = [int(x) for x in args.tahap.split(",")]
    hasil["cek_pesan"] = await skenario_cek_pesan(
        args.target, anggaran, tahapan, args.durasi, args.maks_per_tahap
    )
    print(
        tabel(
            "b. POST /cek (pesan tanpa tautan)",
            [{"nama": "POST /cek", **v} for v in hasil["cek_pesan"]],
            [*kolom, "p50_ms_200", "p95_ms_200"],
        )
    )
    hasil["sisa_anggaran"] = anggaran.sisa

    if args.keluaran:
        with open(args.keluaran, "w", encoding="utf-8") as f:
            json.dump(hasil, f, indent=2, ensure_ascii=False)
        print(f"\nHasil JSON: {args.keluaran}", file=sys.stderr)
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--target", default="http://localhost:8000")
    p.add_argument("--keluaran", help="path berkas JSON hasil")
    p.add_argument("-n", type=int, default=300, help="permintaan per path baseline")
    p.add_argument("-c", "--konkurensi", type=int, default=10, help="konkurensi baseline")
    p.add_argument("--tahap", default="1,5,10,20", help="konkurensi bertahap untuk POST /cek")
    p.add_argument("--durasi", type=float, default=30, help="detik per tahap (maks 60)")
    p.add_argument("--maks-total", type=int, default=3000, help="total permintaan (maks 3000)")
    p.add_argument("--maks-per-tahap", type=int, default=300, help="permintaan maks per tahap b")
    p.add_argument("--tunggu-reset", type=int, default=65, help="jeda sebelum skenario b")
    return asyncio.run(utama(p.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
