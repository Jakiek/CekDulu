"""Agregasi harian (`agregasi_harian`) dan pembacaan statistik (`statistik_baca`)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from functions import logika
from functions.logika import agregasi_harian, baca_statistik, hitung_statistik
from tests.functions.wadah_palsu import WadahPalsu

SEKARANG = datetime(2026, 12, 4, 9, 30, tzinfo=UTC)
HARI_INI = "2026-12-04"
KEMARIN = "2026-12-03"


def ev(tanggal: str, n: int = 0, **ubah) -> dict:
    dasar = {
        "id": f"{tanggal}-{n}",
        "tanggal": tanggal,
        "waktu": f"{tanggal}T08:00:00Z",
        "jenis": "pesan",
        "tingkat": "aman",
        "label": "normal",
        "domain": None,
        "ada_apk": False,
        "latensi_ms": 100,
    }
    return {**dasar, **ubah}


def contoh_event_hari_ini() -> list[dict]:
    return [
        ev(HARI_INI, 1, tingkat="bahaya", label="penipuan", domain="a.xyz", ada_apk=True),
        ev(HARI_INI, 2, tingkat="bahaya", label="penipuan", domain="a.xyz"),
        ev(HARI_INI, 3, tingkat="waspada", label="promo", domain="b.top", jenis="qr"),
        ev(HARI_INI, 4, tingkat="aman", label="normal", domain="aman.co.id"),
        ev(HARI_INI, 5, tingkat="aman", label=None, jenis="qr"),
        ev(HARI_INI, 6, tingkat="waspada", label=None, domain=None),
    ]


def jalankan(wadah_events: WadahPalsu, wadah_stat: WadahPalsu, jam=SEKARANG) -> list[str]:
    return agregasi_harian(wadah_events, wadah_stat, lambda: jam)


def statistik_per_tanggal(wadah: WadahPalsu) -> dict[str, dict]:
    return {d["tanggal"]: d for d in wadah.dokumen}


def tanpa_waktu(dok: dict) -> dict:
    return {k: v for k, v in dok.items() if k not in {"diperbarui", "_ts"}}


def test_hitung_statistik_semua_bagian():
    d = hitung_statistik(contoh_event_hari_ini(), HARI_INI, SEKARANG)
    assert d["id"] == d["tanggal"] == HARI_INI
    assert d["total"] == 6
    assert d["per_tingkat"] == {"aman": 2, "waspada": 2, "bahaya": 2}
    assert d["per_label"] == {"normal": 1, "penipuan": 2, "promo": 1}
    assert d["per_jenis"] == {"pesan": 4, "qr": 2}
    assert d["jumlah_apk"] == 1
    # Domain dari tingkat aman (aman.co.id) tidak ikut; tanpa domain tidak dihitung.
    assert d["domain_teratas"] == [["a.xyz", 2], ["b.top", 1]]
    assert d["diperbarui"] == "2026-12-04T09:30:00Z"


def test_hari_tanpa_event_menghasilkan_nol_bukan_hilang():
    d = hitung_statistik([], HARI_INI, SEKARANG)
    assert d["total"] == 0 and d["domain_teratas"] == [] and d["jumlah_apk"] == 0
    assert d["per_tingkat"] == {"aman": 0, "waspada": 0, "bahaya": 0}


def test_domain_teratas_sepuluh_terbanyak_urut_jumlah_lalu_nama():
    events = []
    for i in range(12):  # domain d00..d11, jumlah event 12 - i
        events += [
            ev(HARI_INI, i * 100 + k, tingkat="bahaya", domain=f"d{i:02d}.xyz")
            for k in range(12 - i)
        ]
    d = hitung_statistik(events, HARI_INI, SEKARANG)
    nama = [x[0] for x in d["domain_teratas"]]
    assert len(nama) == 10 and nama[0] == "d00.xyz" and nama[-1] == "d09.xyz"
    assert [x[1] for x in d["domain_teratas"]] == list(range(12, 2, -1))


def test_domain_seri_diurutkan_menurut_nama_dan_tidak_bergantung_urutan_masuk():
    events = [
        ev(HARI_INI, 1, tingkat="bahaya", domain="b.xyz"),
        ev(HARI_INI, 2, tingkat="bahaya", domain="a.xyz"),
    ]
    maju = hitung_statistik(events, HARI_INI, SEKARANG)
    mundur = hitung_statistik(list(reversed(events)), HARI_INI, SEKARANG)
    assert maju == mundur and maju["domain_teratas"] == [["a.xyz", 1], ["b.xyz", 1]]


def test_agregasi_hanya_hari_ini_dan_kemarin():
    events = WadahPalsu(
        contoh_event_hari_ini()
        + [ev(KEMARIN, 1, tingkat="bahaya", domain="k.xyz"), ev("2026-12-02", 1)]
    )
    stat = WadahPalsu()
    assert jalankan(events, stat) == [KEMARIN, HARI_INI]
    per_tanggal = statistik_per_tanggal(stat)
    assert set(per_tanggal) == {KEMARIN, HARI_INI}
    assert per_tanggal[HARI_INI]["total"] == 6
    assert per_tanggal[KEMARIN]["total"] == 1
    assert per_tanggal[KEMARIN]["domain_teratas"] == [["k.xyz", 1]]


def test_event_hari_lain_tidak_ikut_terhitung():
    events = WadahPalsu(contoh_event_hari_ini() + [ev("2026-12-05", 1), ev("2026-12-02", 1)])
    stat = WadahPalsu()
    jalankan(events, stat)
    assert statistik_per_tanggal(stat)[HARI_INI]["total"] == 6


def test_agregasi_idempoten():
    events = WadahPalsu(contoh_event_hari_ini() + [ev(KEMARIN, 1)])
    stat = WadahPalsu()
    jalankan(events, stat)
    pertama = [tanpa_waktu(d) for d in sorted(stat.dokumen, key=lambda d: d["tanggal"])]
    for _ in range(3):
        jalankan(events, stat, SEKARANG + timedelta(minutes=10))
    kedua = [tanpa_waktu(d) for d in sorted(stat.dokumen, key=lambda d: d["tanggal"])]
    assert pertama == kedua and len(stat.dokumen) == 2  # tidak ada dokumen ganda


def test_agregasi_mengikuti_event_baru_tanpa_menghitung_dobel():
    events = WadahPalsu(contoh_event_hari_ini())
    stat = WadahPalsu()
    jalankan(events, stat)
    events.create_item(ev(HARI_INI, 99, tingkat="bahaya", label="penipuan", domain="a.xyz"))
    jalankan(events, stat, SEKARANG + timedelta(minutes=10))
    d = statistik_per_tanggal(stat)[HARI_INI]
    assert d["total"] == 7 and d["per_tingkat"]["bahaya"] == 3
    assert d["domain_teratas"][0] == ["a.xyz", 3]
    assert d["diperbarui"] == "2026-12-04T09:40:00Z"


def test_agregasi_melewati_tengah_malam_utc_menghitung_ulang_hari_kemarin():
    events = WadahPalsu(contoh_event_hari_ini())
    stat = WadahPalsu()
    jalankan(events, stat)
    sesudah = datetime(2026, 12, 5, 0, 0, 5, tzinfo=UTC)
    assert jalankan(events, stat, sesudah) == [HARI_INI, "2026-12-05"]
    per_tanggal = statistik_per_tanggal(stat)
    assert per_tanggal[HARI_INI]["total"] == 6 and per_tanggal["2026-12-05"]["total"] == 0


def test_kueri_agregasi_satu_partisi_dan_hanya_field_yang_perlu():
    events = WadahPalsu(contoh_event_hari_ini())
    jalankan(events, WadahPalsu())
    assert len(events.kueri) == 2
    for k in events.kueri:
        assert k["partition_key"] == k["parameter"]["@tanggal"]
        assert "c.id" not in k["query"] and "c.waktu" not in k["query"]


# ------------------------------------------------------------------ baca


def stat_doc(tanggal: str, total: int = 1) -> dict:
    return hitung_statistik([ev(tanggal, i) for i in range(total)], tanggal, SEKARANG)


def tanggal_mundur(n: int) -> str:
    return (SEKARANG.date() - timedelta(days=n)).isoformat()


def test_baca_mengembalikan_28_hari_terurut_tanpa_field_sistem():
    dokumen = [stat_doc(tanggal_mundur(n)) for n in (0, 5, 27, 12, 1)]
    hasil = baca_statistik(WadahPalsu(dokumen), lambda: SEKARANG)
    assert [d["tanggal"] for d in hasil] == sorted(tanggal_mundur(n) for n in (0, 1, 5, 12, 27))
    for d in hasil:
        assert not [k for k in d if k.startswith("_")], d
        assert d["id"] == d["tanggal"]
    json.dumps(hasil)  # bisa diserialisasi


def test_baca_batas_jendela_28_hari_tepat():
    dokumen = [stat_doc(tanggal_mundur(n)) for n in (0, 27, 28, 40)] + [stat_doc("2026-12-05")]
    hasil = baca_statistik(WadahPalsu(dokumen), lambda: SEKARANG)
    assert [d["tanggal"] for d in hasil] == [tanggal_mundur(27), tanggal_mundur(0)]
    assert logika.HARI_STATISTIK == 28


def test_baca_kosong_dan_kueri_lintas_partisi():
    wadah = WadahPalsu()
    assert baca_statistik(wadah, lambda: SEKARANG) == []
    assert wadah.kueri[0]["parameter"] == {
        "@dari": tanggal_mundur(27),
        "@sampai": HARI_INI,
    }


def test_baca_membuang_dokumen_bertanggal_aneh():
    rusak = {"id": "x", "tanggal": "bukan-tanggal", "total": 1}
    hasil = baca_statistik(WadahPalsu([stat_doc(HARI_INI), rusak]), lambda: SEKARANG)
    assert [d["tanggal"] for d in hasil] == [HARI_INI]


def test_dokumen_event_tidak_memuat_data_pribadi():
    """Pagar privasi: agregat hanya berisi angka dan nama domain."""
    d = hitung_statistik(contoh_event_hari_ini(), HARI_INI, SEKARANG)
    assert set(d) == {
        "id",
        "tanggal",
        "total",
        "per_tingkat",
        "per_label",
        "per_jenis",
        "jumlah_apk",
        "domain_teratas",
        "diperbarui",
    }
