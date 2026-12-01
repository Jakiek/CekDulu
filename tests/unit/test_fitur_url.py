import pytest

from app.services.fitur_url import (
    ambil_fitur,
    cari_url,
    domain_terdaftar,
    ekstrak_url,
    sinyal_risiko,
)


@pytest.mark.parametrize(
    ("teks", "harapan"),
    [
        (
            "Selamat! Anda menang undian BRI Rp50.000.000. Klaim di bri-hadiah.xyz/klaim "
            "sebelum 10.30 WIB.",
            ["http://bri-hadiah.xyz/klaim"],
        ),
        (
            "Buka https://bca.co.id/login dan http://a.id/x",
            ["https://bca.co.id/login", "http://a.id/x"],
        ),
        ("cek bit.ly/abc lalu bit.ly/abc lagi", ["http://bit.ly/abc"]),
        ("Lihat (https://bri.co.id/info).", ["https://bri.co.id/info"]),
        ("Klik https://x.id/a, atau https://y.id/b!", ["https://x.id/a", "https://y.id/b"]),
        ("kunjungi www.contoh.com/promo.", ["http://www.contoh.com/promo"]),
        ("hubungi cs@bank.com untuk bantuan", []),
        ("Transfer Rp1.500.000 pukul 10.30 ya", []),
        ("versi 3.14.2 dan 192.168.1", []),
        ("domain acak foo.zzzzqq tidak dikenal", []),
        ("Halo tidak ada tautan di sini", []),
        ("http://203.0.113.5:8080/x.apk", ["http://203.0.113.5:8080/x.apk"]),
    ],
)
def test_ekstrak_url(teks, harapan):
    assert ekstrak_url(teks) == harapan


def test_ekstrak_url_batas_maks():
    teks = " ".join(f"a{i}.com" for i in range(10))
    assert len(ekstrak_url(teks)) == 5
    assert len(ekstrak_url(teks, maks=2)) == 2


@pytest.mark.parametrize(
    ("url", "harapan"),
    [
        ("https://login.bri.co.id.hadiah.xyz/a", "hadiah.xyz"),
        ("https://www.bri.co.id", "bri.co.id"),
        ("http://situs.go.id/x", "situs.go.id"),
        ("http://fti.ugm.ac.id", "ugm.ac.id"),
        ("http://192.168.1.10/x", "192.168.1.10"),
        ("bit.ly/abc", "bit.ly"),
        ("http://localhost/x", "localhost"),
    ],
)
def test_domain_terdaftar(url, harapan):
    assert domain_terdaftar(url) == harapan


def test_fitur_ip_mentah():
    f = ambil_fitur("http://203.0.113.5/login")
    assert f.host_ip_mentah and f.domain == "203.0.113.5" and f.tld == ""
    assert f.jumlah_subdomain == 0
    assert not f.pakai_https


def test_fitur_ipv6():
    f = ambil_fitur("http://[2001:db8::1]:8080/")
    assert f.host_ip_mentah and f.port_tidak_lazim


def test_fitur_punycode():
    f = ambil_fitur("https://xn--bca-xxx.com/")
    assert f.punycode and f.pakai_https
    assert "Nama domain memakai huruf mirip (punycode)" in sinyal_risiko(f)


def test_fitur_userinfo():
    f = ambil_fitur("http://bank.co.id@situs.xyz/x")
    assert f.ada_userinfo and f.host == "situs.xyz" and f.tld_berisiko
    assert "Ada teks sebelum tanda @ yang bisa menipu mata" in sinyal_risiko(f)


def test_fitur_port():
    assert ambil_fitur("http://contoh.id:8080/").port_tidak_lazim
    assert not ambil_fitur("https://contoh.id:443/").port_tidak_lazim
    assert not ambil_fitur("http://contoh.id/").port_tidak_lazim
    assert not ambil_fitur("http://contoh.id:abc/").port_tidak_lazim


