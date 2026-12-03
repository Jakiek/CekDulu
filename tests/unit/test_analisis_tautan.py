"""Test penggabungan skor analisis tautan (rancangan §5). Tanpa akses jaringan sungguhan."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import dns.resolver
import httpx

from app.services.analisis_tautan import (
    BOBOT,
    CATATAN_KETERBATASAN,
    analisis_pesan_tautan,
    analisis_tautan,
)
from app.services.apk import PESAN_APK
from app.services.jaringan_aman import buat_klien
from tests.unit.test_info_jaringan import (
    IP_PUBLIK,
    ResolverDnsPalsu,
    SambungPalsu,
    sertifikat,
)

DNS_ADA = {"A": [IP_PUBLIK]}


class ResolverIp:
    def __init__(self, peta: dict[str, list[str]] | None = None) -> None:
        self.peta = peta or {}

    async def __call__(self, host: str) -> list[str]:
        return self.peta.get(host, [IP_PUBLIK])


def rdap_umur(hari: int) -> httpx.Response:
    waktu = datetime.now(UTC) - timedelta(days=hari)
    data = {"events": [{"eventAction": "registration", "eventDate": waktu.isoformat()}]}
    return httpx.Response(200, json=data)


def buat_handler(situs: httpx.Response | None = None, umur_hari: int = 3650, rute=None):
    """Handler: rdap.org menjawab umur domain, sisanya sesuai ``rute`` atau ``situs``."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers["Host"] == "rdap.org":
            return rdap_umur(umur_hari)
        if rute is not None:
            return rute(request)
        return situs or httpx.Response(200, headers={"Content-Type": "text/html"})

    return handler


def klien_dengan(handler, peta=None) -> httpx.AsyncClient:
    return buat_klien(ResolverIp(peta), httpx.MockTransport(handler))


async def analisis(url, handler, *, dns_data=DNS_ADA, cert=None, peta=None, **kw):
    sambung = SambungPalsu(cert or sertifikat(umur_hari=200))
    async with klien_dengan(handler, peta) as klien:
        hasil = await analisis_tautan(
            url,
            klien,
            resolver=ResolverDnsPalsu(dns_data),
            resolver_ip=ResolverIp(peta),
            sambung=sambung,
            **kw,
        )
    return hasil, sambung


async def test_tautan_bersih_skor_rendah() -> None:
    hasil, sambung = await analisis("https://contoh.com/halo", buat_handler())
    assert hasil.skor == 0.0
    assert hasil.tingkat == "aman_sementara"
    assert hasil.alasan == []
    assert not hasil.apk
    assert hasil.dns.ada
    assert hasil.tls.valid is True
    assert hasil.umur.hari >= 3650
    assert len(sambung.panggilan) == 1


def test_catatan_keterbatasan_menyatakan_tidak_terdeteksi_bukan_aman() -> None:
    assert "bukan berarti aman" in CATATAN_KETERBATASAN


async def test_domain_baru_tld_berisiko_tanpa_https_bahaya() -> None:
    hasil, sambung = await analisis("http://tokoku.xyz/", buat_handler(umur_hari=4))
    assert hasil.tingkat == "bahaya"
    assert hasil.skor == round(
        BOBOT["domain_baru"] + BOBOT["tld_berisiko"] + BOBOT["tanpa_https"], 2
    )
    assert "Situs tidak memakai HTTPS" in hasil.alasan
    assert any("4 hari" in teks for teks in hasil.alasan)
    assert any(".xyz" in teks for teks in hasil.alasan)
    assert sambung.panggilan == []  # http: tidak ada handshake TLS
    # urut dari bobot terbesar
    assert "baru didaftarkan" in hasil.alasan[0]


async def test_rantai_berakhir_di_apk_skor_1_dan_pesan_pertama() -> None:
    def rute(request: httpx.Request) -> httpx.Response:
        if request.headers["Host"] == "a.contoh.id":
            return httpx.Response(302, headers={"Location": "https://b.contoh.net/u"})
        return httpx.Response(
            200,
            headers={
                "Content-Type": "application/vnd.android.package-archive",
                "Content-Disposition": 'attachment; filename="undangan.apk"',
            },
        )

    hasil, _ = await analisis("https://a.contoh.id/x", buat_handler(rute=rute))
    assert hasil.apk
    assert hasil.skor == 1.0
    assert hasil.tingkat == "bahaya"
    assert hasil.alasan[0] == PESAN_APK
    assert hasil.alasan_apk


