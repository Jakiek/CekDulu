"""Test DNS, TLS, dan umur domain (rancangan §5). Tanpa akses jaringan sungguhan."""

from __future__ import annotations

import ssl
from datetime import UTC, datetime, timedelta

import dns.exception
import dns.resolver
import httpx

from app.services.info_jaringan import (
    MAKS_BYTE_RDAP,
    periksa_dns,
    periksa_tls,
    umur_domain,
)
from app.services.jaringan_aman import buat_klien

IP_PUBLIK = "93.184.216.34"


# ---------------------------------------------------------------- DNS


class Rdata:
    def __init__(self, teks: str) -> None:
        self.teks = teks

    def to_text(self) -> str:
        return self.teks


class ResolverDnsPalsu:
    def __init__(self, data: dict[str, list[str]] | Exception) -> None:
        self.data = data

    async def resolve(self, host: str, jenis: str):
        if isinstance(self.data, Exception):
            raise self.data
        isi = self.data.get(jenis, [])
        if not isi:
            raise dns.resolver.NoAnswer()
        return [Rdata(teks) for teks in isi]


async def test_dns_lengkap() -> None:
    resolver = ResolverDnsPalsu(
        {
            "A": [IP_PUBLIK],
            "AAAA": ["2606:2800:220:1::1"],
            "CNAME": ["host.layanan.example."],
            "MX": ["10 mail.contoh.id."],
        }
    )
    info = await periksa_dns("contoh.id", resolver)
    assert info.ada
    assert info.a == [IP_PUBLIK]
    assert info.aaaa == ["2606:2800:220:1::1"]
    assert info.cname == "host.layanan.example"
    assert info.mx == ["mail.contoh.id"]
    assert info.galat is None


async def test_dns_tanpa_jawaban_sama_sekali_berarti_tidak_ada() -> None:
    info = await periksa_dns("kosong.contoh.id", ResolverDnsPalsu({}))
    assert not info.ada
    assert info.galat is None


async def test_dns_nxdomain_bukan_galat() -> None:
    info = await periksa_dns("tidak-ada.contoh.id", ResolverDnsPalsu(dns.resolver.NXDOMAIN()))
    assert not info.ada
    assert info.galat is None
    assert info.a == []


async def test_dns_timeout_jadi_galat() -> None:
    info = await periksa_dns("lambat.contoh.id", ResolverDnsPalsu(dns.exception.Timeout()))
    assert not info.ada
    assert info.galat


async def test_dns_host_idn_diubah_ke_punycode() -> None:
    dilihat: list[str] = []

    class Pencatat(ResolverDnsPalsu):
        async def resolve(self, host: str, jenis: str):
            dilihat.append(host)
            return await super().resolve(host, jenis)

    await periksa_dns("münchen.de", Pencatat({"A": [IP_PUBLIK]}))
    assert set(dilihat) == {"xn--mnchen-3ya.de"}


async def test_dns_resolver_bawaan_dibuat_dengan_timeout_3_detik(monkeypatch) -> None:
    import app.services.info_jaringan as modul

    resolver = modul._resolver_bawaan()
    assert resolver.timeout == 3.0
    assert resolver.lifetime == 3.0


# ---------------------------------------------------------------- TLS


def _fmt(waktu: datetime) -> str:
    bulan = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()[waktu.month - 1]
    return f"{bulan} {waktu.day:2d} {waktu:%H:%M:%S} {waktu.year} GMT"


def sertifikat(umur_hari: int = 90, sisa_hari: int = 30) -> dict:
    sekarang = datetime.now(UTC)
    return {
        "notBefore": _fmt(sekarang - timedelta(days=umur_hari)),
        "notAfter": _fmt(sekarang + timedelta(days=sisa_hari)),
        "issuer": (
            (("countryName", "US"),),
            (("organizationName", "Let's Encrypt"),),
            (("commonName", "R11"),),
        ),
    }


class SslObjekPalsu:
    def __init__(self, cert: dict) -> None:
        self.cert = cert

    def getpeercert(self) -> dict:
        return self.cert


class WriterPalsu:
    def __init__(self, cert: dict) -> None:
        self.cert = cert
        self.ditutup = False

    def get_extra_info(self, nama: str):
        return SslObjekPalsu(self.cert)

    def close(self) -> None:
        self.ditutup = True

    async def wait_closed(self) -> None:
        return None


class SambungPalsu:
    def __init__(self, cert: dict | None = None, galat: Exception | None = None) -> None:
        self.cert = cert
        self.galat = galat
        self.panggilan: list[tuple] = []
        self.writer: WriterPalsu | None = None

    async def __call__(self, ip: str, port: int, *, ssl, server_hostname: str):
        self.panggilan.append((ip, port, server_hostname, ssl))
        if self.galat:
            raise self.galat
        self.writer = WriterPalsu(self.cert or {})
        return None, self.writer


