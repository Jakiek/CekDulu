"""Pembaca QR di proses anak: tenggat keras, batas memori, antrean, dan lingkungan anak.

Latar: satu PNG berukuran 1-2 KB berisi kisi pola mirip penanda sudut QR membuat detektor
OpenCV berjalan puluhan detik dengan memori ratusan MB, dan panggilan native itu tidak bisa
dibatalkan dari thread. Karena itu pembacaan dijalankan di proses anak yang bisa dibunuh.
"""

from __future__ import annotations

import asyncio
import os
import resource
import signal
import subprocess
import sys
import textwrap
import threading
import time

import pytest

from app.services import gambar_qr
from app.services.gambar_qr import (
    GambarDitolak,
    PemeriksaanGambarPenuh,
    periksa_gambar,
    tutup_pekerja,
)
from tests.keamanan.gambar_uji import URL_UJI, buat_qr, ke_bytes, png_kisi_penanda

PNG_QR = ke_bytes(buat_qr(URL_UJI), "PNG")


@pytest.fixture(autouse=True)
def pekerja_bersih():
    """Setiap test mulai dan berakhir tanpa proses anak sisa (termasuk anak palsu)."""
    tutup_pekerja()
    yield
    tutup_pekerja()


@pytest.fixture
def proses_dibuat(monkeypatch) -> list[subprocess.Popen]:
    """Catat semua proses anak yang dibuat supaya test bisa memastikan mereka benar-benar mati."""
    dibuat: list[subprocess.Popen] = []
    asli = gambar_qr._buat_pekerja

    def catat():
        pekerja = asli()
        dibuat.append(pekerja.proc)
        return pekerja

    monkeypatch.setattr(gambar_qr, "_buat_pekerja", catat)
    return dibuat


def pekerja_palsu(monkeypatch, kode: str) -> None:
    """Ganti anak dengan skrip kecil: menyatakan siap, lalu berperilaku sesuai `kode`."""
    skrip = (
        "import os, struct, sys, time\n"
        'os.write(1, struct.pack(">I", 1) + b"R")\n'
        'n = struct.unpack(">I", sys.stdin.buffer.read(4))[0]\n'
        "sys.stdin.buffer.read(n)\n" + textwrap.dedent(kode)
    )
    monkeypatch.setattr(gambar_qr, "_perintah_pekerja", lambda: [sys.executable, "-c", skrip])


def mati(proc: subprocess.Popen) -> bool:
    return proc.poll() is not None


# --- Dasar -------------------------------------------------------------------------------------


async def test_anak_dipakai_ulang_antar_unggahan(proses_dibuat):
    assert await periksa_gambar(PNG_QR) == [URL_UJI]
    assert await periksa_gambar(PNG_QR) == [URL_UJI]
    assert len(proses_dibuat) == 1
    assert not mati(proses_dibuat[0])


async def test_penolakan_dari_anak_diteruskan_dan_anak_tetap_hidup(proses_dibuat):
    with pytest.raises(GambarDitolak) as info:
        await periksa_gambar(b"%PDF-1.4 bukan gambar")
    assert info.value.kode == "bukan_gambar"
    assert await periksa_gambar(PNG_QR) == [URL_UJI]
    assert len(proses_dibuat) == 1  # penolakan bukan alasan membunuh anak


async def test_terlalu_besar_dan_kosong_ditolak_tanpa_menyentuh_anak(proses_dibuat):
    with pytest.raises(GambarDitolak) as info:
        await periksa_gambar(b"\x00" * (gambar_qr.BATAS_GAMBAR_BYTE + 1))
    assert info.value.kode == "terlalu_besar"
    with pytest.raises(GambarDitolak) as info:
        await periksa_gambar(b"")
    assert info.value.kode == "bukan_gambar"
    assert proses_dibuat == []


async def test_gambar_tipis_lewat_anak_ditolak_bukan_500(proses_dibuat):
    tipis = ke_bytes(gambar_qr.Image.new("L", (25, 400_000), 255), "PNG")
    with pytest.raises(GambarDitolak) as info:
        await periksa_gambar(tipis)
    assert info.value.kode == "bentuk_tidak_wajar"
    assert await periksa_gambar(PNG_QR) == [URL_UJI]  # anak yang sama masih sehat
    assert len(proses_dibuat) == 1


