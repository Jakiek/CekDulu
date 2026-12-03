"""Pemformat kecil untuk teks berbahasa Indonesia di halaman (tanpa locale sistem)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone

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

BULAN_SINGKAT = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "Mei",
    "Jun",
    "Jul",
    "Agu",
    "Sep",
    "Okt",
    "Nov",
    "Des",
)
# Waktu Indonesia Barat (UTC+7), tanpa database zona waktu sistem; Indonesia tidak memakai DST.
WIB = timezone(timedelta(hours=7), "WIB")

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


def waktu_indonesia(nilai: datetime | None) -> str:
    """datetime -> '3 Des 2026, 14.05' dalam WIB; tanpa zona dianggap UTC; None menjadi '-'."""
    if nilai is None:
        return "-"
    if nilai.tzinfo is None:
        nilai = nilai.replace(tzinfo=UTC)
    w = nilai.astimezone(WIB)
    return f"{w.day} {BULAN_SINGKAT[w.month - 1]} {w.year}, {w.hour:02d}.{w.minute:02d}"


def angka_id(nilai: float | None, desimal: int = 3, *, tanda: bool = False) -> str:
    """0.9216 -> '0,922'; dengan `tanda=True`, 0.0126 -> '+0,013'. None menjadi '-'."""
    if nilai is None:
        return "-"
    teks = f"{nilai:+.{desimal}f}" if tanda else f"{nilai:.{desimal}f}"
    return teks.replace(".", ",")
