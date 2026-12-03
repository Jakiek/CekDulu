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
