"""Test deteksi APK (rancangan §5 "Deteksi APK di rantai redirect")."""

from __future__ import annotations

import httpx
import pytest

from app.services.apk import PESAN_APK, deteksi_apk, teks_menyebut_apk
from app.services.jaringan_aman import buat_klien
from app.services.rantai import ikuti_rantai

IP_PUBLIK = "93.184.216.34"
MIME = "application/vnd.android.package-archive"


async def _resolver(host: str) -> list[str]:
    return [IP_PUBLIK]


def test_pesan_apk_persis_dari_rancangan() -> None:
    assert PESAN_APK == (
        "Tautan ini mengunduh aplikasi Android (APK). Jangan dipasang. "
        "Bank dan kurir resmi tidak mengirim aplikasi lewat chat."
    )


# --- Rantai redirect yang berakhir di APK -------------------------------------------------


async def test_rantai_redirect_berakhir_di_apk_lewat_content_type() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == IP_PUBLIK and request.headers["host"] == "bit.contoh.id":
            return httpx.Response(302, headers={"Location": "https://undangan.contoh.id/d/123"})
        if request.url.path == "/d/123":
            return httpx.Response(302, headers={"Location": "/unduh?id=9"})
        return httpx.Response(200, headers={"Content-Type": MIME, "Content-Length": "9000000"})

    async with buat_klien(_resolver, httpx.MockTransport(handler)) as klien:
        hasil = await ikuti_rantai("http://bit.contoh.id/x", klien)

    assert hasil.url_akhir == "https://undangan.contoh.id/unduh?id=9"
    assert len(hasil.lompatan) == 3
    terdeteksi, alasan = deteksi_apk(hasil.url_akhir, hasil.header_akhir)
    assert terdeteksi is True
    assert alasan


async def test_rantai_apk_dengan_head_ditolak_dan_get_stream() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "HEAD":
            return httpx.Response(405)
        return httpx.Response(
            200,
            headers={
                "Content-Type": "application/octet-stream",
                "Content-Disposition": "attachment; filename=Foto-Paket.apk",
            },
        )

    async with buat_klien(_resolver, httpx.MockTransport(handler)) as klien:
        hasil = await ikuti_rantai("http://kurir.contoh.id/lacak", klien)

    assert hasil.metode_akhir == "GET"
    assert deteksi_apk(hasil.url_akhir, hasil.header_akhir)[0] is True


async def test_rantai_html_biasa_tidak_terdeteksi() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"Content-Type": "text/html; charset=utf-8"})

    async with buat_klien(_resolver, httpx.MockTransport(handler)) as klien:
        hasil = await ikuti_rantai("http://contoh.id/", klien)
    assert deteksi_apk(hasil.url_akhir, hasil.header_akhir) == (False, [])


# --- Content-Type ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "tipe",
    [
        MIME,
        f"{MIME}; charset=binary",
        f"{MIME};charset=binary",
        MIME.upper(),
        f"  {MIME.title()} ; Charset=Binary",
    ],
)
def test_apk_tanpa_ekstensi_hanya_dari_content_type(tipe: str) -> None:
    terdeteksi, alasan = deteksi_apk("https://contoh.id/unduh/12345", {"content-type": tipe})
    assert terdeteksi is True
    assert len(alasan) == 1


def test_nama_header_tidak_peka_huruf() -> None:
    assert deteksi_apk("https://contoh.id/x", {"Content-Type": MIME})[0] is True
    assert deteksi_apk("https://contoh.id/x", {"CONTENT-TYPE": MIME})[0] is True


# --- Content-Disposition --------------------------------------------------------------------


@pytest.mark.parametrize(
    "disposisi",
    [
        'attachment; filename="undangan.apk"',
        "attachment; filename=undangan.apk",
        "attachment; filename='undangan.apk'",
        'attachment; filename="Undangan Nikah.APK"',
        'attachment; filename="paket.xapk"',
        'attachment; FILENAME="undangan.apk"',
        'attachment; filename = "undangan.apk"',
        "attachment; filename*=UTF-8''undangan%20nikah.APK",
        "attachment; filename*=UTF-8''undangan%2Eapk",
        "attachment; filename*=utf-8'id'undangan%2Exapk",
        "attachment; filename=\"palsu.pdf\"; filename*=UTF-8''asli.apk",
        'attachment; filename="undangan%2Eapk"',
        'attachment; filename="undangan.apk "',
        "filename=undangan.apk",
        "attachment;filename=undangan.apk",
        'attachment ; filename="a.apk"; size=10',
    ],
)
def test_content_disposition_apk_terdeteksi(disposisi: str) -> None:
    terdeteksi, _ = deteksi_apk("https://contoh.id/unduh", {"content-disposition": disposisi})
    assert terdeteksi is True


