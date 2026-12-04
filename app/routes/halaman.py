"""Halaman Cek, Hasil, dan Tentang Model (rancangan §9, Fase 3).

`POST /cek` bekerja tanpa JavaScript (halaman penuh) dan dengan HTMX (hanya partial hasil).
Sesi browser tanpa akun: cookie `cekdulu_sesi` berisi token acak; di DB hanya hash-nya.
"""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import parse_qsl

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.db import ambil_sesi
from app.format_id import nama_algoritma, tanggal_indonesia
from app.ml.model import NAMA_BERKAS_METRICS, daftar_versi_disk, dir_versi
from app.routes import adalah_htmx, templates
from app.services.analisis_tautan import HasilAnalisisUrl
from app.services.gambar_qr import TENGGAT_ANTRE_DETIK, GambarDitolak, PemeriksaanGambarPenuh
from app.services.pemeriksaan import (
    PANJANG_TEKS_MAKS,
    HasilPemeriksaan,
    TeksTidakValid,
    hash_sesi,
    periksa_teks,
)
from app.services.pemeriksaan_qr import HasilGambarQr, periksa_gambar_qr
from app.services.putusan import PENENANG, TINDAKAN
from app.services.qris import HasilQris
from app.services.statistik import tugas_event
from app.services.versi_model import (
    PenyediaModel,
    catat_versi_pemeriksaan,
    dir_versi_bawaan,
    model_aktif,
)

logger = logging.getLogger(__name__)
router = APIRouter()
SesiDB = Annotated[AsyncSession, Depends(ambil_sesi)]

NAMA_COOKIE = "cekdulu_sesi"
BYTE_TOKEN_SESI = 16
# Keputusan desain: 5000 karakter x paling banyak 12 byte (emoji ter-URL-encode) = 60.000 < 64 KiB.
BATAS_BODY_FORM = 64 * 1024
BATAS_KOLOM_FORM = 20

_POLA_TOKEN_SESI = re.compile(r"[A-Za-z0-9_-]{22}")
_AWAL_PEMICU = "Kata yang memicu:"

NAMA_LABEL_TEKS = {"normal": "pesan biasa", "penipuan": "mirip penipuan", "promo": "promosi"}
NAMA_TINGKAT = {
    "aman": ("aman", "Aman sementara", "✓"),
    "aman_sementara": ("aman", "Aman sementara", "✓"),
    "waspada": ("waspada", "Waspada", "!"),
    "bahaya": ("bahaya", "Bahaya", "✕"),
}
# Teks keterbatasan model: tanpa angka; angka hanya dari metrics.json.
KETERBATASAN_MODEL = (
    "Model hanya membaca kata dan pola huruf di pesan; ia tidak memahami konteks percakapan.",
    "Model dilatih dari contoh pesan berbahasa Indonesia yang jumlah dan ragamnya terbatas, "
    "jadi modus penipuan baru bisa lolos.",
    "Skor tautan adalah heuristik, bukan probabilitas. Situs penipu bisa menyamarkan diri.",
    "Metrik dihitung dari satu test set yang dikunci; di pesan sungguhan hasilnya bisa berbeda.",
    "Test set utama berasal dari SMS tahun 2018. Modus yang lebih baru diukur dengan set terpisah "
    "yang kecil, sehingga angkanya kasar dan mudah bergeser.",
)

NAMA_MODUS = {
    "apk_kurir": "APK berkedok kurir",
    "apk_undangan": "APK berkedok undangan",
    "apk_tagihan": "APK berkedok tilang/tagihan",
    "apk_lain": "APK berkedok lain",
    "lowongan": "Lowongan kerja palsu",
    "investasi": "Investasi bodong",
    "judol": "Judi online",
    "qris": "QRIS palsu",
}
NAMA_MODUS_SAH = {
    "sah_kurir": "Kurir resmi",
    "sah_undangan": "Undangan biasa",
    "sah_tagihan": "Tagihan resmi",
    "sah_lowongan": "Lowongan wajar",
    "sah_keuangan": "Keuangan resmi",
    "sah_qris": "QRIS sah",
    "sah_umum": "Pesan sehari-hari",
}
_ANGKA_KATA = {2: "dua", 3: "tiga", 4: "empat", 5: "lima"}


# ------------------------------------------------------------------ form


class BodyTerlaluBesar(Exception):  # noqa: N818
    """Body form melewati `BATAS_BODY_FORM`."""


