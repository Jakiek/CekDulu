"""Konfigurasi dari variabel lingkungan."""

import os


def database_url() -> str:
    """URL database untuk SQLAlchemy dengan driver psycopg 3."""
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("Variabel lingkungan DATABASE_URL belum diatur.")
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url.removeprefix("postgresql://")
    return url


def demo_aktif() -> bool:
    """True hanya bila ``DEMO_MODE=1`` persis; nilai lain (kosong, ``0``, ``true``) berarti mati.

    Dibaca saat startup oleh ``app.main.pasang_rute_demo``: route demo tidak terdaftar sama
    sekali bila mati. Mengubah nilainya butuh restart aplikasi.
    """
    return os.environ.get("DEMO_MODE", "") == "1"