def test_fitur_path_apk():
    assert ambil_fitur("http://x.id/Undangan.APK").path_apk
    assert ambil_fitur("http://x.id/a.xapk").path_apk
    assert not ambil_fitur("http://x.id/a.apk.html").path_apk


def test_fitur_subdomain_bertingkat():
    f = ambil_fitur("https://a.b.c.hadiah.xyz/")
    assert f.jumlah_subdomain == 3 and f.domain == "hadiah.xyz"
    assert any("subdomain" in s for s in sinyal_risiko(f))
    assert ambil_fitur("https://a.b.contoh.com/").jumlah_subdomain == 2
    assert not any("subdomain" in s for s in sinyal_risiko(ambil_fitur("https://a.b.contoh.com/")))


def test_fitur_pemendek():
    f = ambil_fitur("https://bit.ly/abc")
    assert f.pemendek
    assert "Tautan memakai pemendek URL sehingga tujuan aslinya tersembunyi" in sinyal_risiko(f)


def test_fitur_kata_dan_tld():
    f = ambil_fitur("http://bri-hadiah.xyz/Klaim?x=Verifikasi")
    assert f.kata_mencurigakan == ["verifikasi", "hadiah", "klaim"]
    assert f.tld == "xyz" and f.tld_berisiko
    s = sinyal_risiko(f)
    assert any(".xyz" in x for x in s) and any("hadiah" in x for x in s)


def test_fitur_apk_sinyal():
    s = sinyal_risiko(ambil_fitur("http://x.id/a.apk"))
    assert any(".apk" in x for x in s)


def test_fitur_port_sinyal():
    assert "Alamat memakai nomor port yang tidak lazim" in sinyal_risiko(
        ambil_fitur("http://contoh.id:8080/")
    )


def test_fitur_ip_sinyal():
    assert "Alamat memakai angka IP, bukan nama situs" in sinyal_risiko(
        ambil_fitur("http://1.2.3.4/")
    )


def test_url_aman_tanpa_sinyal():
    f = ambil_fitur("https://www.bca.co.id/id/individu")
    assert f.domain == "bca.co.id" and f.tld == "id" and f.jumlah_subdomain == 1
    assert f.panjang_url == len("https://www.bca.co.id/id/individu")
    assert sinyal_risiko(f) == []


def test_ekstrak_url_membuang_url_rusak() -> None:
    from app.services.fitur_url import ekstrak_url

    assert ekstrak_url("cek https://contoh.id:abc/ ini") == []
    assert ekstrak_url("x http://[::1/ y https://ok.id/") == ["https://ok.id/"]


def test_ambil_fitur_url_rusak_tidak_melempar() -> None:
    from app.services.fitur_url import ambil_fitur, domain_terdaftar, sinyal_risiko

    f = ambil_fitur("http://[::1/")
    assert f.url_tidak_valid
    assert "Format tautan tidak wajar" in sinyal_risiko(f)
    assert ambil_fitur("https://contoh.id:abc/").url_tidak_valid
    assert domain_terdaftar("http://[::1/") == ""


def test_cari_url_posisi_dan_normalisasi():
    teks = "Buka bit.ly/abc, lalu https://a.com/x?y=1. Selesai"
    hasil = cari_url(teks)
    assert [u for _, _, u in hasil] == ["http://bit.ly/abc", "https://a.com/x?y=1"]
    assert [teks[a:b] for a, b, _ in hasil] == ["bit.ly/abc", "https://a.com/x?y=1"]


def test_cari_url_tanpa_dedup_dan_tanpa_batas():
    teks = " ".join(["a.com/x"] * 8)
    assert len(cari_url(teks)) == 8
    assert ekstrak_url(teks) == ["http://a.com/x"]


def test_cari_url_tolak_tak_terbaca_kecuali_diminta():
    teks = "http://a.com:99999/x"
    assert cari_url(teks) == []
    assert len(cari_url(teks, termasuk_tak_terbaca=True)) == 1