async def baca_form(request: Request, maks: int = BATAS_BODY_FORM) -> dict[str, str]:
    """Baca form `application/x-www-form-urlencoded` dengan batas ukuran.

    Parser sendiri (bukan `Form()` FastAPI) agar ukuran dibatasi sambil membaca stream dan
    tanpa dependensi multipart. Tipe isi lain dianggap form kosong.
    """
    ukuran = 0
    potongan: list[bytes] = []
    async for bagian in request.stream():
        ukuran += len(bagian)
        if ukuran > maks:
            raise BodyTerlaluBesar
        potongan.append(bagian)
    if "application/x-www-form-urlencoded" not in request.headers.get("content-type", "").lower():
        return {}
    try:
        pasangan = parse_qsl(
            b"".join(potongan).decode("utf-8", "replace"),
            keep_blank_values=True,
            max_num_fields=BATAS_KOLOM_FORM,
        )
    except ValueError:
        return {}
    return dict(pasangan)


# ------------------------------------------------------------------ sesi browser


def token_sesi_valid(token: str | None) -> bool:
    return token is not None and _POLA_TOKEN_SESI.fullmatch(token) is not None


def hash_sesi_dari_request(request: Request) -> str | None:
    token = request.cookies.get(NAMA_COOKIE)
    return hash_sesi(token) if token_sesi_valid(token) else None


def ambil_token_sesi(request: Request) -> tuple[str, str | None]:
    """(token yang dipakai, token baru atau None jika cookie lama masih sah)."""
    token = request.cookies.get(NAMA_COOKIE)
    if token is not None and token_sesi_valid(token):
        return token, None
    baru = secrets.token_urlsafe(BYTE_TOKEN_SESI)
    return baru, baru


def _cookie_aman(request: Request) -> bool:
    """Secure jika https, `COOKIE_SECURE=1`, atau `LINGKUNGAN=produksi` (uvicorn di belakang
    Caddy hanya melihat http, jadi skema saja tidak cukup di produksi)."""
    return (
        request.url.scheme == "https"
        or os.environ.get("COOKIE_SECURE") == "1"
        or os.environ.get("LINGKUNGAN", "").lower() == "produksi"
    )


def _pasang_cookie(respons: Response, request: Request, token: str) -> None:
    respons.set_cookie(
        NAMA_COOKIE,
        token,
        httponly=True,
        samesite="lax",
        secure=_cookie_aman(request),
        max_age=60 * 60 * 24 * 30,
    )


# ------------------------------------------------------------------ tampilan hasil


@dataclass
class KartuTautan:
    url: str
    domain: str
    kelas: str
    nama_tingkat: str
    ikon: str
    pengalihan: int
    dns: str
    tls: str
    umur: str
    apk: bool
    alasan: list[str] = field(default_factory=list)


def _teks_dns(u: HasilAnalisisUrl) -> str:
    if u.dns.ada:
        return "Terdaftar"
    if u.dns.galat:
        return "Tidak bisa diperiksa"
    return "Tidak terdaftar di internet"


def _teks_tls(u: HasilAnalisisUrl) -> str:
    if u.tls is None:
        if u.rantai.url_akhir.lower().startswith("http://"):
            return "Tidak memakai HTTPS"
        return "Tidak diperiksa"
    if u.tls.valid is True:
        penerbit = f", diterbitkan oleh {u.tls.penerbit}" if u.tls.penerbit else ""
        return f"Sertifikat sah{penerbit}"
    if u.tls.valid is False:
        return f"Bermasalah: {u.tls.alasan_tidak_valid or 'sertifikat tidak sah'}"
    return "Tidak bisa diperiksa"


def _kartu(u: HasilAnalisisUrl) -> KartuTautan:
    kelas, nama, ikon = NAMA_TINGKAT.get(u.tingkat, NAMA_TINGKAT["waspada"])
    hari = u.umur.hari if u.umur else None
    return KartuTautan(
        url=u.url,
        domain=u.fitur.domain or u.fitur.host or u.url,
        kelas=kelas,
        nama_tingkat=nama,
        ikon=ikon,
        pengalihan=max(0, len(u.rantai.lompatan) - 1),
        dns=_teks_dns(u),
        tls=_teks_tls(u),
        umur=f"Sekitar {hari} hari" if hari is not None else "Tidak tersedia",
        apk=u.apk,
        alasan=list(u.alasan),
    )


