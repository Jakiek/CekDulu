"""Test rantai redirect manual (rancangan §5 "Rantai redirect")."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from app.services.jaringan_aman import buat_klien
from app.services.rantai import ikuti_rantai

IP_PUBLIK = "93.184.216.34"


class ResolverPalsu:
    def __init__(self, peta: dict[str, list[str]] | None = None) -> None:
        self.peta = peta or {}

    async def __call__(self, host: str) -> list[str]:
        return self.peta.get(host, [IP_PUBLIK])


class BodyTerlarang(httpx.AsyncByteStream):
    """Body yang meledak jika dibaca: membuktikan rantai tidak pernah membaca isi."""

    def __init__(self) -> None:
        self.dibaca = False
        self.ditutup = False

    async def __aiter__(self):
        self.dibaca = True
        raise AssertionError("body respons tidak boleh dibaca")
        yield b""  # pragma: no cover

    async def aclose(self) -> None:
        self.ditutup = True


def klien_dengan(handler) -> httpx.AsyncClient:
    return buat_klien(ResolverPalsu(), httpx.MockTransport(handler))


async def test_rantai_tiga_lompatan_normal() -> None:
    peta = {
        "/": ("302", "https://b.contoh.id/dua"),
        "/dua": ("301", "https://c.contoh.id/tiga"),
        "/tiga": None,
    }

    def handler(request: httpx.Request) -> httpx.Response:
        tujuan = peta[request.url.path]
        if tujuan is None:
            return httpx.Response(200, headers={"Content-Type": "text/html"})
        return httpx.Response(int(tujuan[0]), headers={"Location": tujuan[1]})

    async with klien_dengan(handler) as klien:
        hasil = await ikuti_rantai("https://a.contoh.id/", klien)

    assert [(lompat.url, lompat.status) for lompat in hasil.lompatan] == [
        ("https://a.contoh.id/", 302),
        ("https://b.contoh.id/dua", 301),
        ("https://c.contoh.id/tiga", 200),
    ]
    assert all(lompat.ip == IP_PUBLIK for lompat in hasil.lompatan)
    assert hasil.url_awal == "https://a.contoh.id/"
    assert hasil.url_akhir == "https://c.contoh.id/tiga"
    assert hasil.status_akhir == 200
    assert hasil.metode_akhir == "HEAD"
    assert hasil.galat is None
    assert hasil.ditolak is None


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
async def test_semua_status_redirect_diikuti(status: int) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/":
            return httpx.Response(status, headers={"Location": "/tujuan"})
        return httpx.Response(200)

    async with klien_dengan(handler) as klien:
        hasil = await ikuti_rantai("http://contoh.id/", klien)
    assert hasil.url_akhir == "http://contoh.id/tujuan"
    assert len(hasil.lompatan) == 2


async def test_status_300_dan_304_tidak_diikuti() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(304, headers={"Location": "/lain"})

    async with klien_dengan(handler) as klien:
        hasil = await ikuti_rantai("http://contoh.id/", klien)
    assert len(hasil.lompatan) == 1
    assert hasil.status_akhir == 304


async def test_redirect_tanpa_location_berhenti_tanpa_galat() -> None:
    async with klien_dengan(lambda r: httpx.Response(302)) as klien:
        hasil = await ikuti_rantai("http://contoh.id/", klien)
    assert hasil.status_akhir == 302
    assert hasil.galat is None
    assert len(hasil.lompatan) == 1


async def test_lima_pengalihan_masih_diizinkan() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        urutan = int(request.url.path.strip("/") or 0)
        if urutan < 5:
            return httpx.Response(302, headers={"Location": f"/{urutan + 1}"})
        return httpx.Response(200)

    async with klien_dengan(handler) as klien:
        hasil = await ikuti_rantai("http://contoh.id/", klien)
    assert hasil.galat is None
    assert len(hasil.lompatan) == 6
    assert hasil.status_akhir == 200


async def test_lebih_dari_lima_pengalihan_galat() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        urutan = int(request.url.path.strip("/") or 0)
        return httpx.Response(302, headers={"Location": f"/{urutan + 1}"})

    async with klien_dengan(handler) as klien:
        hasil = await ikuti_rantai("http://contoh.id/", klien)
    assert hasil.galat == "Terlalu banyak pengalihan"
    assert hasil.ditolak is None
    assert len(hasil.lompatan) == 6


async def test_maks_lompatan_bisa_diatur() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "/lagi"})

    async with klien_dengan(handler) as klien:
        hasil = await ikuti_rantai("http://contoh.id/", klien, maks_lompatan=1)
    assert hasil.galat == "Terlalu banyak pengalihan"
    assert len(hasil.lompatan) == 2


async def test_loop_redirect_berhenti_di_batas() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://contoh.id/"})

    async with klien_dengan(handler) as klien:
        hasil = await ikuti_rantai("http://contoh.id/", klien)
    assert hasil.galat == "Terlalu banyak pengalihan"


@pytest.mark.parametrize(
    ("location", "diharapkan"),
    [
        ("/relatif/mutlak", "http://contoh.id/relatif/mutlak"),
        ("sejajar", "http://contoh.id/dir/sejajar"),
        ("../naik", "http://contoh.id/naik"),
        ("//lain.contoh.id/proto", "http://lain.contoh.id/proto"),
        ("?q=1", "http://contoh.id/dir/awal?q=1"),
        ("https://lain.contoh.id/penuh", "https://lain.contoh.id/penuh"),
    ],
)
async def test_location_relatif_diselesaikan_dengan_urljoin(location: str, diharapkan: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/dir/awal" and not request.url.query:
            return httpx.Response(302, headers={"Location": location})
        return httpx.Response(200)

    async with klien_dengan(handler) as klien:
        hasil = await ikuti_rantai("http://contoh.id/dir/awal", klien)
    assert hasil.url_akhir == diharapkan


async def test_location_tidak_valid_menjadi_galat() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://[bukan-ipv6/"})

    async with klien_dengan(handler) as klien:
        hasil = await ikuti_rantai("http://contoh.id/", klien)
    assert hasil.galat == "Alamat pengalihan tidak valid"


async def test_url_awal_tidak_valid_menjadi_galat() -> None:
    async with klien_dengan(lambda r: httpx.Response(200)) as klien:
        hasil = await ikuti_rantai("http://contoh.id:abc/", klien)
    assert hasil.galat is not None
    assert hasil.ditolak is None


async def test_head_ditolak_405_lanjut_get_stream_tanpa_baca_body() -> None:
    body = BodyTerlarang()
    metode: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        metode.append(request.method)
        if request.method == "HEAD":
            return httpx.Response(405)
        return httpx.Response(
            200,
            headers={
                "Content-Type": "application/vnd.android.package-archive",
                "Content-Length": "123456789",
            },
            stream=body,
        )

    async with klien_dengan(handler) as klien:
        hasil = await ikuti_rantai("http://contoh.id/unduh", klien)

    assert metode == ["HEAD", "GET"]
    assert hasil.metode_akhir == "GET"
    assert hasil.status_akhir == 200
    assert body.dibaca is False
    assert body.ditutup is True
    assert hasil.header_akhir["content-length"] == "123456789"


async def test_head_501_juga_jatuh_ke_get() -> None:
    metode: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        metode.append(request.method)
        return httpx.Response(501 if request.method == "HEAD" else 200)

    async with klien_dengan(handler) as klien:
        hasil = await ikuti_rantai("http://contoh.id/", klien)
    assert metode == ["HEAD", "GET"]
    assert hasil.metode_akhir == "GET"


@pytest.mark.parametrize("status", [400, 403, 404, 405, 501])
async def test_head_ditolak_status_ini_jatuh_ke_get_stream_tanpa_baca_body(status: int) -> None:
    body = BodyTerlarang()
    metode: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        metode.append(request.method)
        if request.method == "HEAD":
            return httpx.Response(status)
        return httpx.Response(200, headers={"Content-Type": "application/pdf"}, stream=body)

    async with klien_dengan(handler) as klien:
        hasil = await ikuti_rantai("http://contoh.id/unduh", klien)
    assert metode == ["HEAD", "GET"]
    assert hasil.metode_akhir == "GET"
    assert hasil.status_akhir == 200
    assert body.dibaca is False
    assert body.ditutup is True


@pytest.mark.parametrize("status", [200, 301, 401, 410, 500])
async def test_status_lain_tidak_memicu_get(status: int) -> None:
    metode: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        metode.append(request.method)
        return httpx.Response(status)

    async with klien_dengan(handler) as klien:
        await ikuti_rantai("http://contoh.id/", klien)
    assert metode == ["HEAD"]


async def test_head_error_protokol_jatuh_ke_get() -> None:
    metode: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        metode.append(request.method)
        if request.method == "HEAD":
            raise httpx.RemoteProtocolError("server memutus koneksi")
        return httpx.Response(200)

    async with klien_dengan(handler) as klien:
        hasil = await ikuti_rantai("http://contoh.id/", klien)
    assert metode == ["HEAD", "GET"]
    assert hasil.status_akhir == 200
    assert hasil.galat is None


async def test_get_di_tengah_rantai_setelah_head_ditolak_lalu_redirect() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/":
            if request.method == "HEAD":
                return httpx.Response(405)
            return httpx.Response(302, headers={"Location": "/akhir"})
        return httpx.Response(200)

    async with klien_dengan(handler) as klien:
        hasil = await ikuti_rantai("http://contoh.id/", klien)
    assert hasil.url_akhir == "http://contoh.id/akhir"
    assert hasil.metode_akhir == "HEAD"
    assert len(hasil.lompatan) == 2


async def test_timeout_menjadi_galat_bukan_crash() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("terlalu lama", request=request)

    async with klien_dengan(handler) as klien:
        hasil = await ikuti_rantai("http://contoh.id/", klien)
    assert hasil.galat == "Server tujuan terlalu lama menjawab"
    assert hasil.ditolak is None
    assert hasil.lompatan == []


async def test_error_jaringan_menjadi_galat_awam() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    async with klien_dengan(handler) as klien:
        hasil = await ikuti_rantai("http://contoh.id/", klien)
    assert hasil.galat == "Tidak bisa terhubung ke server tujuan"


async def test_error_di_tengah_rantai_menyimpan_lompatan_sebelumnya() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/":
            return httpx.Response(302, headers={"Location": "/mati"})
        raise httpx.ConnectTimeout("timeout", request=request)

    async with klien_dengan(handler) as klien:
        hasil = await ikuti_rantai("http://contoh.id/", klien)
    assert len(hasil.lompatan) == 1
    assert hasil.url_akhir == "http://contoh.id/"
    assert hasil.galat == "Server tujuan terlalu lama menjawab"


async def test_batas_waktu_total_rantai() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200)  # pragma: no cover

    async with klien_dengan(handler) as klien:
        hasil = await ikuti_rantai("http://contoh.id/", klien, batas_waktu_total=0.05)
    assert hasil.galat == "Pemeriksaan tautan melewati batas waktu"


async def test_alamat_ditolak_diisi_bukan_crash() -> None:
    async with klien_dengan(lambda r: httpx.Response(200)) as klien:
        hasil = await ikuti_rantai("http://127.0.0.1/", klien)
    assert hasil.ditolak == "Alamat mengarah ke jaringan internal"
    assert hasil.galat is None
    assert hasil.lompatan == []
    assert hasil.url_akhir == "http://127.0.0.1/"


async def test_header_akhir_hanya_berisi_header_yang_dipilih_dengan_kunci_kecil() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={
                "Content-Type": "application/pdf; charset=binary",
                "Content-Disposition": 'attachment; filename="tagihan.pdf"',
                "Content-Length": "42",
                "Set-Cookie": "sesi=rahasia",
                "Server": "nginx",
            },
        )

    async with klien_dengan(handler) as klien:
        hasil = await ikuti_rantai("http://contoh.id/", klien)
    assert hasil.header_akhir == {
        "content-type": "application/pdf; charset=binary",
        "content-disposition": 'attachment; filename="tagihan.pdf"',
        "content-length": "42",
    }


async def test_header_location_ikut_disimpan_pada_respons_redirect_terakhir() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "/lagi"})

    async with klien_dengan(handler) as klien:
        hasil = await ikuti_rantai("http://contoh.id/", klien, maks_lompatan=0)
    assert hasil.header_akhir == {"location": "/lagi"}
    assert hasil.galat == "Terlalu banyak pengalihan"


async def test_request_yang_dikirim_hanya_head_atau_get() -> None:
    metode: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        metode.append(request.method)
        return httpx.Response(405 if request.method == "HEAD" else 200)

    async with klien_dengan(handler) as klien:
        await ikuti_rantai("http://contoh.id/", klien)
    assert set(metode) <= {"HEAD", "GET"}