async def test_path_apk_di_url_awal_tetap_ditandai_walau_header_biasa() -> None:
    hasil, _ = await analisis("https://contoh.id/undangan.apk", buat_handler())
    # url akhir juga berakhiran .apk, jadi terdeteksi dari rantai sekaligus url awal
    assert hasil.apk and hasil.skor == 1.0 and hasil.alasan[0] == PESAN_APK


async def test_path_apk_url_awal_saja_ketika_akhir_bukan_apk() -> None:
    def rute(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/undangan.apk":
            return httpx.Response(302, headers={"Location": "https://contoh.id/beranda"})
        return httpx.Response(200)

    hasil, _ = await analisis("https://contoh.id/undangan.apk", buat_handler(rute=rute))
    assert hasil.apk
    assert hasil.alasan_apk == ["Alamat tautan berakhiran .apk atau .xapk"]
    assert hasil.tingkat == "bahaya"


async def test_tujuan_ditolak_ssrf_menambah_skor() -> None:
    def rute(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "http://169.254.169.254/metadata"})

    hasil, _ = await analisis("https://contoh.com/", buat_handler(rute=rute))
    assert hasil.rantai.ditolak
    assert "Tautan mengarah ke alamat yang tidak wajar" in hasil.alasan
    assert BOBOT["tujuan_ditolak"] <= hasil.skor
    assert hasil.tls is None  # tidak ada handshake ke tujuan yang ditolak


async def test_domain_tidak_resolve_dan_tidak_menghitung_ganda_penolakan() -> None:
    # Resolver SSRF menjawab kosong: rantai ditolak "Domain tidak ditemukan".
    hasil, _ = await analisis(
        "https://hilang.contoh.com/",
        buat_handler(),
        dns_data=dns.resolver.NXDOMAIN(),
        peta={"hilang.contoh.com": []},
    )
    assert not hasil.dns.ada
    assert hasil.skor == BOBOT["dns_tidak_resolve"]
    assert hasil.tingkat == "waspada"


async def test_redirect_ke_domain_berbeda_dan_banyak_pengalihan() -> None:
    urutan = {
        "/": "https://b.contoh.net/1",
        "/1": "https://b.contoh.net/2",
        "/2": "https://b.contoh.net/3",
    }

    def rute(request: httpx.Request) -> httpx.Response:
        tujuan = urutan.get(request.url.path)
        if tujuan:
            return httpx.Response(302, headers={"Location": tujuan})
        return httpx.Response(200)

    hasil, _ = await analisis("https://a.contoh.com/", buat_handler(rute=rute))
    assert hasil.skor == round(BOBOT["redirect_domain_beda"] + BOBOT["banyak_pengalihan"], 2)
    assert "Tautan dialihkan ke situs lain" in hasil.alasan
    assert any("3 kali" in teks for teks in hasil.alasan)


async def test_tls_tidak_valid_dan_sertifikat_baru() -> None:
    from tests.unit.test_info_jaringan import galat_verifikasi

    sambung = SambungPalsu(galat=galat_verifikasi("certificate has expired"))
    async with klien_dengan(buat_handler()) as klien:
        hasil = await analisis_tautan(
            "https://contoh.com/",
            klien,
            resolver=ResolverDnsPalsu(DNS_ADA),
            resolver_ip=ResolverIp(),
            sambung=sambung,
        )
    assert hasil.skor == BOBOT["tls_tidak_valid"]
    assert "kedaluwarsa" in hasil.alasan[0]

    hasil, _ = await analisis("https://contoh.com/", buat_handler(), cert=sertifikat(umur_hari=2))
    assert hasil.skor == BOBOT["sertifikat_baru"]


async def test_host_ip_mentah_melewati_dns_dan_rdap() -> None:
    dipanggil: list[str] = []

    def rute(request: httpx.Request) -> httpx.Response:
        dipanggil.append(request.headers["Host"])
        return httpx.Response(200)

    hasil, _ = await analisis("http://93.184.216.34/login", buat_handler(rute=rute))
    assert hasil.dns.ada and hasil.dns.a == ["93.184.216.34"]
    assert hasil.umur is None
    assert "rdap.org" not in dipanggil
    # ip mentah 0.3 + kata "login" 0.1 + tanpa https 0.15
    assert hasil.skor == 0.55
    assert hasil.tingkat == "waspada"


async def test_skor_dipotong_ke_1() -> None:
    hasil, _ = await analisis(
        "http://user@xn--login-verifikasi.xyz:8080/", buat_handler(umur_hari=1)
    )
    assert hasil.skor <= 1.0