async def resolver_publik(host: str) -> list[str]:
    return [IP_PUBLIK]


async def resolver_privat(host: str) -> list[str]:
    return ["10.0.0.5"]


def galat_verifikasi(pesan: str) -> ssl.SSLCertVerificationError:
    galat = ssl.SSLCertVerificationError(1, f"[SSL: CERTIFICATE_VERIFY_FAILED] {pesan}")
    galat.verify_message = pesan
    return galat


async def test_tls_valid_mengisi_penerbit_dan_umur() -> None:
    sambung = SambungPalsu(sertifikat(umur_hari=90, sisa_hari=30))
    info = await periksa_tls("contoh.id", sambung=sambung, resolver_ip=resolver_publik)
    assert info.valid is True
    assert info.penerbit == "Let's Encrypt"
    assert info.umur_sertifikat_hari == 90
    assert info.berlaku_sampai > info.berlaku_mulai
    ip, port, nama, konteks = sambung.panggilan[0]
    assert (ip, port, nama) == (IP_PUBLIK, 443, "contoh.id")
    assert konteks.verify_mode == ssl.CERT_REQUIRED and konteks.check_hostname
    assert sambung.writer.ditutup


async def test_tls_penerbit_jatuh_ke_common_name() -> None:
    cert = sertifikat()
    cert["issuer"] = ((("commonName", "CA Contoh"),),)
    info = await periksa_tls("contoh.id", sambung=SambungPalsu(cert), resolver_ip=resolver_publik)
    assert info.penerbit == "CA Contoh"


async def test_tls_host_idn_memakai_bentuk_punycode_untuk_sni() -> None:
    sambung = SambungPalsu(sertifikat())
    await periksa_tls("münchen.de", sambung=sambung, resolver_ip=resolver_publik)
    assert sambung.panggilan[0][2] == "xn--mnchen-3ya.de"


async def test_tls_kedaluwarsa() -> None:
    sambung = SambungPalsu(galat=galat_verifikasi("certificate has expired"))
    info = await periksa_tls("contoh.id", sambung=sambung, resolver_ip=resolver_publik)
    assert info.valid is False
    assert "kedaluwarsa" in info.alasan_tidak_valid


async def test_tls_nama_tidak_cocok() -> None:
    sambung = SambungPalsu(galat=galat_verifikasi("Hostname mismatch, certificate is not valid"))
    info = await periksa_tls("contoh.id", sambung=sambung, resolver_ip=resolver_publik)
    assert info.valid is False
    assert "tidak cocok" in info.alasan_tidak_valid


async def test_tls_penerbit_tidak_dikenal() -> None:
    sambung = SambungPalsu(galat=galat_verifikasi("self-signed certificate"))
    info = await periksa_tls("contoh.id", sambung=sambung, resolver_ip=resolver_publik)
    assert info.valid is False
    assert "tidak dikenal" in info.alasan_tidak_valid


async def test_tls_alasan_lain_umum() -> None:
    sambung = SambungPalsu(galat=galat_verifikasi("sesuatu yang aneh"))
    info = await periksa_tls("contoh.id", sambung=sambung, resolver_ip=resolver_publik)
    assert info.valid is False
    assert "tidak lolos" in info.alasan_tidak_valid


async def test_tls_ip_privat_ditolak_dan_tidak_menyambung() -> None:
    sambung = SambungPalsu(sertifikat())
    info = await periksa_tls("internal.contoh.id", sambung=sambung, resolver_ip=resolver_privat)
    assert info.valid is None
    assert info.alasan_tidak_valid
    assert sambung.panggilan == []


async def test_tls_error_jaringan_jadi_none() -> None:
    for galat in (ConnectionRefusedError(), ssl.SSLError("handshake gagal")):
        info = await periksa_tls(
            "contoh.id", sambung=SambungPalsu(galat=galat), resolver_ip=resolver_publik
        )
        assert info.valid is None
        assert info.alasan_tidak_valid


async def test_tls_timeout_jadi_none(monkeypatch) -> None:
    import app.services.info_jaringan as modul

    monkeypatch.setattr(modul, "BATAS_WAKTU_TLS", 0.01)

    async def lambat(*args, **kwargs):
        import asyncio

        await asyncio.sleep(1)

    info = await periksa_tls("contoh.id", sambung=lambat, resolver_ip=resolver_publik)
    assert info.valid is None
    assert "lama" in info.alasan_tidak_valid


