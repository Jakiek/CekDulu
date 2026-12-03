"""Pemformat kecil untuk teks berbahasa Indonesia di halaman (tanpa locale sistem)."""

from __future__ import annotations

from datetime import date, datetime

BULAN = (
    "Januari",
    "Februari",
    "Maret",
    "April",
    "Mei",
    "Juni",
    "Juli",
    "Agustus",
    "September",
    "Oktober",
    "November",
    "Desember",
)

NAMA_ALGORITMA = {
    "linear_svc": "LinearSVC (SVM linear)",
    "logreg": "Regresi logistik",
    "logistic_regression": "Regresi logistik",
    "nb": "Naive Bayes",
    "naive_bayes": "Naive Bayes",
    "multinomial_nb": "Naive Bayes",
}


def tanggal_indonesia(nilai: object) -> str:
    """'2026-12-03T01:10:43+00:00' -> '3 Desember 2026'.

    Nilai tak valid tampil apa adanya; None atau kosong menjadi '-'.
    """
    if nilai is None:
        return "-"
    teks = str(nilai).strip()
    try:
        d: date = datetime.fromisoformat(teks).date()
    except ValueError:
        try:
            d = date.fromisoformat(teks)
        except ValueError:
            return teks or "-"
    return f"{d.day} {BULAN[d.month - 1]} {d.year}"


def nama_algoritma(nilai: object) -> str:
    """Nama ramah algoritma; nama yang tidak dikenal ditampilkan apa adanya."""
    if nilai is None:
        return "-"
    teks = str(nilai)
    return NAMA_ALGORITMA.get(teks.strip().lower(), teks)