def konteks_hasil(hasil: HasilPemeriksaan) -> dict[str, Any]:
    p = hasil.putusan
    pemicu: list[str] = []
    alasan: list[str] = []
    for teks in p.alasan:
        if teks.startswith(_AWAL_PEMICU):
            kata = teks.removeprefix(_AWAL_PEMICU).replace("*", "")
            pemicu = [k.strip() for k in kata.split(",") if k.strip()]
        else:
            alasan.append(teks)
    kelas, nama, ikon = NAMA_TINGKAT[p.tingkat]
    persen = round(p.keyakinan_teks * 100) if p.keyakinan_teks is not None else None
    return {
        "hasil": hasil,
        "p": p,
        "kelas": kelas,
        "nama_tingkat": nama,
        "ikon": ikon,
        "penenang": PENENANG[p.tingkat],
        "tindakan": TINDAKAN[p.tingkat],
        "alasan": alasan,
        "pemicu": pemicu,
        "persen": persen,
        "nama_label": NAMA_LABEL_TEKS.get(p.label_teks or "", p.label_teks),
        "kartu": [_kartu(u) for u in hasil.hasil_url],
        "pemeriksaan_id": str(hasil.pemeriksaan_id),
    }


def _respons_cek(
    request: Request,
    konteks: dict[str, Any],
    teks: str,
    status_code: int,
    token_baru: str | None,
) -> Response:
    if adalah_htmx(request):
        partial = "_galat.html" if "pesan" in konteks else "_hasil.html"
        respons = templates.TemplateResponse(request, partial, konteks, status_code=status_code)
    else:
        isi = {**konteks, "teks": teks, "batas_teks": PANJANG_TEKS_MAKS}
        respons = templates.TemplateResponse(request, "index.html", isi, status_code=status_code)
    if token_baru:
        _pasang_cookie(respons, request, token_baru)
    return respons


# ------------------------------------------------------------------ route


@router.get("/", response_class=HTMLResponse)
async def beranda(request: Request) -> Response:
    return templates.TemplateResponse(
        request, "index.html", {"teks": "", "batas_teks": PANJANG_TEKS_MAKS}
    )


@router.post("/cek", response_class=HTMLResponse)
async def cek(request: Request, sesi: SesiDB) -> Response:
    token, token_baru = ambil_token_sesi(request)

    try:
        teks = (await baca_form(request)).get("teks", "")
    except BodyTerlaluBesar:
        pesan = f"Teks terlalu panjang. Maksimal {PANJANG_TEKS_MAKS} karakter."
        return _respons_cek(request, {"pesan": pesan}, "", 413, None)

    model = await model_aktif(request)
    mulai = time.perf_counter()
    try:
        hasil = await periksa_teks(sesi, teks, model, hash_sesi(token))
    except TeksTidakValid as galat:
        return _respons_cek(request, {"pesan": str(galat)}, teks, 422, token_baru)
    latensi_ms = (time.perf_counter() - mulai) * 1000
    await catat_versi_pemeriksaan(sesi, hasil.pemeriksaan_id, model)
    respons = _respons_cek(request, konteks_hasil(hasil), teks, 200, token_baru)
    # Event statistik anonim dikirim setelah respons terkirim (tugas latar belakang).
    respons.background = tugas_event("pesan", hasil, latensi_ms)
    return respons


# ------------------------------------------------------------------ cek gambar QR

PESAN_QR_TIDAK_TERBACA = (
    "QR tidak terbaca. Coba foto lebih dekat dan terang. "
    "Jika QR-nya ada di layar, pakai tangkapan layar."
)
PESAN_QR_BELUM_DIPILIH = "Pilih foto atau tangkapan layar QR dulu."
PESAN_QR_UNGGAHAN_RUSAK = "Unggahan tidak bisa dibaca. Coba pilih gambarnya lagi."
PESAN_QR_ISI_TIDAK_VALID = "Isi kode QR ini kosong atau terlalu panjang untuk diperiksa."
PESAN_QR_PENUH = "Sedang banyak pemeriksaan gambar, coba lagi sebentar."
# Batas bagian multipart yang diterima; form hanya berisi satu berkas `gambar`.
BATAS_BAGIAN_FORM_QR = 10
# Nominal QRIS yang dianggap wajar diformat: sampai 13 digit (spesifikasi EMVCo) + 2 desimal.
_POLA_NOMINAL = re.compile(r"\d{1,13}(?:\.\d{1,2})?")
KODE_RUPIAH = "360"  # ISO 4217