async def test_tls_sertifikat_kosong_atau_rusak() -> None:
    kosong = await periksa_tls("contoh.id", sambung=SambungPalsu({}), resolver_ip=resolver_publik)
    assert kosong.valid is None
    rusak = await periksa_tls(
        "contoh.id",
        sambung=SambungPalsu({"notBefore": "bukan tanggal", "notAfter": "x"}),
        resolver_ip=resolver_publik,
    )
    assert rusak.valid is None


async def test_tls_penutupan_writer_yang_gagal_tidak_mengganggu() -> None:
    sambung = SambungPalsu(sertifikat())

    async def sambung_rusak(*args, **kwargs):
        _, writer = await sambung(*args, **kwargs)

        def tutup_gagal() -> None:
            raise OSError("sudah putus")

        writer.close = tutup_gagal
        return None, writer

    info = await periksa_tls("contoh.id", sambung=sambung_rusak, resolver_ip=resolver_publik)
    assert info.valid is True


# ---------------------------------------------------------------- RDAP


class ResolverIp:
    def __init__(self, peta: dict[str, list[str]] | None = None) -> None:
        self.peta = peta or {}

    async def __call__(self, host: str) -> list[str]:
        return self.peta.get(host, [IP_PUBLIK])


def klien_dengan(handler, peta: dict[str, list[str]] | None = None) -> httpx.AsyncClient:
    return buat_klien(ResolverIp(peta), httpx.MockTransport(handler))


def rdap(hari_lalu: int | None) -> dict:
    events = [{"eventAction": "last changed", "eventDate": "2020-01-01T00:00:00Z"}]
    if hari_lalu is not None:
        waktu = datetime.now(UTC) - timedelta(days=hari_lalu)
        events.append({"eventAction": "registration", "eventDate": waktu.isoformat()})
    return {"events": events}


async def test_rdap_registrasi_10_hari_lalu() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/domain/contoh.com"
        return httpx.Response(200, json=rdap(10))

    async with klien_dengan(handler) as klien:
        info = await umur_domain("contoh.com", klien)
    assert info.hari == 10
    assert info.galat is None
    assert info.sumber == "rdap.org"
    assert info.tanggal_daftar is not None


async def test_rdap_404_tidak_tersedia() -> None:
    async with klien_dengan(lambda r: httpx.Response(404)) as klien:
        info = await umur_domain("contoh.id", klien)
    assert info.hari is None
    assert info.galat == "Umur domain tidak tersedia"


async def test_rdap_status_lain_tidak_tersedia() -> None:
    async with klien_dengan(lambda r: httpx.Response(503)) as klien:
        info = await umur_domain("contoh.com", klien)
    assert info.hari is None
    assert info.galat.startswith("Umur domain tidak tersedia")


async def test_rdap_redirect_ke_registri() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers["Host"] == "rdap.org":
            return httpx.Response(
                302, headers={"Location": "https://rdap.registri.example/domain/contoh.com"}
            )
        assert request.headers["Host"] == "rdap.registri.example"
        return httpx.Response(200, json=rdap(400))

    async with klien_dengan(handler) as klien:
        info = await umur_domain("contoh.com", klien)
    assert info.hari == 400
    assert info.sumber == "rdap.registri.example"


async def test_rdap_terlalu_banyak_redirect() -> None:
    jumlah = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal jumlah
        jumlah += 1
        return httpx.Response(302, headers={"Location": "https://rdap.org/domain/lagi"})

    async with klien_dengan(handler) as klien:
        info = await umur_domain("contoh.com", klien)
    assert info.hari is None
    assert "pengalihan" in info.galat
    assert jumlah == 4  # 1 request awal + 3 pengalihan


async def test_rdap_body_lebih_dari_200kb_jadi_galat() -> None:
    besar = b'{"events": [], "x": "' + b"a" * (MAKS_BYTE_RDAP + 10) + b'"}'
    async with klien_dengan(lambda r: httpx.Response(200, content=besar)) as klien:
        info = await umur_domain("contoh.com", klien)
    assert info.hari is None
    assert "terlalu besar" in info.galat


async def test_rdap_redirect_ke_loopback_ditolak_tanpa_request() -> None:
    diterima: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        diterima.append(request.headers["Host"])
        return httpx.Response(302, headers={"Location": "https://127.0.0.1/domain/x"})

    async with klien_dengan(handler) as klien:
        info = await umur_domain("contoh.com", klien)
    assert info.hari is None
    assert "ditolak" in info.galat
    assert diterima == ["rdap.org"]


async def test_rdap_redirect_ke_host_privat_ditolak() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://rdap.dalam.example/x"})

    async with klien_dengan(handler, {"rdap.dalam.example": ["169.254.169.254"]}) as klien:
        info = await umur_domain("contoh.com", klien)
    assert info.hari is None
    assert "ditolak" in info.galat