@pytest.mark.parametrize(
    "disposisi",
    [
        'attachment; filename="tagihan.pdf"',
        'attachment; filename="apk-guide.txt"',
        'attachment; filename="undangan.apk.pdf"',
        "attachment; filename*=UTF-8''laporan.pdf",
        "attachment; xfilename=a.apk",
        "xfilename=a.apk",
        'attachment; x-filename="a.apk"',
        "attachment; filename*0=a.ap; filename*1=k",
        "attachment",
        "inline",
        "",
    ],
)
def test_content_disposition_bukan_apk(disposisi: str) -> None:
    assert deteksi_apk("https://contoh.id/unduh", {"content-disposition": disposisi}) == (
        False,
        [],
    )


# --- Path URL akhir ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "https://contoh.id/undangan.apk",
        "https://contoh.id/UNDANGAN.APK",
        "https://contoh.id/paket.XAPK",
        "https://contoh.id/a/b/undangan.apk?token=1#bagian",
        "https://contoh.id/undangan%2Eapk",
        "https://contoh.id/undangan%2eAPK?x=1",
        "https://contoh.id/a.apk;jsessionid=1",
        "https://contoh.id/a.apk;jsessionid=1?x=2",
        "https://contoh.id/a.apk/",
        "https://contoh.id/a.apk//",
        "https://contoh.id/a.apk/;x=1",
        "https://contoh.id/dir;v=2/a.xapk;jsessionid=1/",
    ],
)
def test_path_berakhiran_apk_terdeteksi(url: str) -> None:
    terdeteksi, alasan = deteksi_apk(url, {})
    assert terdeteksi is True
    assert "Alamat akhir" in alasan[0]


@pytest.mark.parametrize(
    "url",
    [
        "https://contoh.id/dokumen.pdf",
        "https://contoh.id/halaman.html",
        "https://contoh.id/?ref=apk",
        "https://contoh.id/unduh?file=undangan.apk",
        "https://contoh.id/halaman#undangan.apk",
        "https://contoh.id/apk/daftar",
        "https://contoh.id/apk",
        "https://contoh.id/kapak",
        "https://contoh.id/undangan.apk.html",
        "https://contoh.id/a.apk;x=1/b",
        "https://contoh.id/a.apk/b.html",
        "https://contoh.id/;a.apk",
        "https://apk.contoh.id/",
        "https://contoh.id/",
    ],
)
def test_url_bukan_apk(url: str) -> None:
    assert deteksi_apk(url, {"content-type": "text/html"}) == (False, [])


def test_beberapa_alasan_terkumpul() -> None:
    terdeteksi, alasan = deteksi_apk(
        "https://contoh.id/undangan.apk",
        {
            "content-type": MIME,
            "content-disposition": 'attachment; filename="undangan.apk"',
        },
    )
    assert terdeteksi is True
    assert len(alasan) == 3


async def test_head_403_lalu_get_stream_apk_terdeteksi() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "HEAD":
            return httpx.Response(403)
        return httpx.Response(200, headers={"Content-Type": MIME})

    async with buat_klien(_resolver, httpx.MockTransport(handler)) as klien:
        hasil = await ikuti_rantai("https://bucket.contoh.id/unduh?sig=abc", klien)

    assert hasil.metode_akhir == "GET"
    assert deteksi_apk(hasil.url_akhir, hasil.header_akhir)[0] is True


# --- Aturan teks pendamping -------------------------------------------------------------------


@pytest.mark.parametrize(
    "teks",
    [
        "Silakan buka Undangan.apk lalu pasang",
        "undangan_nikah.apk",
        "Download file APK di bawah ini",
        "Install apk-nya dulu ya",
        "paket.XAPK",
        "(foto.apk)",
        "klik tautan lalu pasang APK.",
        "UNDANGAN.APK",
    ],
)
def test_teks_menyebut_apk(teks: str) -> None:
    assert teks_menyebut_apk(teks) is True


@pytest.mark.parametrize(
    "teks",
    [
        "apakah ini aman",
        "kapak dan palu",
        "Kapan paket saya sampai?",
        "apkx",
        "rapk",
        "xapkx",
        "Transfer ke rekening BCA sekarang",
        "",
    ],
)
def test_teks_tidak_menyebut_apk(teks: str) -> None:
    assert teks_menyebut_apk(teks) is False
