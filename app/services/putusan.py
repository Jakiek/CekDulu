"""Putusan akhir: menggabungkan hasil model teks dan pemeriksaan tautan.

Rancangan §2, §4 "Penjelasan", §5 "Deteksi APK" langkah 4-5, dan §9 "Disclaimer".
Fungsi murni: hasil model diterima sebagai nilai biasa (``HasilTeks``), tanpa impor ``app.ml``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from app.services.analisis_tautan import (
    AMBANG_BAHAYA,
    AMBANG_WASPADA,
    CATATAN_KETERBATASAN,
    HasilAnalisisUrl,
)
from app.services.apk import PESAN_APK, teks_menyebut_apk

type TingkatPutusan = Literal["aman", "waspada", "bahaya"]
type LabelTeks = Literal["normal", "penipuan", "promo"]

# Rancangan §9. # [placeholder: kanal pelaporan resmi yang terbaru]
DISCLAIMER = (
    "Hasil ini bantuan, bukan kepastian. Jika ragu, hubungi bank resmi atau lapor ke IASC/OJK."
)

JUDUL: dict[TingkatPutusan, str] = {
    "aman": "Belum terlihat tanda penipuan",
    "waspada": "Hati-hati, ada tanda mencurigakan",
    "bahaya": "Bahaya: kemungkinan besar penipuan",
}

SARAN: dict[TingkatPutusan, str] = {
    "bahaya": "Jangan klik tautan, jangan pasang aplikasi, dan jangan transfer. Hapus pesan ini.",
    "waspada": (
        "Jangan isi data pribadi atau kode OTP. "
        "Pastikan lewat kanal resmi (aplikasi atau nomor resmi bank)."
    ),
    "aman": ("Tetap teliti. Jika pesan meminta uang atau kode OTP, pastikan lewat kanal resmi."),
}

# Salinan teks halaman hasil (docs/desain-ui.md): kalimat penenang dan tindakan berikon.
# Isi tindakan: (id ikon di /static/ikon.svg, teks).
PENENANG: dict[TingkatPutusan, str] = {
    "bahaya": "Jangan panik. Jangan klik, balas, atau transfer apa pun dulu.",
    "waspada": "Tahan dulu. Periksa lewat jalur resmi sebelum bertindak.",
    "aman": "Tidak ada tanda bahaya yang jelas, tapi tetap hati-hati.",
}

TINDAKAN: dict[TingkatPutusan, list[tuple[str, str]]] = {
    "bahaya": [
        ("tautan-putus", "Jangan buka tautan atau pasang aplikasi dari pesan ini"),
        ("uang-coret", "Jangan transfer uang atau memberi kode OTP/PIN"),
        ("telepon-centang", "Hubungi bank atau kurir lewat nomor resmi di kartu atau aplikasinya"),
    ],
    "waspada": [
        ("pesan", "Jangan buru-buru membalas atau mengklik"),
        ("telepon-centang", "Cek kebenarannya lewat nomor atau situs resmi"),
        ("orang", "Tanyakan ke keluarga sebelum bertindak"),
    ],
    "aman": [
        ("centang", "Tidak ditemukan tanda penipuan yang jelas"),
        ("gembok", "Tetap jangan berikan OTP atau PIN ke siapa pun"),
    ],
}

# Batas berikut keputusan desain; dievaluasi ulang di Fase 8.
PEMICU_MAKS = 5

ALASAN_TEKS_APK = "Pesan menyebut file aplikasi (.apk)"
ALASAN_TEKS_PENIPUAN = "Isi pesan mirip pola penipuan"
ALASAN_UMUM = "Ada tanda mencurigakan pada pesan atau tautannya"
ALASAN_CADANGAN = "Tidak ada tanda mencurigakan yang ditemukan"
CATATAN_MODEL_MATI = "Model teks belum aktif; putusan hanya dari pemeriksaan tautan"
CATATAN_HANYA_TAUTAN = "Isinya hanya tautan, jadi dinilai dari pemeriksaan tautan."
CATATAN_PROMO = "Pesan ini tampaknya promosi"


@dataclass
class HasilTeks:
    label: LabelTeks
    probabilitas: dict[str, float]
    pemicu: list[str] = field(default_factory=list)


@dataclass
class Putusan:
    tingkat: TingkatPutusan
    judul: str
    skor: float
    label_teks: str | None
    keyakinan_teks: float | None
    alasan: list[str]
    alasan_utama: str
    saran: str
    ada_apk: bool
    domain: list[str]
    disclaimer: str
    catatan: list[str]


def _tingkat_dari_skor(skor: float) -> TingkatPutusan:
    if skor >= AMBANG_BAHAYA:
        return "bahaya"
    if skor >= AMBANG_WASPADA:
        return "waspada"
    return "aman"


def _tambah_unik(daftar: list[str], item: str) -> None:
    if item and item not in daftar:
        daftar.append(item)


def putuskan(
    teks_pesan: str,
    hasil_teks: HasilTeks | None,
    hasil_url: list[HasilAnalisisUrl],
    *,
    hanya_tautan: bool = False,
) -> Putusan:
    """Satu-satunya tempat aturan putusan.

    `hanya_tautan`: isi pesan hanya tautan (model teks tidak dipakai, `hasil_teks` None); yang
    ditampilkan catatan khusus, bukan "model belum aktif".
    """
    ada_apk = any(u.apk for u in hasil_url)
    menyebut_apk = teks_menyebut_apk(teks_pesan)

    # Skor gabungan = max(skor teks, skor URL tertinggi); keputusan desain, Fase 8.
    skor_teks = hasil_teks.probabilitas.get("penipuan", 0.0) if hasil_teks else 0.0
    skor_url = max((u.skor for u in hasil_url), default=0.0)
    skor = max(skor_teks, skor_url)
    # Keputusan desain (2 Des 2026, setelah uji dengan model sungguhan): pesan yang menyebut
    # .apk minimal berskor AMBANG_BAHAYA. Bank dan kurir resmi tidak mengirim aplikasi lewat
    # chat (kalimat PESAN_APK, §5). Tambahan +0,2 sebelumnya terlalu kecil: model (dataset
    # 2018) menilai pesan kurir ber-.apk sebagai promo sehingga putusannya aman. Dievaluasi
    # ulang di Fase 8.
    if menyebut_apk:
        skor = max(skor, AMBANG_BAHAYA)
    # APK di URL mana pun: langsung bahaya apa pun hasil model teks (§5 langkah 4).
    if ada_apk:
        skor = 1.0
    tingkat = _tingkat_dari_skor(skor)

    alasan: list[str] = []
    if ada_apk:
        alasan.append(PESAN_APK)
    if menyebut_apk:
        _tambah_unik(alasan, ALASAN_TEKS_APK)
    for u in sorted(hasil_url, key=lambda x: -x.skor):
        if u.skor >= AMBANG_WASPADA or u.apk:
            for teks in u.alasan:
                _tambah_unik(alasan, teks)
    if skor_teks >= AMBANG_WASPADA or (hasil_teks and hasil_teks.label == "penipuan"):
        _tambah_unik(alasan, ALASAN_TEKS_PENIPUAN)
    if not alasan and tingkat != "aman":
        alasan.append(ALASAN_UMUM)
    # Pemicu hanya menjelaskan kelas yang diprediksi model. Jika model menebak promo/normal
    # tetapi tingkat naik karena aturan (.apk atau skor URL), kata itu menyesatkan, jadi dilewati.
    if hasil_teks and hasil_teks.pemicu and hasil_teks.label == "penipuan":
        kata = ", ".join(f"*{k}*" for k in hasil_teks.pemicu[:PEMICU_MAKS])
        alasan.append(f"Kata yang memicu: {kata}")
    if not alasan:
        alasan.append(ALASAN_CADANGAN)
    # Kalimat generik saja: pemicu (kata dari pesan) tidak boleh jadi alasan utama.
    alasan_utama = next((a for a in alasan if not a.startswith("Kata yang memicu")), alasan[0])

    catatan: list[str] = []
    if hasil_teks is None:
        catatan.append(CATATAN_HANYA_TAUTAN if hanya_tautan else CATATAN_MODEL_MATI)
    elif hasil_teks.label == "promo" and tingkat == "aman":
        catatan.append(CATATAN_PROMO)
    if hasil_url:
        catatan.append(CATATAN_KETERBATASAN)

    domain: list[str] = []
    for u in hasil_url:
        _tambah_unik(domain, u.fitur.domain)

    label = hasil_teks.label if hasil_teks else None
    keyakinan = hasil_teks.probabilitas.get(hasil_teks.label) if hasil_teks else None
    return Putusan(
        tingkat=tingkat,
        judul=JUDUL[tingkat],
        skor=skor,
        label_teks=label,
        keyakinan_teks=keyakinan,
        alasan=alasan,
        alasan_utama=alasan_utama,
        saran=SARAN[tingkat],
        ada_apk=ada_apk,
        domain=domain,
        disclaimer=DISCLAIMER,
        catatan=catatan,
    )