async def test_rdap_tanpa_event_registrasi_atau_json_rusak() -> None:
    async with klien_dengan(lambda r: httpx.Response(200, json=rdap(None))) as klien:
        assert (await umur_domain("contoh.com", klien)).hari is None
    async with klien_dengan(lambda r: httpx.Response(200, content=b"bukan json")) as klien:
        assert (await umur_domain("contoh.com", klien)).hari is None
    async with klien_dengan(lambda r: httpx.Response(200, json=["daftar"])) as klien:
        assert (await umur_domain("contoh.com", klien)).hari is None
    tanggal_rusak = {"events": [{"eventAction": "registration", "eventDate": "kemarin"}]}
    async with klien_dengan(lambda r: httpx.Response(200, json=tanggal_rusak)) as klien:
        assert (await umur_domain("contoh.com", klien)).hari is None


async def test_rdap_error_jaringan_jadi_galat() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("putus")

    async with klien_dengan(handler) as klien:
        info = await umur_domain("contoh.com", klien)
    assert info.hari is None
    assert "tidak terjangkau" in info.galat


async def test_rdap_nama_domain_tidak_valid() -> None:
    async with klien_dengan(lambda r: httpx.Response(200)) as klien:
        assert (await umur_domain("", klien)).hari is None
        assert (await umur_domain("localhost", klien)).hari is None
        assert (await umur_domain("a" * 80 + ".com", klien)).hari is None


async def test_rdap_tanggal_tanpa_zona_dianggap_utc() -> None:
    waktu = (datetime.now(UTC) - timedelta(days=5)).replace(tzinfo=None).isoformat()
    data = {"events": [{"eventAction": "registration", "eventDate": waktu}]}
    async with klien_dengan(lambda r: httpx.Response(200, json=data)) as klien:
        assert (await umur_domain("contoh.com", klien)).hari == 5


# ---------------------------------------------------------------- perbaikan peninjauan


async def test_tls_port_tidak_lazim_tidak_menyambung() -> None:
    sambung = SambungPalsu(sertifikat())
    info = await periksa_tls("contoh.id", port=8443, sambung=sambung, resolver_ip=resolver_publik)
    assert info.valid is None
    assert info.alasan_tidak_valid == "Port tidak lazim"
    assert sambung.panggilan == []


async def test_tls_wait_closed_menggantung_dibatasi_waktu(monkeypatch) -> None:
    import asyncio

    import app.services.info_jaringan as modul

    monkeypatch.setattr(modul, "BATAS_WAKTU_TUTUP", 0.01)
    sambung = SambungPalsu(sertifikat())

    async def sambung_menggantung(*args, **kwargs):
        _, writer = await sambung(*args, **kwargs)

        async def gantung() -> None:
            await asyncio.sleep(5)

        writer.wait_closed = gantung
        return None, writer

    async with asyncio.timeout(2):
        info = await periksa_tls(
            "contoh.id", sambung=sambung_menggantung, resolver_ip=resolver_publik
        )
    assert info.valid is True


async def test_tls_host_ipv6_dibersihkan_dari_kurung() -> None:
    sambung = SambungPalsu(sertifikat())

    async def resolver_v6(host: str) -> list[str]:
        raise AssertionError("IP literal tidak perlu resolve")

    await periksa_tls("[2606:2800:220:1::1]", sambung=sambung, resolver_ip=resolver_v6)
    assert sambung.panggilan[0][2] == "2606:2800:220:1::1"


async def test_rdap_accept_encoding_identity() -> None:
    dilihat: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        dilihat.append(request.headers["Accept-Encoding"])
        return httpx.Response(200, json=rdap(1))

    async with klien_dengan(handler) as klien:
        await umur_domain("contoh.com", klien)
    assert dilihat == ["identity"]


async def test_rdap_content_length_besar_ditolak_lebih_awal() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, headers={"Content-Length": str(MAKS_BYTE_RDAP + 1)}, content=b"{}"
        )

    async with klien_dengan(handler) as klien:
        info = await umur_domain("contoh.com", klien)
    assert info.hari is None
    assert "terlalu besar" in info.galat


async def test_rdap_content_length_tidak_valid_diabaikan() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=rdap(2))

    async with klien_dengan(handler) as klien:
        info = await umur_domain("contoh.com", klien)
    assert info.hari == 2


async def test_rdap_timeout_total(monkeypatch) -> None:
    import asyncio

    import app.services.info_jaringan as modul

    monkeypatch.setattr(modul, "BATAS_WAKTU_RDAP", 0.02)

    class Lambat(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            await asyncio.sleep(1)
            return httpx.Response(200)

    async with buat_klien(ResolverIp(), Lambat()) as klien:
        info = await umur_domain("contoh.com", klien)
    assert info.hari is None
    assert info.galat.startswith("Umur domain tidak tersedia")
