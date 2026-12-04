"""Ekstraksi URL dari pesan dan fitur struktur URL (rancangan §5, "Struktur URL").

Semua fungsi di sini murni: tidak ada akses jaringan. Daftar akhiran domain memakai
snapshot Public Suffix List bawaan paket ``tldextract`` (tanpa unduhan saat runtime).
"""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import tldextract

# Daftar awal pemendek URL. `wa.me` dan `linktr.ee` bukan pemendek, tetapi sama-sama
# menyembunyikan tujuan sebenarnya dari pembaca pesan.
PEMENDEK_URL = frozenset(
    {
        "bit.ly",
        "s.id",
        "tinyurl.com",
        "t.co",
        "cutt.ly",
        "shorturl.at",
        "rebrand.ly",
        "is.gd",
        "ow.ly",
        "rb.gy",
        "linktr.ee",
        "wa.me",
        "t.ly",
    }
)

# [placeholder: sumber daftar TLD berisiko (mis. statistik penyalahgunaan TLD dari Spamhaus/Interisle), perlu verifikasi sumber primer]  # noqa: E501
TLD_BERISIKO = frozenset(
    {"xyz", "top", "icu", "cyou", "buzz", "click", "monster", "rest", "sbs", "cfd"}
    | {"tk", "ml", "ga", "cf", "gq"}
)

# Kata yang sering dipakai pesan penipuan; dicocokkan sebagai potongan teks (huruf kecil).
KATA_MENCURIGAKAN = (
    "login",
    "verifikasi",
    "verify",
    "hadiah",
    "undian",
    "klaim",
    "bonus",
    "gratis",
    "blokir",
    "update",
    "konfirmasi",
    "akun",
    "secure",
    "promo",
    "apk",
    "undangan",
    "paket",
    "resi",
    "tagihan",
)

# Snapshot bawaan saja (suffix_list_urls kosong) dan tanpa cache di disk.
_TLD = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None)

_TANDA_UJUNG = ".,;:!?)]}'\""

_POLA_KANDIDAT = re.compile(
    r"""(?<![\w@./-])
    (?:
        https?://[^\s<>"']+
      |
        (?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,63}
        (?::\d{1,5})?
        (?:[/?\#][^\s<>"']*)?
    )""",
    re.IGNORECASE | re.VERBOSE,
)


def _host_kandidat(teks: str) -> str:
    sisa = re.sub(r"^[a-z][a-z0-9+.-]*://", "", teks, flags=re.IGNORECASE)
    return re.split(r"[/?#:]", sisa, maxsplit=1)[0]


def domain_valid(host: str) -> bool:
    ext = _TLD(host)
    return bool(ext.suffix and ext.domain)


def _url_terbaca(url: str) -> bool:
    """True jika URL punya host dan port yang bisa dibaca ``urlsplit``."""
    try:
        p = pecah_url(url)
        return bool(p.hostname) and (p.port is None or p.port >= 0)
    except ValueError:
        return False


def cari_url(teks: str, *, termasuk_tak_terbaca: bool = False) -> list[tuple[int, int, str]]:
    """Semua kemunculan URL di `teks` sebagai `(awal, akhir, url)`.

    `awal` dan `akhir` adalah posisi di teks asli (tanda baca di ujung tidak ikut), `url`
    adalah URL ternormalisasi (diberi `http://` jika telanjang). Ini satu-satunya aturan
    penerimaan URL di proyek: berskema, atau domain telanjang dengan akhiran publik yang
    valid, dan URL harus terbaca oleh `urlsplit` (host dan port). Tanpa dedup dan tanpa
    batas jumlah; itu urusan pemanggil.

    `termasuk_tak_terbaca=True` hanya untuk penyamaran data pribadi: URL berskema yang
    tak terbaca (misalnya port 99999) tetap dilaporkan supaya tetap bisa disensor.
    """
    hasil: list[tuple[int, int, str]] = []
    for cocok in _POLA_KANDIDAT.finditer(teks):
        kandidat = cocok.group(0).rstrip(_TANDA_UJUNG)
        akhir = cocok.start() + len(kandidat)
        if not re.match(r"https?://", kandidat, flags=re.IGNORECASE):
            if not domain_valid(_host_kandidat(kandidat)):
                continue
            kandidat = "http://" + kandidat
        if not termasuk_tak_terbaca and not _url_terbaca(kandidat):
            continue
        hasil.append((cocok.start(), akhir, kandidat))
    return hasil


def ekstrak_url(teks: str, maks: int = 5) -> list[str]:
    """Ambil URL dari teks pesan, urut kemunculan, tanpa duplikat, paling banyak `maks`."""
    hasil: list[str] = []
    for _, _, url in cari_url(teks):
        if url not in hasil:
            hasil.append(url)
        if len(hasil) >= maks:
            break
    return hasil