async def test_batas_waktu_total() -> None:
    class RantaiLambat(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            await asyncio.sleep(1)
            return httpx.Response(200)

    klien = buat_klien(ResolverIp(), RantaiLambat())
    async with klien:
        hasil = await analisis_tautan(
            "https://contoh.com/",
            klien,
            resolver=ResolverDnsPalsu(DNS_ADA),
            resolver_ip=ResolverIp(),
            sambung=SambungPalsu(sertifikat()),
            batas_waktu=0.05,
        )
    assert "batas waktu" in hasil.rantai.galat
    assert hasil.dns.galat
    assert hasil.tls is None and hasil.umur is None
    assert hasil.skor == 0.0
    assert any("tidak lengkap" in teks for teks in hasil.alasan)


async def test_klien_dibuat_sendiri_jika_tidak_diberikan() -> None:
    hasil = await analisis_tautan(
        "https://contoh.com/",
        resolver=ResolverDnsPalsu(DNS_ADA),
        resolver_ip=ResolverIp({"contoh.com": ["10.0.0.1"], "rdap.org": ["10.0.0.1"]}),
        sambung=SambungPalsu(sertifikat()),
    )
    assert hasil.rantai.ditolak  # klien sendiri tetap dilindungi SSRF


async def test_analisis_pesan_tautan_dua_url_bersamaan() -> None:
    teks = "Cek https://contoh.com/a dan http://promo.xyz/b sekarang"
    sambung = SambungPalsu(sertifikat(umur_hari=200))
    async with klien_dengan(buat_handler()) as klien:
        hasil = await analisis_pesan_tautan(
            teks,
            klien,
            resolver=ResolverDnsPalsu(DNS_ADA),
            resolver_ip=ResolverIp(),
            sambung=sambung,
        )
    assert [h.url for h in hasil] == ["https://contoh.com/a", "http://promo.xyz/b"]
    assert hasil[0].tingkat == "aman_sementara"
    assert hasil[1].skor >= BOBOT["tld_berisiko"]


async def test_analisis_pesan_tanpa_url_dan_batas_tiga_url() -> None:
    assert await analisis_pesan_tautan("tidak ada tautan di sini") == []
    teks = "https://a.contoh.com https://b.contoh.com https://c.contoh.com https://d.contoh.com"
    hasil = await analisis_pesan_tautan(
        teks,
        resolver=ResolverDnsPalsu(DNS_ADA),
        resolver_ip=ResolverIp({"a.contoh.com": ["10.0.0.1"]}),
        sambung=SambungPalsu(sertifikat()),
    )
    assert len(hasil) == 3
    assert hasil[0].rantai.ditolak


# ---------------------------------------------------------------- perbaikan peninjauan


async def test_url_rusak_tidak_membuat_crash() -> None:
    for url in ("https://contoh.id:abc/", "http://[::1/", "https://contoh.id:99999999/"):
        hasil = await analisis_tautan(
            url,
            resolver=ResolverDnsPalsu(DNS_ADA),
            resolver_ip=ResolverIp(),
            sambung=SambungPalsu(sertifikat()),
        )
        assert hasil.fitur.url_tidak_valid
        assert hasil.tingkat == "waspada"
        assert "Format tautan tidak wajar" in hasil.alasan
        assert hasil.alasan.count("Format tautan tidak wajar") == 1


async def test_pesan_dengan_url_rusak_dan_apk_tetap_bahaya() -> None:
    teks = "cek https://contoh.id:abc/ dan https://contoh.com/undangan.apk"
    hasil = await analisis_pesan_tautan(
        teks,
        resolver=ResolverDnsPalsu(DNS_ADA),
        resolver_ip=ResolverIp(),
        sambung=SambungPalsu(sertifikat()),
        klien=klien_dengan(buat_handler()),
    )
    apk = [h for h in hasil if h.apk]
    assert len(apk) == 1 and apk[0].tingkat == "bahaya"


async def test_exception_tak_terduga_per_url_jadi_waspada(monkeypatch) -> None:
    import app.services.analisis_tautan as modul

    async def meledak(*args, **kwargs):
        raise RuntimeError("tak terduga")

    monkeypatch.setattr(modul, "analisis_tautan", meledak)
    hasil = await analisis_pesan_tautan("https://contoh.com/ http://contoh.net/")
    assert [h.tingkat for h in hasil] == ["waspada", "waspada"]
    assert hasil[0].alasan == ["Tautan tidak bisa diperiksa"]
