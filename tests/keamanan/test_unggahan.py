"""Batas ukuran unggahan di tingkat ASGI (`POST /cek-qr`) dan unggahan yang tidak menyentuh disk."""

from __future__ import annotations

import asyncio
import tempfile
from dataclasses import dataclass, field

import httpx
import pytest
from fastapi import FastAPI, Request, UploadFile
from starlette.formparsers import MultiPartParser

from app.keamanan_http import (
    BATAS_BODY_BYTE,
    CSP,
    BatasUnggahan,
    pasang_batas_unggahan,
    pasang_keamanan,
)
from app.services.gambar_qr import BATAS_GAMBAR_BYTE

BATAS_SPOOL_BAWAAN_STARLETTE = 1024 * 1024
POTONGAN = 64 * 1024  # ukuran chunk yang dikirim server ASGI pada umumnya


@dataclass
class Rekam:
    """Apa yang sampai ke handler: dipakai untuk membuktikan route tidak dijalankan."""

    ukuran_berkas: list[int] = field(default_factory=list)
    ukuran_body_lain: list[int] = field(default_factory=list)


def buat_app(rekam: Rekam) -> FastAPI:
    app = FastAPI()

    @app.post("/cek-qr")
    async def cek_qr(gambar: UploadFile):
        isi = await gambar.read()
        rekam.ukuran_berkas.append(len(isi))
        return {"ukuran": len(isi)}

    @app.get("/cek-qr")
    async def lihat_cek_qr():
        return {"ok": True}

    @app.post("/cek-qr-lain")
    async def mirip_nama(request: Request):
        rekam.ukuran_body_lain.append(len(await request.body()))
        return {"ok": True}

    @app.post("/lain")
    async def lain(request: Request):
        rekam.ukuran_body_lain.append(len(await request.body()))
        return {"ok": True}

    pasang_keamanan(
        app, None
    )  # termasuk BaseHTTPMiddleware: uji tumpukan yang sama dengan produksi
    pasang_batas_unggahan(app)
    return app


@pytest.fixture
def rekam() -> Rekam:
    return Rekam()


@pytest.fixture
def app(rekam: Rekam) -> FastAPI:
    return buat_app(rekam)


def klien(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://uji")


def multipart(isi: bytes, nama_berkas: str = "g.png") -> tuple[bytes, str]:
    """Body multipart sungguhan (dibuat httpx) dan Content-Type-nya."""
    r = httpx.Request(
        "POST", "http://uji/cek-qr", files={"gambar": (nama_berkas, isi, "image/png")}
    )
    return r.read(), r.headers["content-type"]


def berkas_agar_body_tepat(panjang_body: int) -> bytes:
    """Isi berkas yang membuat body multipart persis `panjang_body` byte."""
    overhead = len(multipart(b"")[0])
    return b"\x00" * (panjang_body - overhead)


@dataclass
class Hasil:
    status: int
    headers: dict[str, str]
    body: bytes
    receive_dipanggil: int
    byte_diberikan: int
    jumlah_respons: int


async def jalankan(
    app,
    potongan: list[bytes],
    *,
    content_type: str = "multipart/form-data; boundary=x",
    content_length: int | str | None = None,
    path: str = "/cek-qr",
    method: str = "POST",
    htmx: bool = False,
    putus_setelah_potongan: bool = False,
) -> Hasil:
    """Panggil app ASGI langsung dengan body bertahap, seperti server nyata (tanpa buffering)."""
    headers = [(b"content-type", content_type.encode()), (b"host", b"uji")]
    if content_length is not None:
        headers.append((b"content-length", str(content_length).encode()))
    if htmx:
        headers.append((b"hx-request", b"true"))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": headers,
        "client": ("203.0.113.9", 5000),
        "server": ("uji", 80),
    }
    diminta = 0
    diberikan = 0
    antrean = list(potongan)
    selesai_kirim = asyncio.Event()

    async def receive():
        nonlocal diminta, diberikan
        diminta += 1
        if antrean:
            potong = antrean.pop(0)
            diberikan += len(potong)
            return {"type": "http.request", "body": potong, "more_body": bool(antrean)}
        if putus_setelah_potongan:
            return {"type": "http.disconnect"}
        await selesai_kirim.wait()  # seperti server: menunggu sampai respons selesai
        return {"type": "http.disconnect"}

    pesan: list[dict] = []

    async def send(m):
        pesan.append(m)
        if m["type"] == "http.response.body" and not m.get("more_body"):
            selesai_kirim.set()

    await asyncio.wait_for(app(scope, receive, send), timeout=20)
    mulai = next(m for m in pesan if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in pesan if m["type"] == "http.response.body")
    return Hasil(
        status=mulai["status"],
        headers={k.decode().lower(): v.decode() for k, v in mulai["headers"]},
        body=body,
        receive_dipanggil=diminta,
        byte_diberikan=diberikan,
        jumlah_respons=sum(m["type"] == "http.response.start" for m in pesan),
    )