def pecah_url(url: str):
    """`urlsplit` yang menambahkan `http://` bila URL tanpa skema; bisa melempar ValueError."""
    if not re.match(r"^[a-z][a-z0-9+.-]*://", url, flags=re.IGNORECASE):
        url = "http://" + url
    return urlsplit(url)


def _domain_terdaftar_dari(ext) -> str:
    # `registered_domain` dinamai ulang di tldextract versi baru; dukung keduanya.
    if hasattr(ext, "top_domain_under_public_suffix"):
        return ext.top_domain_under_public_suffix
    return ext.registered_domain


def _ip_atau_none(host: str):
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        return None


def domain_terdaftar_dikenal(host: str) -> str | None:
    """Domain terdaftar (domain + suffix publik) dari `host`, atau None bila suffix publiknya
    tidak dikenali (mis. `korban.lokal`) atau host berupa alamat IP."""
    host = host.strip().lower().rstrip(".")
    if not host or _ip_atau_none(host) is not None:
        return None
    ext = _TLD(host)
    if not ext.suffix or not ext.domain:
        return None
    return f"{ext.domain}.{ext.suffix}"


def domain_terdaftar(url: str) -> str:
    """Domain terdaftar (mis. `bri.co.id`); untuk IP mengembalikan IP-nya."""
    try:
        host = pecah_url(url).hostname or ""
    except ValueError:
        return ""
    if _ip_atau_none(host) is not None:
        return host
    return _domain_terdaftar_dari(_TLD(host)) or host


@dataclass
class FiturUrl:
    host: str
    domain: str
    tld: str
    host_ip_mentah: bool
    punycode: bool
    jumlah_subdomain: int
    pemendek: bool
    tld_berisiko: bool
    kata_mencurigakan: list[str] = field(default_factory=list)
    path_apk: bool = False
    ada_userinfo: bool = False
    port_tidak_lazim: bool = False
    pakai_https: bool = False
    panjang_url: int = 0
    url_tidak_valid: bool = False


def ambil_fitur(url: str) -> FiturUrl:
    """Hitung fitur struktur dari satu URL (tanpa membuka tautannya)."""
    try:
        p = pecah_url(url)
        host = (p.hostname or "").lower()
        _ = p.port
    except ValueError:
        return FiturUrl(
            host="",
            domain="",
            tld="",
            host_ip_mentah=False,
            punycode=False,
            jumlah_subdomain=0,
            pemendek=False,
            tld_berisiko=False,
            panjang_url=len(url),
            url_tidak_valid=True,
        )
    ip = _ip_atau_none(host) is not None
    ext = _TLD(host)
    domain = host if ip else (_domain_terdaftar_dari(ext) or host)
    tld = "" if ip else ext.suffix.rsplit(".", 1)[-1]
    try:
        port = p.port
    except ValueError:
        port = None
    bahan = f"{host} {p.path} {p.query}".lower()
    return FiturUrl(
        host=host,
        domain=domain,
        tld=tld,
        host_ip_mentah=ip,
        punycode=any(label.startswith("xn--") for label in host.split(".")),
        jumlah_subdomain=0 if ip or not ext.subdomain else len(ext.subdomain.split(".")),
        pemendek=domain in PEMENDEK_URL,
        tld_berisiko=tld in TLD_BERISIKO,
        kata_mencurigakan=[k for k in KATA_MENCURIGAKAN if k in bahan],
        path_apk=p.path.lower().endswith((".apk", ".xapk")),
        ada_userinfo="@" in p.netloc,
        port_tidak_lazim=port is not None and port not in (80, 443),
        pakai_https=p.scheme.lower() == "https",
        panjang_url=len(url),
    )


def sinyal_risiko(f: FiturUrl) -> list[str]:
    """Kalimat alasan berbahasa awam untuk tiap sinyal yang aktif."""
    alasan: list[str] = []
    if f.url_tidak_valid:
        alasan.append("Format tautan tidak wajar")
    if f.host_ip_mentah:
        alasan.append("Alamat memakai angka IP, bukan nama situs")
    if f.punycode:
        alasan.append("Nama domain memakai huruf mirip (punycode)")
    if f.jumlah_subdomain >= 3:
        alasan.append("Alamat punya banyak lapis subdomain untuk meniru situs lain")
    if f.pemendek:
        alasan.append("Tautan memakai pemendek URL sehingga tujuan aslinya tersembunyi")
    if f.tld_berisiko:
        alasan.append(f"Akhiran domain .{f.tld} sering dipakai untuk situs penipuan")
    if f.kata_mencurigakan:
        daftar = ", ".join(f.kata_mencurigakan)
        alasan.append(f"Alamat memuat kata yang sering dipakai penipu: {daftar}")
    if f.path_apk:
        alasan.append("Tautan mengarah ke berkas aplikasi (.apk) yang bisa berisi virus")
    if f.ada_userinfo:
        alasan.append("Ada teks sebelum tanda @ yang bisa menipu mata")
    if f.port_tidak_lazim:
        alasan.append("Alamat memakai nomor port yang tidak lazim")
    return alasan