def format_nominal(nominal: str | None, mata_uang: str | None) -> str | None:
    """'25000' -> 'Rp25.000'; nilai yang bentuknya tidak wajar ditampilkan apa adanya (dipotong)."""
    if not nominal:
        return None
    if not _POLA_NOMINAL.fullmatch(nominal):
        return nominal[:30]
    bulat, _, pecahan = nominal.partition(".")
    angka = f"{int(bulat):,}".replace(",", ".")
    if pecahan.strip("0"):
        angka += "," + pecahan
    if mata_uang == KODE_RUPIAH:
        return f"Rp{angka}"
    return f"{angka} (kode mata uang {mata_uang or 'tidak diketahui'})"


def konteks_qris(q: HasilQris | None) -> dict[str, Any]:
    """Konteks kartu QRIS. `q` None: payload berawalan QRIS tetapi strukturnya rusak."""
    if q is None:
        return {"mode_qris": True, "q": None}
    jenis = {True: "Dinamis (kode baru tiap transaksi)", False: "Statis (kode dipakai berulang)"}
    return {
        "mode_qris": True,
        "q": {
            "merchant": q.merchant,
            "kota": q.kota,
            "crc_valid": q.crc_valid,
            "jenis": jenis.get(q.dinamis) if q.dinamis is not None else None,
            "nominal": format_nominal(q.nominal, q.mata_uang),
            "nasional": q.qris_nasional,
            "nama_dibersihkan": q.nama_dibersihkan,
        },
    }


def konteks_gambar_qr(hasil: HasilGambarQr) -> dict[str, Any]:
    if hasil.status == "isi":
        assert hasil.pemeriksaan is not None  # noqa: S101  (penyempit tipe)
        konteks = konteks_hasil(hasil.pemeriksaan)
        konteks["isi_qr"] = hasil.isi_singkat
        if hasil.berformat_qris:
            # Putusan dari alur pesan; nama merchant hanya keterangan tambahan.
            konteks["format_qris"] = True
            konteks["qris_info"] = konteks_qris(hasil.qris)["q"] if hasil.qris else None
    else:
        # Payload QRIS mentah tidak berguna bagi orang awam: hanya di bagian "Isi kode mentah".
        konteks = konteks_qris(hasil.qris)
        konteks["isi_mentah"] = hasil.isi_singkat
    konteks["jumlah_qr"] = hasil.jumlah_qr
    return konteks


def _respons_qr(
    request: Request, konteks: dict[str, Any], status_code: int, token_baru: str | None
) -> Response:
    if adalah_htmx(request):
        if "pesan" in konteks:
            partial = "_galat.html"
        elif "mode_qris" in konteks:
            partial = "_hasil_qris.html"
        else:
            partial = "_hasil.html"
        respons = templates.TemplateResponse(request, partial, konteks, status_code=status_code)
    else:
        isi = {**konteks, "teks": "", "batas_teks": PANJANG_TEKS_MAKS, "tab_aktif": "qr"}
        respons = templates.TemplateResponse(request, "index.html", isi, status_code=status_code)
    if token_baru:
        _pasang_cookie(respons, request, token_baru)
    return respons


class BodyTidakBisaDibaca(Exception):  # noqa: N818
    """Body bukan multipart yang sah."""


async def _baca_unggahan(request: Request) -> bytes | None:
    """Isi berkas `gambar` dari form multipart, atau None jika tidak ada atau kosong."""
    try:
        form = await request.form(max_files=BATAS_BAGIAN_FORM_QR, max_fields=BATAS_BAGIAN_FORM_QR)
    except StarletteHTTPException:
        raise BodyTidakBisaDibaca from None
    try:
        berkas = form.get("gambar")
        if not isinstance(berkas, UploadFile):
            return None
        return await berkas.read() or None
    finally:
        await form.close()