def dipotong(data: bytes, ukuran: int = POTONGAN) -> list[bytes]:
    return [data[i : i + ukuran] for i in range(0, len(data), ukuran)] or [b""]


# --- Konstanta ---------------------------------------------------------------------------------


def test_batas_body_sedikit_di_atas_batas_gambar():
    assert BATAS_GAMBAR_BYTE == 2 * 1024 * 1024
    assert BATAS_GAMBAR_BYTE < BATAS_BODY_BYTE <= BATAS_GAMBAR_BYTE + 64 * 1024


def test_overhead_multipart_wajar_muat_di_kelonggaran():
    """Berkas 2 MB penuh dengan nama berkas panjang masih muat dalam batas body."""
    body, _ = multipart(b"\x00" * BATAS_GAMBAR_BYTE, nama_berkas="a" * 255 + ".png")
    assert len(body) <= BATAS_BODY_BYTE


# --- Content-Length ----------------------------------------------------------------------------


async def test_content_length_besar_langsung_413_tanpa_membaca_body(app, rekam):
    h = await jalankan(app, [b"x"], content_length=100 * 1024 * 1024)
    assert h.status == 413
    assert h.receive_dipanggil == 0  # body tidak disentuh sama sekali
    assert rekam.ukuran_berkas == []


async def test_content_length_satu_byte_di_atas_batas_413(app, rekam):
    h = await jalankan(app, [b"x"], content_length=BATAS_BODY_BYTE + 1)
    assert h.status == 413
    assert h.receive_dipanggil == 0


async def test_content_length_tepat_batas_dan_body_tepat_batas_lolos(app, rekam):
    isi = berkas_agar_body_tepat(BATAS_BODY_BYTE)
    body, ct = multipart(isi)
    assert len(body) == BATAS_BODY_BYTE
    h = await jalankan(app, dipotong(body), content_type=ct, content_length=len(body))
    assert h.status == 200, h.body
    assert rekam.ukuran_berkas == [len(isi)]


async def test_content_length_tak_valid_tidak_dipercaya_tetapi_byte_dihitung(app, rekam):
    body, ct = multipart(b"\x00" * (BATAS_BODY_BYTE + 10))
    h = await jalankan(app, dipotong(body), content_type=ct, content_length="bukan-angka")
    assert h.status == 413
    assert rekam.ukuran_berkas == []


# --- Body chunked / klien berbohong ------------------------------------------------------------


async def test_chunked_melewati_batas_413_dan_berhenti_membaca(app, rekam):
    body, ct = multipart(b"\x00" * (6 * 1024 * 1024))  # 3x batas, tanpa Content-Length
    potongan = dipotong(body)
    h = await jalankan(app, potongan, content_type=ct)
    assert h.status == 413  # bukan 400 yang dibuat FastAPI saat pembacaan terhenti
    assert h.jumlah_respons == 1  # balasan 400 dari aplikasi dibuang, server tidak menerima dua
    assert rekam.ukuran_berkas == []
    # Berhenti begitu batas terlewati: tidak menyedot sisa body.
    assert h.byte_diberikan <= BATAS_BODY_BYTE + POTONGAN
    assert h.receive_dipanggil <= BATAS_BODY_BYTE // POTONGAN + 3
    assert h.receive_dipanggil < len(potongan) // 2


async def test_chunked_tepat_satu_byte_di_atas_batas_413(app, rekam):
    isi = berkas_agar_body_tepat(BATAS_BODY_BYTE + 1)
    body, ct = multipart(isi)
    assert len(body) == BATAS_BODY_BYTE + 1
    h = await jalankan(app, dipotong(body), content_type=ct)
    assert h.status == 413
    assert rekam.ukuran_berkas == []


async def test_chunked_tepat_di_batas_lolos(app, rekam):
    isi = berkas_agar_body_tepat(BATAS_BODY_BYTE)
    body, ct = multipart(isi)
    h = await jalankan(app, dipotong(body, 1000), content_type=ct)  # potongan kecil-kecil
    assert h.status == 200
    assert rekam.ukuran_berkas == [len(isi)]


async def test_klien_berbohong_content_length_kecil_tapi_body_besar_413(app, rekam):
    body, ct = multipart(b"\x00" * (5 * 1024 * 1024))
    h = await jalankan(app, dipotong(body), content_type=ct, content_length=1000)
    assert h.status == 413
    assert rekam.ukuran_berkas == []
    assert h.byte_diberikan <= BATAS_BODY_BYTE + POTONGAN


