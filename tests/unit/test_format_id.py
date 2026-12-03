from app.format_id import nama_algoritma, tanggal_indonesia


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