# --- Serangan waktu dan memori ----------------------------------------------------------------


async def test_kisi_penanda_selesai_dalam_tenggat_dan_anak_mati(proses_dibuat):
    kisi = png_kisi_penanda(30)
    assert len(kisi) < 20_000  # belasan KB, sesuai laporan tinjauan kode
    mulai = time.monotonic()
    assert await periksa_gambar(kisi) == []
    lama = time.monotonic() - mulai
    assert lama < gambar_qr.TENGGAT_DEKODE_DETIK + 3, f"{lama:.1f} detik"
    assert lama < 8
    (anak,) = proses_dibuat
    assert mati(anak), "proses anak harus dibunuh"
    # Setelah itu pembaca pulih dengan proses baru.
    assert await periksa_gambar(PNG_QR) == [URL_UJI]
    assert len(proses_dibuat) == 2 and not mati(proses_dibuat[1])


async def test_anak_sungguhan_dibatasi_memori_berkas_dan_core_dump(proses_dibuat):
    assert await periksa_gambar(PNG_QR) == [URL_UJI]
    batas = {}
    for baris in open(f"/proc/{proses_dibuat[0].pid}/limits"):  # noqa: SIM115
        nama, _, sisa = baris.partition("  ")
        batas[nama.strip()] = sisa.split()[0]
    assert batas["Max address space"] != "unlimited"
    assert batas["Max file size"] == "0"
    assert batas["Max core file size"] == "0"