async def test_satu_potongan_raksasa_413(app, rekam):
    body, ct = multipart(b"\x00" * (4 * 1024 * 1024))
    h = await jalankan(app, [body], content_type=ct)
    assert h.status == 413


async def test_banyak_potongan_kecil_yang_menumpuk_413(app):
    body, ct = multipart(b"\x00" * (3 * 1024 * 1024))
    h = await jalankan(app, dipotong(body, 100), content_type=ct)  # ~31 ribu potongan
    assert h.status == 413


async def test_klien_memutus_koneksi_di_tengah_422_bukan_413_dan_tidak_melempar(app, rekam):
    body, ct = multipart(b"\x00" * 100_000)
    h = await jalankan(app, [body[:5000]], content_type=ct, putus_setelah_potongan=True)
    # Body terputus: tidak ada berkas utuh, FastAPI menjawab 422 (berkas wajib tidak ada);
    # yang penting bukan 413 dan handler tidak dijalankan.
    assert h.status == 422
    assert rekam.ukuran_berkas == []


# --- Bentuk respons 413 ------------------------------------------------------------------------


async def test_413_htmx_berupa_fragmen_awam(app):
    h = await jalankan(app, [b"x"], content_length=10**9, htmx=True)
    assert h.status == 413
    teks = h.body.decode()
    assert "Gambar terlalu besar, maksimal 2 MB" in teks
    assert 'class="kotak galat"' in teks
    assert "<html" not in teks.lower()


async def test_413_non_htmx_halaman_penuh(app):
    h = await jalankan(app, [b"x"], content_length=10**9)
    assert h.status == 413
    teks = h.body.decode()
    assert "<html" in teks.lower()
    assert "Gambar terlalu besar, maksimal 2 MB" in teks


@pytest.mark.parametrize("cara", ["content-length", "chunked"])
async def test_413_membawa_header_keamanan(app, cara):
    if cara == "content-length":
        h = await jalankan(app, [b"x"], content_length=10**9)
    else:
        body, ct = multipart(b"\x00" * (3 * 1024 * 1024))
        h = await jalankan(app, dipotong(body), content_type=ct)
    assert h.status == 413
    assert h.headers["content-security-policy"] == CSP
    assert h.headers["x-content-type-options"] == "nosniff"
    assert h.headers["x-frame-options"] == "DENY"


async def test_413_tidak_memantulkan_masukan_pengguna(app):
    h = await jalankan(
        app, [b"x"], content_length=10**9, content_type="multipart/form-data; boundary=<b>BOCOR</b>"
    )
    assert b"BOCOR" not in h.body


# --- Hanya POST /cek-qr ------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/cek-qr", "/cek-qr/"])
async def test_garis_miring_akhir_tetap_dibatasi(app, path):
    h = await jalankan(app, [b"x"], content_length=10**9, path=path)
    assert h.status == 413


async def test_route_lain_tidak_terpengaruh(app, rekam):
    async with klien(app) as c:
        r = await c.post("/lain", content=b"\x00" * (5 * 1024 * 1024))
        assert r.status_code == 200
        r = await c.post("/cek-qr-lain", content=b"\x00" * (5 * 1024 * 1024))
        assert r.status_code == 200
    assert rekam.ukuran_body_lain == [5 * 1024 * 1024, 5 * 1024 * 1024]


async def test_route_lain_chunked_besar_tidak_terpengaruh(app, rekam):
    h = await jalankan(app, dipotong(b"\x00" * (5 * 1024 * 1024)), path="/lain", content_type="a/b")
    assert h.status == 200
    assert rekam.ukuran_body_lain == [5 * 1024 * 1024]


async def test_metode_lain_ke_cek_qr_tidak_dibatasi_oleh_middleware(app):
    async with klien(app) as c:
        r = await c.get("/cek-qr", headers={"Content-Length": str(10**9)})
    assert r.status_code != 413


async def test_route_bawaan_aplikasi_nyata_terpasang():
    """`app.main` memasang middleware: POST /cek-qr besar dijawab 413 sebelum routing."""
    from app.main import app as app_nyata

    async with klien(app_nyata) as c:
        r = await c.post("/cek-qr", content=b"\x00" * (BATAS_BODY_BYTE + 1))
        assert r.status_code == 413
        assert r.headers["content-security-policy"] == CSP
        r = await c.post(
            "/cek-qr", content=b"x", headers={"Content-Length": "999999999", "HX-Request": "true"}
        )
        assert r.status_code == 413
        assert "maksimal 2 MB" in r.text


async def test_scope_bukan_http_diteruskan():
    diterima = []

    async def inti(scope, receive, send):
        diterima.append(scope["type"])

    await BatasUnggahan(inti)({"type": "lifespan"}, None, None)
    assert diterima == ["lifespan"]


# --- Unggahan sah dan tanpa berkas sementara ---------------------------------------------------