@router.post("/cek-qr", response_class=HTMLResponse)
async def cek_qr(request: Request, sesi: SesiDB) -> Response:
    token, token_baru = ambil_token_sesi(request)
    try:
        data = await _baca_unggahan(request)
    except BodyTidakBisaDibaca:
        return _respons_qr(request, {"pesan": PESAN_QR_UNGGAHAN_RUSAK}, 400, token_baru)
    if data is None:
        return _respons_qr(request, {"pesan": PESAN_QR_BELUM_DIPILIH}, 400, token_baru)

    model = await model_aktif(request)
    mulai = time.perf_counter()
    try:
        hasil = await periksa_gambar_qr(sesi, data, model, hash_sesi(token))
    except GambarDitolak as galat:
        return _respons_qr(request, {"pesan": galat.pesan}, 400, token_baru)
    except PemeriksaanGambarPenuh:
        respons = _respons_qr(request, {"pesan": PESAN_QR_PENUH}, 503, token_baru)
        respons.headers["Retry-After"] = str(int(TENGGAT_ANTRE_DETIK))
        return respons
    except TeksTidakValid:
        return _respons_qr(request, {"pesan": PESAN_QR_ISI_TIDAK_VALID}, 422, token_baru)
    if hasil.status == "tidak_terbaca":
        return _respons_qr(request, {"pesan": PESAN_QR_TIDAK_TERBACA}, 422, token_baru)
    latensi_ms = (time.perf_counter() - mulai) * 1000
    if hasil.status == "isi" and hasil.pemeriksaan_id is not None:
        await catat_versi_pemeriksaan(sesi, hasil.pemeriksaan_id, model)
    respons = _respons_qr(request, konteks_gambar_qr(hasil), 200, token_baru)
    if hasil.status == "isi" and hasil.pemeriksaan is not None:
        # Hanya isi QR yang menghasilkan putusan; kartu QRIS tanpa tautan tidak dinilai.
        respons.background = tugas_event("qr", hasil.pemeriksaan, latensi_ms)
    return respons


# ------------------------------------------------------------------ Tentang Model


