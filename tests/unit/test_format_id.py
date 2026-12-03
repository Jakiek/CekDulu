from datetime import UTC, datetime

from app.format_id import angka_id, nama_algoritma, tanggal_indonesia, waktu_indonesia


def test_tanggal_iso_dengan_waktu_dan_tanpa_waktu():
    assert tanggal_indonesia("2026-12-03T01:10:43+00:00") == "3 Desember 2026"
    assert tanggal_indonesia("2026-01-31") == "31 Januari 2026"


def test_tanggal_tidak_valid_aman():
    assert tanggal_indonesia("kemarin") == "kemarin"
    assert tanggal_indonesia(None) == "-"
    assert tanggal_indonesia("") == "-"
    assert tanggal_indonesia("2026-13-45") == "2026-13-45"


def test_nama_algoritma():
    assert nama_algoritma("linear_svc") == "LinearSVC (SVM linear)"
    assert nama_algoritma("logreg") == "Regresi logistik"
    assert nama_algoritma("logistic_regression") == "Regresi logistik"
    assert nama_algoritma("multinomial_nb") == "Naive Bayes"
    assert nama_algoritma("nb") == "Naive Bayes"
    assert nama_algoritma("random_forest") == "random_forest"
    assert nama_algoritma(None) == "-"


def test_waktu_indonesia_dalam_wib():
    assert waktu_indonesia(datetime(2026, 12, 3, 7, 5, tzinfo=UTC)) == "3 Des 2026, 14.05"
    # Lewat tengah malam WIB: tanggal ikut maju.
    assert waktu_indonesia(datetime(2026, 12, 31, 18, 30, tzinfo=UTC)) == "1 Jan 2027, 01.30"
    assert waktu_indonesia(datetime(2026, 5, 9, 0, 0)) == "9 Mei 2026, 07.00"  # tanpa zona = UTC
    assert waktu_indonesia(None) == "-"


def test_angka_id_koma_desimal():
    assert angka_id(0.9216) == "0,922"
    assert angka_id(1) == "1,000"
    assert angka_id(0.5, desimal=1) == "0,5"
    assert angka_id(None) == "-"


def test_angka_id_dengan_tanda():
    assert angka_id(0.0126, tanda=True) == "+0,013"
    assert angka_id(-0.6, tanda=True) == "-0,600"
    assert angka_id(None, tanda=True) == "-"
