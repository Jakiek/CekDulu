"""Login Admin dan CLI pembuat admin dengan PostgreSQL sungguhan (tabel `admin`, migrasi 0001)."""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.models import Admin
from app.routes.admin import NAMA_COOKIE_SESI
from app.services import admin as layanan
from app.tugas import buat_admin
from tests.integrasi.conftest import klien_baru

KUNCI = "k" * 40
PASSWORD = "kata-sandi-uji-123"  # noqa: S105 (nilai uji)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv(layanan.NAMA_ENV_KUNCI, KUNCI)
    monkeypatch.delenv("COOKIE_SECURE", raising=False)


@pytest.fixture(autouse=True)
async def _bersihkan_admin(fabrik) -> AsyncIterator[None]:
    yield
    async with fabrik() as s:
        await s.execute(delete(Admin))
        await s.commit()


async def _buat(fabrik, username="budi", password=PASSWORD) -> bool:
    async with fabrik() as s:
        return await layanan.simpan_admin(s, username, password)


async def _baris(fabrik) -> list[Admin]:
    async with fabrik() as s:
        return list((await s.scalars(select(Admin).order_by(Admin.id))).all())


async def _masuk(c: httpx.AsyncClient, username="budi", password=PASSWORD) -> httpx.Response:
    html = (await c.get("/admin/masuk")).text
    token = re.search(r'name="csrf" value="([^"]+)"', html).group(1)
    return await c.post(
        "/admin/masuk", data={"csrf": token, "username": username, "password": password}
    )


# ------------------------------------------------------------------ login ke DB nyata


async def test_alur_masuk_beranda_keluar(klien, fabrik):
    assert await _buat(fabrik) is True
    assert (await klien.get("/admin")).status_code == 303
    r = await _masuk(klien)
    assert r.status_code == 303
    b = await klien.get("/admin")
    assert b.status_code == 200 and "budi" in b.text
    token = re.search(r'name="csrf" value="([^"]+)"', b.text).group(1)
    k = await klien.post("/admin/keluar", data={"csrf": token})
    assert k.status_code == 303
    assert (await klien.get("/admin")).status_code == 303


async def test_password_disimpan_sebagai_argon2id_bukan_teks(fabrik):
    await _buat(fabrik)
    (admin,) = await _baris(fabrik)
    assert admin.password_hash.startswith("$argon2id$")
    assert PASSWORD not in admin.password_hash
    assert layanan.HASHER.verify(admin.password_hash, PASSWORD)


async def test_username_unik_di_db(fabrik):
    await _buat(fabrik)
    async with fabrik() as s:
        s.add(Admin(username="budi", password_hash="x"))  # noqa: S106
        with pytest.raises(IntegrityError):
            await s.commit()


async def test_ganti_password_lewat_simpan_admin_mencabut_sesi_lama(klien, fabrik):
    await _buat(fabrik)
    assert (await _masuk(klien)).status_code == 303
    cookie = klien.cookies.get(NAMA_COOKIE_SESI, path="/admin")
    assert (await klien.get("/admin")).status_code == 200
    assert await _buat(fabrik, "budi", "password-baru-98765") is False  # diperbarui
    r = await klien.get("/admin", headers={"Cookie": f"{NAMA_COOKIE_SESI}={cookie}"})
    assert r.status_code == 303
    assert len(await _baris(fabrik)) == 1


async def test_admin_dihapus_dari_db_mencabut_sesi(klien, fabrik):
    await _buat(fabrik)
    assert (await _masuk(klien)).status_code == 303
    async with fabrik() as s:
        await s.execute(delete(Admin))
        await s.commit()
    assert (await klien.get("/admin")).status_code == 303


async def test_login_admin_lain_tidak_memberi_akses_sebagai_admin_pertama(klien, fabrik):
    await _buat(fabrik, "budi")
    await _buat(fabrik, "sari", "sandi-lain-sari-456")
    assert (await _masuk(klien, "sari", "sandi-lain-sari-456")).status_code == 303
    assert "sari" in (await klien.get("/admin")).text


async def test_rehash_otomatis_ke_db(klien, fabrik):
    from argon2 import PasswordHasher

    lemah = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
    async with fabrik() as s:
        s.add(Admin(username="budi", password_hash=lemah.hash(PASSWORD)))
        await s.commit()
    lama = (await _baris(fabrik))[0].password_hash
    assert (await _masuk(klien)).status_code == 303
    baru = (await _baris(fabrik))[0].password_hash
    assert baru != lama and not layanan.HASHER.check_needs_rehash(baru)
    assert (await klien.get("/admin")).status_code == 200


async def test_dua_klien_berbeda_tidak_berbagi_sesi(aplikasi, fabrik):
    await _buat(fabrik)
    async with klien_baru(aplikasi) as a, klien_baru(aplikasi) as b:
        assert (await _masuk(a)).status_code == 303
        assert (await a.get("/admin")).status_code == 200
        assert (await b.get("/admin")).status_code == 303


# ------------------------------------------------------------------ CLI


