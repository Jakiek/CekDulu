"""Skrip unduh dataset. TIDAK dijalankan otomatis oleh test maupun CI.

URL dan nama berkas diberikan lewat argumen; skrip ini tidak memuat URL dataset apa pun.
Pemilik repo menjalankannya sendiri setelah lisensi dikonfirmasi (lihat `LISENSI.md`):

    python ml/data/unduh.py --url https://contoh.example/data.zip --keluaran ml/data/raw/data.zip

Perlindungan: hanya http/https (juga untuk setiap redirect), batas ukuran `MAKS_BYTE` (unduhan
dihentikan dan berkas sementara `.part` dihapus bila terlewati), `.part` dibersihkan di semua
jalur gagal, dan SHA-256 hasil dicetak. Gunakan `--sha256` jika ada checksum yang diketahui.
Skrip ini alat lokal pemilik, bukan jalur request pengguna, jadi tidak melewati pelindung SSRF
aplikasi. Berkas hasil unduhan adalah data tidak tepercaya: buka di direktori terpisah dan baca
isinya sebelum dipakai.
"""

import argparse
import hashlib
import http.client
import sys
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

SKEMA_DIIZINKAN = ("http", "https")
# Batas ukuran unduhan: arahan orchestrator (50 MB, dibaca sebagai 50 x 1024 x 1024 byte).
MAKS_BYTE = 50 * 1024 * 1024
UKURAN_BLOK = 1024 * 1024
# [placeholder: timeout unduhan dalam detik; tidak ada sumber di brief atau rancangan]
TIMEOUT_DETIK = 30


def validasi_url(url: str) -> str:
    """Terima hanya http/https dengan host; tolak `file://`, `ftp://`, dan sejenisnya."""
    hasil = urlparse(url)
    if hasil.scheme not in SKEMA_DIIZINKAN or not hasil.hostname:
        raise ValueError(f"URL harus http atau https dengan host: {url!r}")
    return url


class PengalihAman(urllib.request.HTTPRedirectHandler):
    """Tolak redirect ke skema selain http/https (mis. `file://`, `ftp://`)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validasi_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def hitung_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as berkas:
        for blok in iter(lambda: berkas.read(UKURAN_BLOK), b""):
            h.update(blok)
    return h.hexdigest()


def pastikan_checksum(path: Path, sha256_diharapkan: str | None) -> None:
    if sha256_diharapkan is None:
        return
    nyata = hitung_sha256(path)
    if nyata != sha256_diharapkan.lower():
        raise ValueError(f"SHA-256 tidak cocok: diharapkan {sha256_diharapkan}, nyata {nyata}")


def _buka_url(url: str) -> Any:  # pragma: no cover
    return urllib.request.build_opener(PengalihAman).open(url, timeout=TIMEOUT_DETIK)


def unduh(
    url: str,
    tujuan: Path,
    sha256: str | None = None,
    buka: Callable[[str], Any] = _buka_url,
    maks_byte: int = MAKS_BYTE,
) -> Path:
    """Unduh `url` ke `tujuan` (tidak menimpa berkas yang ada), lalu cek checksum.

    `buka` dapat diganti di test agar tidak memakai jaringan. Berkas `.part` selalu dihapus
    bila unduhan gagal dengan alasan apa pun.
    """
    validasi_url(url)
    if tujuan.exists():
        raise FileExistsError(f"{tujuan} sudah ada; hapus dulu jika ingin mengunduh ulang")
    tujuan.parent.mkdir(parents=True, exist_ok=True)
    sementara = tujuan.with_name(tujuan.name + ".part")
    berhasil = False
    try:
        with buka(url) as respons:
            panjang = respons.headers.get("Content-Length")
            if panjang and panjang.isdigit() and int(panjang) > maks_byte:
                raise ValueError(f"ukuran {panjang} byte melebihi batas {maks_byte} byte")
            total = 0
            with open(sementara, "wb") as keluar:
                while blok := respons.read(UKURAN_BLOK):
                    total += len(blok)
                    if total > maks_byte:
                        raise ValueError(f"unduhan melebihi batas {maks_byte} byte; dihentikan")
                    keluar.write(blok)
        pastikan_checksum(sementara, sha256)
        sementara.rename(tujuan)
        berhasil = True
    finally:
        if not berhasil:
            sementara.unlink(missing_ok=True)
    return tujuan


def buat_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Unduh dataset ke ml/data/raw/.")
    parser.add_argument("--url", required=True)
    parser.add_argument("--keluaran", required=True, type=Path)
    parser.add_argument("--sha256", default=None)
    return parser


def main(argv: list[str] | None = None, buka: Callable[[str], Any] = _buka_url) -> int:
    args = buat_parser().parse_args(argv)
    try:
        tujuan = unduh(args.url, args.keluaran, args.sha256, buka=buka)
    except (ValueError, OSError, http.client.HTTPException) as galat:
        print(f"GAGAL: {galat}", file=sys.stderr)
        return 2
    print(f"Tersimpan: {tujuan}")
    print(f"SHA-256: {hitung_sha256(tujuan)}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
