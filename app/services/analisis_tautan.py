"""Analisis tautan: menggabungkan semua pemeriksaan jadi satu skor (rancangan §5).

Urutan kerja: fitur struktur URL, lalu rantai redirect + DNS + umur domain bersamaan,
lalu TLS pada host akhir, lalu deteksi APK. Semua request keluar lewat ``buat_klien``
dan ``resolve_aman`` (pelindung SSRF).

Keterbatasan: skor adalah heuristik, bukan probabilitas. Lihat ``CATATAN_KETERBATASAN``.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field, replace
from typing import Literal
from urllib.parse import urlsplit

import httpx

from app.services.apk import PESAN_APK, deteksi_apk
from app.services.fitur_url import (
    FiturUrl,
    ambil_fitur,
    domain_terdaftar,
    ekstrak_url,
    sinyal_risiko,
)
from app.services.info_jaringan import (
    InfoDns,
    InfoTls,
    InfoUmur,
    ResolverDns,
    Sambung,
    periksa_dns,
    periksa_tls,
    umur_domain,
)
from app.services.jaringan_aman import Resolver, buat_klien, resolve_dns
from app.services.rantai import HasilRantai, ikuti_rantai

type Tingkat = Literal["aman_sementara", "waspada", "bahaya"]

BATAS_WAKTU_ANALISIS = 15.0
MAKS_URL_PESAN = 3

# Bobot heuristik awal (keputusan desain), bukan angka dari sumber luar; dievaluasi ulang di Fase 8.
BOBOT: dict[str, float] = {
    "ip_mentah": 0.3,
    "punycode": 0.3,
    "subdomain_berlapis": 0.15,
    "pemendek": 0.15,
    "tld_berisiko": 0.2,
    "kata_mencurigakan": 0.1,
    "userinfo": 0.3,
    "port_tidak_lazim": 0.2,
    "dns_tidak_resolve": 0.3,
    "redirect_domain_beda": 0.2,
    "banyak_pengalihan": 0.1,
    "tanpa_https": 0.15,
    "tls_tidak_valid": 0.3,
    "sertifikat_baru": 0.1,
    "domain_baru": 0.3,
    "tujuan_ditolak": 0.3,
    "url_tidak_valid": 0.3,
}
BATAS_SKOR_GAGAL = 0.3  # = AMBANG_WASPADA: URL yang gagal diperiksa tidak dianggap aman
AMBANG_BAHAYA = 0.6
AMBANG_WASPADA = 0.3
AMBANG_UMUR_DOMAIN_HARI = 30  # rancangan §5
AMBANG_SERTIFIKAT_BARU_HARI = 7  # keputusan desain, ikut dievaluasi di Fase 8
AMBANG_PENGALIHAN = 3

CATATAN_KETERBATASAN = (
    "Tidak terdeteksi masalah bukan berarti aman. Server penipu bisa menyamarkan "
    "diri atau memberi respons berbeda untuk pemeriksa dan untuk HP korban."
)

# Sinyal struktur URL: kunci bobot -> kolom FiturUrl. Teks alasan diambil dari
# ``sinyal_risiko`` supaya kalimatnya satu sumber.
_SINYAL_STRUKTUR = {
    "ip_mentah": "host_ip_mentah",
    "punycode": "punycode",
    "subdomain_berlapis": "jumlah_subdomain",
    "pemendek": "pemendek",
    "tld_berisiko": "tld_berisiko",
    "kata_mencurigakan": "kata_mencurigakan",
    "userinfo": "ada_userinfo",
    "port_tidak_lazim": "port_tidak_lazim",
}


@dataclass
class HasilAnalisisUrl:
    url: str
    fitur: FiturUrl
    rantai: HasilRantai
    dns: InfoDns
    tls: InfoTls | None
    umur: InfoUmur | None
    apk: bool
    alasan_apk: list[str]
    skor: float
    tingkat: Tingkat
    alasan: list[str] = field(default_factory=list)


def _alasan_struktur(fitur: FiturUrl) -> list[tuple[float, str]]:
    netral = replace(
        fitur,
        host_ip_mentah=False,
        punycode=False,
        jumlah_subdomain=0,
        pemendek=False,
        tld_berisiko=False,
        kata_mencurigakan=[],
        path_apk=False,
        ada_userinfo=False,
        port_tidak_lazim=False,
        url_tidak_valid=False,
    )
    hasil: list[tuple[float, str]] = []
    if fitur.url_tidak_valid:
        hasil.append((BOBOT["url_tidak_valid"], "Format tautan tidak wajar"))
    for kunci, kolom in _SINYAL_STRUKTUR.items():
        teks = sinyal_risiko(replace(netral, **{kolom: getattr(fitur, kolom)}))
        if teks:
            hasil.append((BOBOT[kunci], teks[0]))
    return hasil


def _hitung(
    fitur: FiturUrl,
    rantai: HasilRantai,
    dns: InfoDns,
    tls: InfoTls | None,
    umur: InfoUmur | None,
    tanpa_https: bool,
) -> list[tuple[float, str]]:
    """Daftar (bobot, alasan) untuk semua sinyal non-APK yang aktif."""
    sinyal = _alasan_struktur(fitur)

    dns_mati = not dns.ada and dns.galat is None
    if dns_mati:
        sinyal.append((BOBOT["dns_tidak_resolve"], "Nama situs tidak terdaftar di internet (DNS)"))
    if rantai.ditolak and not dns_mati:
        sinyal.append((BOBOT["tujuan_ditolak"], "Tautan mengarah ke alamat yang tidak wajar"))

    pengalihan = max(0, len(rantai.lompatan) - 1)
    if pengalihan and domain_terdaftar(rantai.url_akhir) != fitur.domain:
        sinyal.append((BOBOT["redirect_domain_beda"], "Tautan dialihkan ke situs lain"))
    if pengalihan >= AMBANG_PENGALIHAN:
        sinyal.append((BOBOT["banyak_pengalihan"], f"Tautan dialihkan {pengalihan} kali"))

    if tanpa_https:
        sinyal.append((BOBOT["tanpa_https"], "Situs tidak memakai HTTPS"))
    if tls is not None and tls.valid is False:
        alasan = tls.alasan_tidak_valid or "Sertifikat keamanan situs bermasalah"
        sinyal.append((BOBOT["tls_tidak_valid"], alasan))
    if (
        tls is not None
        and tls.umur_sertifikat_hari is not None
        and tls.umur_sertifikat_hari < AMBANG_SERTIFIKAT_BARU_HARI
    ):
        sinyal.append((BOBOT["sertifikat_baru"], "Sertifikat keamanan situs baru dibuat"))
    if umur is not None and umur.hari is not None and umur.hari < AMBANG_UMUR_DOMAIN_HARI:
        sinyal.append(
            (BOBOT["domain_baru"], f"Situs ini baru didaftarkan sekitar {umur.hari} hari lalu")
        )
    return sinyal


def _tingkat(skor: float) -> Tingkat:
    if skor >= AMBANG_BAHAYA:
        return "bahaya"
    if skor >= AMBANG_WASPADA:
        return "waspada"
    return "aman_sementara"


async def _tahap_jaringan(
    url: str,
    fitur: FiturUrl,
    klien: httpx.AsyncClient,
    resolver: ResolverDns | None,
    resolver_ip: Resolver,
    sambung: Sambung | None,
) -> tuple[HasilRantai, InfoDns, InfoTls | None, InfoUmur | None]:
    if fitur.url_tidak_valid:
        pesan = "Format tautan tidak wajar"
        return (
            HasilRantai(url_awal=url, url_akhir=url, galat=pesan),
            InfoDns(ada=False, galat=pesan),
            None,
            None,
        )
    if fitur.host_ip_mentah:
        dns_tugas = asyncio.sleep(0, InfoDns(ada=True, a=[fitur.host]))
        umur_tugas = asyncio.sleep(0, None)
    else:
        dns_tugas = periksa_dns(fitur.host, resolver)
        umur_tugas = umur_domain(fitur.domain, klien)
    rantai, dns, umur = await asyncio.gather(ikuti_rantai(url, klien), dns_tugas, umur_tugas)

    tls: InfoTls | None = None
    try:
        akhir = urlsplit(rantai.url_akhir)
        host_akhir, port_akhir = akhir.hostname, akhir.port or 443
    except ValueError:
        return rantai, dns, None, umur
    if rantai.lompatan and akhir.scheme == "https" and host_akhir and not rantai.ditolak:
        tls = await periksa_tls(host_akhir, port_akhir, sambung, resolver_ip)
    return rantai, dns, tls, umur


async def analisis_tautan(
    url: str,
    klien: httpx.AsyncClient | None = None,
    resolver: ResolverDns | None = None,
    resolver_ip: Resolver = resolve_dns,
    sambung: Sambung | None = None,
    batas_waktu: float = BATAS_WAKTU_ANALISIS,
) -> HasilAnalisisUrl:
    """Analisis satu URL. Tidak melempar exception untuk galat jaringan atau penolakan SSRF.

    ``klien`` bila ``None`` dibuat dari ``buat_klien(resolver_ip)`` lalu ditutup di akhir.
    """
    fitur = ambil_fitur(url)
    milik_sendiri = klien is None
    if klien is None:
        klien = buat_klien(resolver_ip)
    try:
        try:
            async with asyncio.timeout(batas_waktu):
                rantai, dns, tls, umur = await _tahap_jaringan(
                    url, fitur, klien, resolver, resolver_ip, sambung
                )
        except TimeoutError:
            rantai = HasilRantai(
                url_awal=url, url_akhir=url, galat="Pemeriksaan tautan melewati batas waktu"
            )
            dns = InfoDns(ada=False, galat="Pemeriksaan melewati batas waktu")
            tls, umur = None, None
    finally:
        if milik_sendiri:
            await klien.aclose()

    try:
        apk, alasan_apk = deteksi_apk(rantai.url_akhir, rantai.header_akhir)
    except ValueError:  # URL rusak yang tidak terbaca urlsplit
        apk, alasan_apk = False, []
    if fitur.path_apk and not apk:
        apk = True
        alasan_apk = ["Alamat tautan berakhiran .apk atau .xapk"]
    elif fitur.path_apk and "Alamat akhir berakhiran .apk atau .xapk" not in alasan_apk:
        alasan_apk.append("Alamat tautan berakhiran .apk atau .xapk")

    tanpa_https = rantai.url_akhir.lower().startswith("http://")
    sinyal = _hitung(fitur, rantai, dns, tls, umur, tanpa_https)
    sinyal.sort(key=lambda s: -s[0])  # sort stabil: urutan terpenting dulu
    alasan = [teks for _, teks in sinyal]
    if rantai.galat and not rantai.ditolak:
        alasan.append(f"Pemeriksaan tidak lengkap: {rantai.galat}")

    if apk:
        skor = 1.0
        alasan = [PESAN_APK, *alasan]
    else:
        skor = round(min(1.0, sum(bobot for bobot, _ in sinyal)), 2)
    return HasilAnalisisUrl(
        url=url,
        fitur=fitur,
        rantai=rantai,
        dns=dns,
        tls=tls,
        umur=umur,
        apk=apk,
        alasan_apk=alasan_apk,
        skor=skor,
        tingkat="bahaya" if apk else _tingkat(skor),
        alasan=alasan,
    )


def _hasil_gagal(url: str) -> HasilAnalisisUrl:
    return HasilAnalisisUrl(
        url=url,
        fitur=ambil_fitur(url),
        rantai=HasilRantai(url_awal=url, url_akhir=url, galat="Tautan tidak bisa diperiksa"),
        dns=InfoDns(ada=False, galat="Tautan tidak bisa diperiksa"),
        tls=None,
        umur=None,
        apk=False,
        alasan_apk=[],
        skor=BATAS_SKOR_GAGAL,
        tingkat="waspada",
        alasan=["Tautan tidak bisa diperiksa"],
    )


async def analisis_pesan_tautan(
    teks: str,
    klien: httpx.AsyncClient | None = None,
    resolver: ResolverDns | None = None,
    resolver_ip: Resolver = resolve_dns,
    sambung: Sambung | None = None,
    batas_waktu: float = BATAS_WAKTU_ANALISIS,
) -> list[HasilAnalisisUrl]:
    """Ambil paling banyak ``MAKS_URL_PESAN`` URL dari pesan lalu analisis bersamaan."""
    daftar = ekstrak_url(teks, maks=MAKS_URL_PESAN)
    if not daftar:
        return []
    milik_sendiri = klien is None
    if klien is None:
        klien = buat_klien(resolver_ip)
    try:

        async def aman(url: str) -> HasilAnalisisUrl:
            try:
                return await analisis_tautan(
                    url, klien, resolver, resolver_ip, sambung, batas_waktu
                )
            except Exception:  # noqa: BLE001  # satu URL rusak tidak boleh menggagalkan pesan
                return _hasil_gagal(url)

        return list(await asyncio.gather(*(aman(url) for url in daftar)))
    finally:
        if milik_sendiri:
            await klien.aclose()