def muat_metrics(path: Path) -> dict[str, Any] | None:
    """Isi `metrics.json`, atau None jika belum ada atau tidak terbaca."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _angka(nilai: object) -> int | None:
    return nilai if isinstance(nilai, int) and not isinstance(nilai, bool) else None


def _cara_memilih(m: dict[str, Any]) -> str | None:
    """Satu kalimat awam; jumlah algoritma dan lipatan dibaca dari `cv` di metrics."""
    if not m.get("kriteria_pemilihan"):
        return None
    cv = m.get("cv") if isinstance(m.get("cv"), dict) else {}
    hasil = cv.get("hasil") if isinstance(cv.get("hasil"), dict) else {}
    n_algo = _ANGKA_KATA.get(len(hasil), str(len(hasil))) if hasil else "beberapa"
    lipatan = _angka(cv.get("n_lipatan"))
    cv_teks = f"{lipatan}-fold cross-validation" if lipatan else "cross-validation"
    return (
        f"Dipilih dari {n_algo} algoritma lewat {cv_teks} pada data latih: "
        "F1 macro tertinggi, lalu recall penipuan."
    )


def _ringkas_modus_baru(m: dict[str, Any]) -> dict[str, Any] | None:
    """Ringkasan `uji_terpisah.modus_baru`; None jika tidak ada atau bentuknya tidak dikenal."""
    terpisah = m.get("uji_terpisah")
    u = terpisah.get("modus_baru") if isinstance(terpisah, dict) else None
    if not isinstance(u, dict):
        return None
    jml = u.get("jumlah_per_kelas") if isinstance(u.get("jumlah_per_kelas"), dict) else {}
    cm = u.get("confusion_matrix") if isinstance(u.get("confusion_matrix"), dict) else {}
    label = cm.get("urutan_label") if isinstance(cm.get("urutan_label"), list) else []
    matriks = cm.get("matriks") if isinstance(cm.get("matriks"), list) else []

    def sel(benar: str, prediksi: str) -> int | None:
        try:
            nilai = matriks[label.index(benar)][label.index(prediksi)]
        except (ValueError, IndexError, TypeError):
            return None
        return _angka(nilai)

    dikenali = sel("penipuan", "penipuan")
    total_penipuan = _angka(jml.get("penipuan"))
    # Pesan sah = kelas normal dan promo; "keliru" = diprediksi penipuan.
    sah_total = sah_keliru = 0
    sah_ada = True
    for kelas in ("normal", "promo"):
        keliru = sel(kelas, "penipuan")
        try:
            baris = matriks[label.index(kelas)]
            total = sum(n for n in baris if isinstance(n, int))
        except (ValueError, IndexError, TypeError):
            sah_ada = False
            break
        if keliru is None:
            sah_ada = False
            break
        sah_total += total
        sah_keliru += keliru

    kelompok = u.get("per_kelompok") if isinstance(u.get("per_kelompok"), dict) else {}
    penipuan_rinci: list[dict[str, Any]] = []
    sah_rinci: list[dict[str, Any]] = []
    for kode, v in kelompok.items():
        if not isinstance(v, dict):
            continue
        sah = str(kode).startswith("sah_")
        nama = (NAMA_MODUS_SAH if sah else NAMA_MODUS).get(str(kode), str(kode))
        baris_k = {"nama": nama, "jumlah": v.get("jumlah"), "benar": v.get("benar")}
        (sah_rinci if sah else penipuan_rinci).append({**baris_k, "_kode": str(kode)})
    urut_penipuan = {k: i for i, k in enumerate(NAMA_MODUS)}
    urut_sah = {k: i for i, k in enumerate(NAMA_MODUS_SAH)}
    penipuan_rinci.sort(key=lambda r: (urut_penipuan.get(r["_kode"], 99), r["_kode"]))
    sah_rinci.sort(key=lambda r: (urut_sah.get(r["_kode"], 99), r["_kode"]))

    ndl = u.get("near_duplikat_latih") if isinstance(u.get("near_duplikat_latih"), dict) else {}
    persen = ndl.get("persen")
    return {
        "total": _angka(jml.get("total")),
        "accuracy": u.get("accuracy"),
        "recall_penipuan": u.get("recall_penipuan"),
        "dikenali": dikenali,
        "total_penipuan": total_penipuan,
        "sah_total": sah_total if sah_ada else None,
        "sah_keliru": sah_keliru if sah_ada else None,
        "modus": penipuan_rinci,
        "sah": sah_rinci,
        "near_duplikat_persen": (
            f"{persen:.1f}".replace(".", ",") if isinstance(persen, int | float) else None
        ),
    }


def _ringkas_metrics(m: dict[str, Any]) -> dict[str, Any]:
    uji = m.get("test") if isinstance(m.get("test"), dict) else {}
    per_kelas = uji.get("per_kelas") if isinstance(uji.get("per_kelas"), dict) else {}
    cm = uji.get("confusion_matrix") if isinstance(uji.get("confusion_matrix"), dict) else {}
    jumlah = m.get("jumlah_data") if isinstance(m.get("jumlah_data"), dict) else {}
    penipuan = per_kelas.get("penipuan") if isinstance(per_kelas.get("penipuan"), dict) else {}
    return {
        "versi": m.get("versi"),
        "tanggal": tanggal_indonesia(m.get("tanggal")),
        "algoritma": nama_algoritma(m.get("algoritma")),
        "cara_memilih": _cara_memilih(m),
        "nama_label": NAMA_LABEL_TEKS,
        "modus_baru": _ringkas_modus_baru(m),
        "latih": jumlah.get("latih"),
        "uji": jumlah.get("uji"),
        "f1_macro": uji.get("f1_macro"),
        "accuracy": uji.get("accuracy"),
        "recall_penipuan": penipuan.get("recall"),
        "per_kelas": per_kelas,
        "label_cm": cm.get("urutan_label") or [],
        "matriks": cm.get("matriks") or [],
    }


async def path_metrics_aktif(request: Request) -> Path | None:
    """`metrics.json` model yang sedang dipakai.

    Urutan: `METRICS_PATH` (override operator), versi aktif menurut `PenyediaModel`, lalu versi
    terbaru di folder versi (aplikasi tanpa penyedia, mis. diuji tanpa lifespan atau DB).
    """
    dari_env = os.environ.get("METRICS_PATH")
    if dari_env:
        return Path(dari_env)
    penyedia: PenyediaModel | None = getattr(request.app.state, "penyedia_model", None)
    if penyedia is not None:
        await penyedia.ambil()
        if penyedia.path_metrics is not None:
            return penyedia.path_metrics
    dasar = dir_versi_bawaan()
    terbaru = daftar_versi_disk(dasar)
    return dir_versi(dasar, terbaru[0]) / NAMA_BERKAS_METRICS if terbaru else None


@router.get("/tentang-model", response_class=HTMLResponse)
async def tentang_model(request: Request) -> Response:
    path = await path_metrics_aktif(request)
    metrics = muat_metrics(path) if path is not None else None
    return templates.TemplateResponse(
        request,
        "tentang_model.html",
        {
            "m": _ringkas_metrics(metrics) if metrics else None,
            "keterbatasan": KETERBATASAN_MODEL,
        },
    )


@router.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}