async def test_unggahan_sah_diterima_utuh(app, rekam):
    isi = bytes(range(256)) * 1000
    async with klien(app) as c:
        r = await c.post("/cek-qr", files={"gambar": ("a.png", isi, "image/png")})
    assert r.status_code == 200
    assert rekam.ukuran_berkas == [len(isi)]


def _pantau_berkas_sementara(monkeypatch) -> list[str]:
    """Catat setiap pembuatan berkas sementara nyata, sambil tetap menjalankannya."""
    dibuat: list[str] = []
    for nama in ("TemporaryFile", "NamedTemporaryFile", "mkstemp"):
        asli = getattr(tempfile, nama)

        def bungkus(*a, _asli=asli, _nama=nama, **k):
            dibuat.append(_nama)
            return _asli(*a, **k)

        monkeypatch.setattr(tempfile, nama, bungkus)
    return dibuat


@pytest.mark.parametrize("ukuran", [1_500_000, BATAS_GAMBAR_BYTE])
async def test_unggahan_1_5_mb_tidak_membuat_berkas_sementara(app, rekam, monkeypatch, ukuran):
    dibuat = _pantau_berkas_sementara(monkeypatch)
    isi = b"\x01" * ukuran
    async with klien(app) as c:
        r = await c.post("/cek-qr", files={"gambar": ("a.png", isi, "image/png")})
    assert r.status_code == 200
    assert rekam.ukuran_berkas == [ukuran]
    assert dibuat == []


async def test_unggahan_chunked_tepat_di_batas_tidak_membuat_berkas_sementara(
    app, rekam, monkeypatch
):
    dibuat = _pantau_berkas_sementara(monkeypatch)
    body, ct = multipart(berkas_agar_body_tepat(BATAS_BODY_BYTE))
    h = await jalankan(app, dipotong(body), content_type=ct)
    assert h.status == 200
    assert dibuat == []


async def test_kontrol_negatif_tanpa_pengaturan_spool_berkas_sementara_terbentuk(
    app, rekam, monkeypatch
):
    """Bukti bahwa pantauan bekerja: dengan spool bawaan Starlette (1 MB), 1,5 MB meluap ke disk."""
    dibuat = _pantau_berkas_sementara(monkeypatch)
    monkeypatch.setattr(MultiPartParser, "spool_max_size", BATAS_SPOOL_BAWAAN_STARLETTE)
    async with klien(app) as c:
        r = await c.post("/cek-qr", files={"gambar": ("a.png", b"\x01" * 1_500_000, "image/png")})
    assert r.status_code == 200
    assert dibuat != []


def test_pasang_batas_unggahan_menaikkan_spool_ke_batas_body(monkeypatch):
    monkeypatch.setattr(MultiPartParser, "spool_max_size", BATAS_SPOOL_BAWAAN_STARLETTE)
    pasang_batas_unggahan(FastAPI())
    assert MultiPartParser.spool_max_size == BATAS_BODY_BYTE


# --- root_path (aplikasi di belakang prefix) ---------------------------------------------------


@pytest.mark.parametrize(
    ("path", "root_path", "dibatasi"),
    [
        ("/cek-qr", "", True),
        ("/awal/cek-qr", "/awal", True),  # scope["path"] sudah memuat root_path (ASGI baru)
        ("/awal/cek-qr/", "/awal", True),
        ("/cek-qr", "/awal", True),  # scope["path"] tanpa root_path (ASGI lama)
        ("/awal/lain", "/awal", False),
        ("/awal/cek-qr-lain", "/awal", False),
    ],
)
async def test_path_dicocokkan_dengan_memperhitungkan_root_path(path, root_path, dibatasi):
    dilewatkan = []

    async def inti(scope, receive, send):
        dilewatkan.append(scope["path"])
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    pesan: list[dict] = []

    async def send(m):
        pesan.append(m)

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    scope = {
        "type": "http",
        "method": "POST",
        "path": path,
        "root_path": root_path,
        "headers": [(b"content-length", str(10**9).encode())],
        "query_string": b"",
        "scheme": "http",
        "server": ("uji", 80),
    }
    await BatasUnggahan(inti)(scope, receive, send)
    assert (pesan[0]["status"] == 413) is dibatasi
    assert (dilewatkan == []) is dibatasi


# --- API Starlette yang dipakai (versi baru yang menghilangkannya harus membuat test gagal) ----


def test_api_starlette_yang_dipakai_tersedia():
    from starlette import _utils

    assert callable(_utils.get_route_path)
    assert isinstance(MultiPartParser.spool_max_size, int)
    # Kelas yang dipakai Request.form(): atribut kelas inilah yang dinaikkan untuk route unggahan.
    assert "spool_max_size" in vars(MultiPartParser)