@pytest.fixture
def cli_db(fabrik, monkeypatch):
    """Arahkan CLI ke DB uji (engine sama dengan fixture; dispose-nya dilewati)."""

    async def dispose() -> None:
        return None

    monkeypatch.setattr(buat_admin, "pabrik_sesi", lambda: fabrik)
    monkeypatch.setattr(buat_admin, "ambil_engine", lambda: SimpleNamespace(dispose=dispose))
    return fabrik


async def _jalankan_cli(*argv: str) -> int:
    # `main` memakai asyncio.run(), jadi dijalankan di thread dengan event loop sendiri.
    return await asyncio.to_thread(buat_admin.main, list(argv))


async def test_cli_membuat_admin_dari_env_tanpa_membocorkan_password(cli_db, monkeypatch, capsys):
    monkeypatch.setenv(buat_admin.NAMA_ENV_PASSWORD, PASSWORD)
    assert await _jalankan_cli("--username", "Budi") == 0
    keluar = capsys.readouterr()
    assert "budi" in keluar.out and "dibuat" in keluar.out
    assert PASSWORD not in keluar.out + keluar.err and "argon2" not in keluar.out + keluar.err
    (admin,) = await _baris(cli_db)
    assert admin.username == "budi" and admin.password_hash.startswith("$argon2id$")
    assert PASSWORD not in admin.password_hash
    # Variabel lingkungan dihapus dari proses setelah dibaca.
    import os

    assert buat_admin.NAMA_ENV_PASSWORD not in os.environ


@pytest.mark.parametrize("password", ["pendek", "x" * (layanan.PASSWORD_MIN - 1)])
async def test_cli_menolak_password_pendek(cli_db, monkeypatch, capsys, password):
    monkeypatch.setenv(buat_admin.NAMA_ENV_PASSWORD, password)
    assert await _jalankan_cli("--username", "budi") == 2
    keluar = capsys.readouterr()
    assert "minimal 12" in keluar.err
    assert password not in keluar.out + keluar.err
    assert await _baris(cli_db) == []


async def test_cli_menolak_username_tidak_valid(cli_db, monkeypatch, capsys):
    monkeypatch.setenv(buat_admin.NAMA_ENV_PASSWORD, PASSWORD)
    assert await _jalankan_cli("--username", "bu di") == 2
    assert "Username" in capsys.readouterr().err
    assert await _baris(cli_db) == []


async def test_cli_memperbarui_password_dan_mencabut_sesi_lama(cli_db, klien, monkeypatch, capsys):
    monkeypatch.setenv(buat_admin.NAMA_ENV_PASSWORD, PASSWORD)
    assert await _jalankan_cli("--username", "budi") == 0
    assert (await _masuk(klien)).status_code == 303
    cookie = klien.cookies.get(NAMA_COOKIE_SESI, path="/admin")
    hash_lama = (await _baris(cli_db))[0].password_hash

    monkeypatch.setenv(buat_admin.NAMA_ENV_PASSWORD, "password-baru-98765")
    assert await _jalankan_cli("--username", "budi") == 0
    assert "diperbarui" in capsys.readouterr().out
    (admin,) = await _baris(cli_db)
    assert admin.password_hash != hash_lama
    r = await klien.get("/admin", headers={"Cookie": f"{NAMA_COOKIE_SESI}={cookie}"})
    assert r.status_code == 303  # sesi lama tercabut
    assert (await _masuk(klien, "budi", PASSWORD)).status_code == 401
    assert (await _masuk(klien, "budi", "password-baru-98765")).status_code == 303


async def test_cli_membaca_getpass_dua_kali_dan_menolak_beda(cli_db, monkeypatch, capsys):
    monkeypatch.delenv(buat_admin.NAMA_ENV_PASSWORD, raising=False)
    jawaban = iter([PASSWORD, "tidak-sama-dengan-awal"])
    monkeypatch.setattr(buat_admin.getpass, "getpass", lambda prompt="": next(jawaban))
    assert await _jalankan_cli("--username", "budi") == 2
    assert "tidak sama" in capsys.readouterr().err
    assert await _baris(cli_db) == []

    jawaban = iter([PASSWORD, PASSWORD])
    assert await _jalankan_cli("--username", "budi") == 0
    assert len(await _baris(cli_db)) == 1


@pytest.mark.parametrize(
    "argv",
    [
        ["--username", "budi", "--password", "rahasia-rahasia-1"],
        ["--username", "budi", "--password=rahasia-rahasia-1"],
        ["--username", "budi", "--pass", "rahasia-rahasia-1"],  # singkatan tak diterima
        ["--username", "budi", "rahasia-rahasia-1"],
    ],
)
def test_cli_tidak_menerima_password_lewat_argumen_dan_tidak_mengulangnya(capsys, argv):
    assert buat_admin.main(argv) == 2
    keluar = capsys.readouterr()
    assert "rahasia-rahasia-1" not in keluar.out + keluar.err
    assert "tidak dikenal" in keluar.err