def test_batas_memori_anak_membuat_alokasi_besar_gagal():
    kode = (
        "import numpy as np\n"
        "from app.services.pekerja_qr import batasi_sumber_daya\n"
        "batasi_sumber_daya(64 * 1024 * 1024)\n"
        "try:\n"
        "    np.ones(300 * 1024 * 1024, np.uint8)\n"
        "except MemoryError:\n"
        "    print('MemoryError')\n"
    )
    proses = subprocess.run(  # noqa: S603
        [sys.executable, "-c", kode],
        env=gambar_qr._lingkungan_pekerja(),
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert proses.stdout.strip() == b"MemoryError", proses.stderr


async def test_kehabisan_memori_opencv_menghentikan_seluruh_pembacaan(monkeypatch):
    """Galat memori tidak ditelan menjadi 'coba skala berikutnya'."""
    import cv2

    percobaan = []

    def habis_memori(detektor, citra):
        percobaan.append(1)
        raise cv2.error("error: (-4:Insufficient memory) buatan")

    monkeypatch.setattr(gambar_qr, "_coba_baca", habis_memori)
    assert gambar_qr.baca_qr(gambar_qr.Image.new("L", (3000, 2000), 255)) == []
    assert len(percobaan) == 1


async def test_tenggat_keras_membunuh_anak_yang_macet(monkeypatch, proses_dibuat):
    pekerja_palsu(monkeypatch, "time.sleep(60)")
    monkeypatch.setattr(gambar_qr, "TENGGAT_DEKODE_DETIK", 0.5)
    mulai = time.monotonic()
    assert await periksa_gambar(PNG_QR) == []
    assert time.monotonic() - mulai < 3
    (anak,) = proses_dibuat  # satu saja: timeout tidak diulang dengan anak baru
    assert mati(anak)
    assert anak.returncode == -signal.SIGKILL


async def test_anak_yang_mati_mendadak_tidak_menjatuhkan_permintaan(monkeypatch, proses_dibuat):
    asli = gambar_qr._perintah_pekerja
    pekerja_palsu(monkeypatch, "os._exit(3)")
    assert await periksa_gambar(PNG_QR) == []
    assert (
        len(proses_dibuat) == 1
    )  # mati karena permintaan ini: tidak diulang (bukan "mati sebelum dipakai")
    monkeypatch.setattr(gambar_qr, "_perintah_pekerja", asli)
    assert await periksa_gambar(PNG_QR) == [URL_UJI]  # pulih dengan proses baru
    assert len(proses_dibuat) == 2


async def test_balasan_sampah_dari_anak_diabaikan_dan_anak_diganti(monkeypatch, proses_dibuat):
    pekerja_palsu(monkeypatch, 'os.write(1, struct.pack(">I", 5) + b"Zxxxx"); time.sleep(60)')
    assert await periksa_gambar(PNG_QR) == []
    assert mati(proses_dibuat[0])


async def test_balasan_json_bukan_daftar_teks_ditolak(monkeypatch, proses_dibuat):
    pekerja_palsu(monkeypatch, 'os.write(1, struct.pack(">I", 6) + b"O{\\"a\\"}"); time.sleep(60)')
    assert await periksa_gambar(PNG_QR) == []
    assert mati(proses_dibuat[0])


async def test_anak_yang_gagal_start_menjadi_galat_server_bukan_tidak_terbaca(monkeypatch):
    monkeypatch.setattr(gambar_qr, "_perintah_pekerja", lambda: [sys.executable, "-c", "pass"])
    with pytest.raises(RuntimeError):
        await periksa_gambar(PNG_QR)


# --- Anak tidak mewarisi rahasia dan tidak menulis berkas -------------------------------------


def test_lingkungan_anak_tidak_membawa_rahasia(monkeypatch):
    for nama in ("DATABASE_URL", "AZURE_CLIENT_SECRET", "COSMOS_CONNECTION_STRING", "SECRET_KEY"):
        monkeypatch.setenv(nama, "rahasia")
    lingkungan = gambar_qr._lingkungan_pekerja()
    assert not {k for k in lingkungan if "SECRET" in k or "URL" in k or "CONNECTION" in k}
    assert "rahasia" not in lingkungan.values()
    assert lingkungan["PYTHONDONTWRITEBYTECODE"] == "1"


async def test_anak_sungguhan_tidak_melihat_variabel_rahasia(monkeypatch, proses_dibuat):
    monkeypatch.setenv("DATABASE_URL", "postgresql://rahasia")
    assert await periksa_gambar(PNG_QR) == [URL_UJI]
    isi = open(f"/proc/{proses_dibuat[0].pid}/environ", "rb").read()  # noqa: SIM115
    assert b"DATABASE_URL" not in isi and b"rahasia" not in isi


def test_anak_tidak_bisa_menulis_berkas_dan_tidak_membuat_core_dump(tmp_path):
    sasaran = tmp_path / "keluar.bin"
    kode = (
        "from app.services.pekerja_qr import batasi_sumber_daya\n"
        "batasi_sumber_daya(1 << 30)\n"
        f"f = open({str(sasaran)!r}, 'wb'); f.write(b'x' * 1000); f.flush()\n"
    )
    proses = subprocess.run(  # noqa: S603
        [sys.executable, "-c", kode],
        env=gambar_qr._lingkungan_pekerja(),
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert proses.returncode != 0 and b"File too large" in proses.stderr  # EFBIG
    assert sasaran.stat().st_size == 0


# --- Antrean: dibatasi, menunggu di event loop, tidak menghabiskan thread bawaan --------------


@pytest.fixture
def pembaca_lambat(monkeypatch):
    """Pembacaan palsu yang butuh waktu, tanpa proses anak, untuk menguji antrean."""
    keadaan = {"aktif": 0, "puncak": 0, "durasi": 0.4}
    kunci = threading.Lock()

    def lambat(data: bytes) -> list[str]:
        with kunci:
            keadaan["aktif"] += 1
            keadaan["puncak"] = max(keadaan["puncak"], keadaan["aktif"])
        time.sleep(keadaan["durasi"])
        with kunci:
            keadaan["aktif"] -= 1
        return ["ok"]

    monkeypatch.setattr(gambar_qr, "_periksa_di_pekerja", lambda data: lambat(data))
    return keadaan


async def test_antrean_penuh_503_segera_dan_pemrosesan_dibatasi(pembaca_lambat):
    n_total = gambar_qr.MAKS_DEKODE_BERSAMAAN + gambar_qr.MAKS_ANTREAN + 3
    tugas = [asyncio.create_task(periksa_gambar(PNG_QR)) for _ in range(n_total)]
    hasil = await asyncio.gather(*tugas, return_exceptions=True)
    penuh = [h for h in hasil if isinstance(h, PemeriksaanGambarPenuh)]
    sukses = [h for h in hasil if h == ["ok"]]
    assert len(penuh) == 3
    assert len(sukses) == n_total - 3
    assert pembaca_lambat["puncak"] <= gambar_qr.MAKS_DEKODE_BERSAMAAN


async def test_menunggu_terlalu_lama_503(monkeypatch, pembaca_lambat):
    monkeypatch.setattr(gambar_qr, "TENGGAT_ANTRE_DETIK", 0.1)
    pembaca_lambat["durasi"] = 0.8
    penuh_n = gambar_qr.MAKS_DEKODE_BERSAMAAN
    tugas = [asyncio.create_task(periksa_gambar(PNG_QR)) for _ in range(penuh_n)]
    await asyncio.sleep(0.05)  # semua slot terpakai
    mulai = time.monotonic()
    with pytest.raises(PemeriksaanGambarPenuh):
        await periksa_gambar(PNG_QR)
    assert time.monotonic() - mulai < 0.5
    assert await asyncio.gather(*tugas) == [["ok"]] * penuh_n


async def test_slot_dilepas_setelah_penuh_dan_setelah_galat(monkeypatch, pembaca_lambat):
    pembaca_lambat["durasi"] = 0.05
    n = gambar_qr.MAKS_DEKODE_BERSAMAAN
    for _ in range(3):  # beberapa putaran: slot yang bocor akan membuat putaran berikutnya macet
        assert await asyncio.gather(*(periksa_gambar(PNG_QR) for _ in range(n))) == [["ok"]] * n

    def galat(data):
        raise RuntimeError("galat buatan")

    monkeypatch.setattr(gambar_qr, "_periksa_di_pekerja", galat)
    for _ in range(n + 2):
        with pytest.raises(RuntimeError):
            await periksa_gambar(PNG_QR)
    monkeypatch.setattr(gambar_qr, "_periksa_di_pekerja", lambda d: ["lagi"])
    assert await periksa_gambar(PNG_QR) == ["lagi"]


async def test_antrean_tidak_menghabiskan_thread_bawaan(pembaca_lambat):
    """Dulu semaphore ditunggu di dalam thread sehingga `/cek` (to_thread) ikut macet."""
    pembaca_lambat["durasi"] = 1.0
    tugas = [
        asyncio.create_task(periksa_gambar(PNG_QR))
        for _ in range(gambar_qr.MAKS_DEKODE_BERSAMAAN + gambar_qr.MAKS_ANTREAN)
    ]
    await asyncio.sleep(0.1)
    mulai = time.monotonic()
    # Kerja lain di thread bawaan harus selesai segera walau antrean penuh.
    hasil = await asyncio.gather(*(asyncio.to_thread(lambda i=i: i) for i in range(20)))
    assert hasil == list(range(20)) and time.monotonic() - mulai < 0.3
    nama = {t.name for t in threading.enumerate() if t.name.startswith("pembaca-qr")}
    assert len(nama) <= gambar_qr.MAKS_DEKODE_BERSAMAAN
    for t in tugas:
        t.cancel()
    await asyncio.gather(*tugas, return_exceptions=True)
    await asyncio.sleep(1.2)  # biarkan thread selesai sebelum fixture menutup


async def test_pembatalan_klien_tidak_membocorkan_slot(pembaca_lambat):
    pembaca_lambat["durasi"] = 0.3
    n = gambar_qr.MAKS_DEKODE_BERSAMAAN
    tugas = [asyncio.create_task(periksa_gambar(PNG_QR)) for _ in range(n)]
    await asyncio.sleep(0.05)
    for t in tugas:
        t.cancel()
    await asyncio.gather(*tugas, return_exceptions=True)
    await asyncio.sleep(0.5)  # thread tuntas -> slot dilepas
    assert await asyncio.gather(*(periksa_gambar(PNG_QR) for _ in range(n))) == [["ok"]] * n


# --- temuan tinjauan kode putaran 2: fd >= 1024, anak yatim, balasan basi, daur ulang ---


@pytest.fixture
def fd_tinggi():
    """Buka fd sampai nomor di atas 1024, batas `select.select`."""
    lunak, keras = resource.getrlimit(resource.RLIMIT_NOFILE)
    target = 1300
    if lunak != resource.RLIM_INFINITY and lunak < target:
        if keras != resource.RLIM_INFINITY and keras < target:
            pytest.skip("batas fd terlalu rendah untuk uji ini")
        resource.setrlimit(resource.RLIMIT_NOFILE, (target + 100, keras))
    terbuka = []
    try:
        while True:
            fd = os.open(os.devnull, os.O_RDONLY)
            terbuka.append(fd)
            if fd > 1100:
                break
        yield terbuka
    finally:
        for fd in terbuka:
            os.close(fd)
        if lunak != resource.RLIM_INFINITY:
            resource.setrlimit(resource.RLIMIT_NOFILE, (lunak, keras))


async def test_fd_di_atas_1024_tetap_berfungsi(fd_tinggi, proses_dibuat):
    assert max(fd_tinggi) > 1024
    assert await periksa_gambar(PNG_QR) == [URL_UJI]
    (pekerja,) = gambar_qr._KOLAM._menganggur
    assert pekerja._fd_baca > 1024 and pekerja._fd_tulis > 1024, "uji harus memakai fd tinggi"
    with pytest.raises(GambarDitolak):
        await periksa_gambar(b"bukan gambar")


async def test_galat_tak_terduga_saat_membaca_tidak_meninggalkan_anak_yatim(
    monkeypatch, proses_dibuat
):
    def meledak(self, n, batas_waktu):
        raise ValueError("file descriptor cannot be a negative integer")

    monkeypatch.setattr(gambar_qr._Pekerja, "_baca", meledak)
    with pytest.raises(ValueError):
        await periksa_gambar(PNG_QR)
    (anak,) = proses_dibuat
    assert mati(anak)
    assert gambar_qr._KOLAM._semua == set() and gambar_qr._KOLAM._menganggur == []


async def test_galat_tak_terduga_saat_menulis_tidak_meninggalkan_anak_yatim(
    monkeypatch, proses_dibuat
):
    assert await periksa_gambar(PNG_QR) == [URL_UJI]  # anak hidup dan sudah siap

    def meledak(self, isi, batas_waktu):
        raise ValueError("galat buatan")

    monkeypatch.setattr(gambar_qr._Pekerja, "_tulis", meledak)
    with pytest.raises(ValueError):
        await periksa_gambar(PNG_QR)
    assert all(mati(p) for p in proses_dibuat)
    assert gambar_qr._KOLAM._semua == set()


async def test_anak_didaur_ulang_setelah_sekian_permintaan(monkeypatch, proses_dibuat):
    monkeypatch.setattr(gambar_qr, "DAUR_ULANG_PERMINTAAN", 3)
    for _ in range(3):
        assert await periksa_gambar(PNG_QR) == [URL_UJI]
    assert len(proses_dibuat) == 1 and mati(proses_dibuat[0])  # permintaan ke-3 menutupnya
    assert await periksa_gambar(PNG_QR) == [URL_UJI]
    assert len(proses_dibuat) == 2 and not mati(proses_dibuat[1])


async def test_dua_bingkai_balasan_membuat_anak_dibuang(monkeypatch, proses_dibuat):
    pekerja_palsu(
        monkeypatch,
        'b = b"O[\\"a\\"]"\nos.write(1, (struct.pack(">I", len(b)) + b) * 2); time.sleep(60)',
    )
    assert await periksa_gambar(PNG_QR) == []
    assert mati(proses_dibuat[0])


async def test_balasan_basi_yang_datang_belakangan_membuat_anak_diganti(monkeypatch, proses_dibuat):
    pekerja_palsu(
        monkeypatch,
        'b = b"O[\\"a\\"]"\n'
        'os.write(1, struct.pack(">I", len(b)) + b)\n'
        'time.sleep(0.3); os.write(1, struct.pack(">I", 2) + b"O[")\n'
        "time.sleep(60)",
    )
    assert await periksa_gambar(PNG_QR) == ["a"]  # balasan sah; anak masuk kolam
    await asyncio.sleep(0.6)  # bingkai basi tiba setelahnya
    assert await periksa_gambar(PNG_QR) == [
        "a"
    ]  # pra-periksa menolak anak lama, anak baru melayani
    assert len(proses_dibuat) == 2 and mati(proses_dibuat[0])


async def test_anak_yang_mati_sebelum_dipakai_diganti_sekali(monkeypatch, proses_dibuat):
    assert await periksa_gambar(PNG_QR) == [URL_UJI]
    (pekerja,) = gambar_qr._KOLAM._menganggur
    pekerja.proc.kill()
    pekerja.proc.wait()
    # Pura-pura masih sehat supaya lolos pemeriksaan awal: yang gagal adalah penulisan.
    monkeypatch.setattr(pekerja, "hidup", lambda: True)
    monkeypatch.setattr(pekerja, "ada_data_masuk", lambda: False)
    assert await periksa_gambar(PNG_QR) == [URL_UJI]
    assert len(proses_dibuat) == 2 and not mati(proses_dibuat[1])


async def test_anak_yang_terus_mati_sebelum_dipakai_tidak_diulang_tanpa_batas(
    monkeypatch, proses_dibuat
):
    pekerja_palsu(monkeypatch, "pass")  # siap, membaca permintaan, lalu keluar tanpa balasan
    monkeypatch.setattr(gambar_qr._Pekerja, "hidup", lambda self: True)
    monkeypatch.setattr(gambar_qr._Pekerja, "ada_data_masuk", lambda self: False)
    # Anak yang mati setelah membaca permintaan bukan "mati sebelum dipakai": tidak diulang.
    assert await periksa_gambar(PNG_QR) == []
    assert len(proses_dibuat) == 1


async def test_tutup_saat_permintaan_berjalan_tidak_menimbulkan_galat_fd(
    monkeypatch, proses_dibuat
):
    pekerja_palsu(monkeypatch, "time.sleep(60)")
    monkeypatch.setattr(gambar_qr, "TENGGAT_DEKODE_DETIK", 30)
    tugas = asyncio.create_task(periksa_gambar(PNG_QR))
    await asyncio.sleep(0.5)  # thread sudah menunggu balasan
    mulai = time.monotonic()
    await asyncio.to_thread(tutup_pekerja)
    assert await asyncio.wait_for(tugas, 5) == []
    assert time.monotonic() - mulai < 5
    assert all(mati(p) for p in proses_dibuat)


def test_anak_yang_sibuk_ikut_mati_saat_induk_mati_mendadak():
    """Anak sedang di kode native (kisi penanda): EOF di stdin tidak dibaca, hanya PDEATHSIG
    yang bisa mematikannya."""
    kode = (
        "import os, struct, sys, time\n"
        "from app.services import gambar_qr\n"
        "data = sys.stdin.buffer.read()\n"
        "p = gambar_qr._Pekerja(); p.tunggu_siap(30)\n"
        "os.write(p._fd_tulis, struct.pack('>I', len(data)) + data)\n"
        "time.sleep(0.5)\n"  # beri waktu anak mulai mendekode
        "print(p.proc.pid, flush=True)\n"
        "os._exit(0)\n"  # tanpa atexit dan tanpa menutup pipa dengan rapi
    )
    proses = subprocess.run(  # noqa: S603
        [sys.executable, "-c", kode],
        input=png_kisi_penanda(30),
        env=gambar_qr._lingkungan_pekerja(),
        capture_output=True,
        timeout=60,
        check=False,
    )
    pid = int(proses.stdout.split()[-1])
    batas = time.monotonic() + 10
    while time.monotonic() < batas:
        try:
            status = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[0]  # noqa: SIM115
        except (FileNotFoundError, ProcessLookupError):
            # ProcessLookupError: anak lenyap tepat di antara open() dan read() (ESRCH).
            return
        if status == "Z":  # sudah mati, belum dituai oleh induk angkat
            return
        time.sleep(0.1)
    pytest.fail("anak masih hidup setelah induk mati")
