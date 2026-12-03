"""Test parser QRIS. Semua payload dummy: merchant, kota, NMID/MPAN fiktif."""

import random
import time

import pytest

from app.services.qris import (
    HasilQris,
    QrisTidakValid,
    adalah_qris,
    crc16_ccitt_false,
    urai_qris,
    urai_tlv,
)


def tlv(id_: str, nilai: str) -> str:
    assert len(nilai) <= 99
    return f"{id_}{len(nilai):02d}{nilai}"


def bangun_qris(objek: list[tuple[str, str]], crc: str | None = None) -> str:
    badan = "".join(tlv(i, v) for i, v in objek) + "6304"
    hitung = f"{crc16_ccitt_false(badan.encode('utf-8')):04X}"
    return badan + (crc if crc is not None else hitung)


def template_nasional() -> str:
    return (
        tlv("00", "ID.CO.QRIS.WWW")
        + tlv("01", "936000990000000001")
        + tlv("02", "ID1000000000001")
        + tlv("03", "UMI")
    )


def dasar(merchant="Warung Fiktif Sejahtera", kota="Kota Fiktif", inisiasi="11", extra=()):
    return [
        ("00", "01"),
        ("01", inisiasi),
        ("51", template_nasional()),
        ("52", "5411"),
        ("53", "360"),
        *extra,
        ("58", "ID"),
        ("59", merchant),
        ("60", kota),
        ("61", "55281"),
    ]


def test_vektor_crc_standar():
    assert crc16_ccitt_false(b"123456789") == 0x29B1


def test_adalah_qris():
    assert adalah_qris("000201010211")
    assert not adalah_qris("https://contoh.id")
    assert not adalah_qris("")


def test_qris_statis_valid():
    h = urai_qris(bangun_qris(dasar()))
    assert isinstance(h, HasilQris)
    assert h.merchant == "Warung Fiktif Sejahtera"
    assert h.kota == "Kota Fiktif"
    assert h.crc_valid is True
    assert h.alasan_crc is None
    assert h.dinamis is False
    assert h.nominal is None
    assert h.mata_uang == "360"
    assert h.negara == "ID"
    assert h.qris_nasional is True
    assert h.nama_dibersihkan is False


def test_qris_dinamis_dengan_nominal():
    h = urai_qris(bangun_qris(dasar(inisiasi="12", extra=[("54", "25000")])))
    assert h.dinamis is True
    assert h.nominal == "25000"


def test_inisiasi_tidak_dikenal():
    h = urai_qris(bangun_qris(dasar(inisiasi="99")))
    assert h.dinamis is None


def test_crc_diubah_satu_karakter():
    benar = bangun_qris(dasar())
    salah = benar[:-1] + ("0" if benar[-1] != "0" else "1")
    h = urai_qris(salah)
    assert h.crc_valid is False
    assert h.alasan_crc == "CRC tidak cocok"
    assert h.merchant == "Warung Fiktif Sejahtera"


def test_isi_diubah_crc_tidak_cocok():
    benar = bangun_qris(dasar())
    diubah = benar.replace("Warung", "Warong")
    h = urai_qris(diubah)
    assert h.crc_valid is False
    assert h.merchant == "Warong Fiktif Sejahtera"


def test_crc_huruf_kecil():
    teks = bangun_qris(dasar())
    h = urai_qris(teks[:-4] + teks[-4:].lower())
    assert h.crc_valid is True


def test_crc_bukan_heksadesimal():
    h = urai_qris(bangun_qris(dasar(), crc="ZZZZ"))
    assert h.crc_valid is False
    assert h.alasan_crc == "CRC tidak cocok"


def test_tag_63_hilang():
    teks = "".join(tlv(i, v) for i, v in dasar())
    h = urai_qris(teks)
    assert h.crc_valid is False
    assert h.alasan_crc == "tag 63 tidak ada"
    assert h.merchant == "Warung Fiktif Sejahtera"


def test_tag_63_bukan_terakhir():
    teks = bangun_qris(dasar()) + tlv("64", "00")
    h = urai_qris(teks)
    assert h.crc_valid is False
    assert h.alasan_crc == "tag 63 bukan objek terakhir"


def test_tag_63_dua_kali():
    teks = bangun_qris(dasar() + [("63", "ABCD")])
    h = urai_qris(teks)
    assert h.crc_valid is False
    assert h.alasan_crc == "tag 63 bukan objek terakhir"


def test_tag_63_panjang_bukan_04():
    teks = "".join(tlv(i, v) for i, v in dasar()) + tlv("63", "ABCDEF")
    h = urai_qris(teks)
    assert h.crc_valid is False
    assert h.alasan_crc == "panjang tag 63 bukan 04"


def test_panjang_bukan_digit():
    with pytest.raises(QrisTidakValid):
        urai_tlv("00AB01")
    with pytest.raises(QrisTidakValid):
        urai_qris("000201" + "59XY" + "abc")


def test_id_bukan_digit():
    with pytest.raises(QrisTidakValid):
        urai_tlv("AB0201")


def test_digit_unicode_ditolak():
    with pytest.raises(QrisTidakValid):
        urai_tlv("00٢١ab")  # digit Arab-Indic


def test_nilai_terpotong():
    with pytest.raises(QrisTidakValid):
        urai_tlv("000501")
    with pytest.raises(QrisTidakValid):
        urai_qris("0002015910Warung")


def test_sisa_karakter():
    with pytest.raises(QrisTidakValid):
        urai_tlv("000201" + "5")
    with pytest.raises(QrisTidakValid):
        urai_tlv("000201" + "590")


def test_urai_tlv_kosong():
    assert urai_tlv("") == []


def test_urai_tlv_hasil():
    assert urai_tlv("0002015903ABC") == [("00", "01"), ("59", "ABC")]


def test_teks_kosong():
    with pytest.raises(QrisTidakValid):
        urai_qris("")


def test_teks_bukan_qris():
    with pytest.raises(QrisTidakValid):
        urai_qris("https://contoh.id/bayar")


def test_merchant_bidi_dan_lebar_nol():
    nama = "Toko‮ABC​ Fiktif﻿"
    h = urai_qris(bangun_qris(dasar(merchant=nama)))
    assert h.merchant == "TokoABC Fiktif"
    assert h.nama_dibersihkan is True
    assert h.crc_valid is True


def test_kota_juga_dibersihkan():
    h = urai_qris(bangun_qris(dasar(kota="Kota​Fiktif")))
    assert h.kota == "KotaFiktif"
    assert h.nama_dibersihkan is True


def test_nama_non_ascii():
    nama = "Café Fiktif สวัสดี 咖啡"
    h = urai_qris(bangun_qris(dasar(merchant=nama)))
    assert h.merchant == nama
    assert h.crc_valid is True  # CRC dihitung atas byte UTF-8
    assert h.nama_dibersihkan is False


def test_nfkc_dan_spasi_dirapikan():
    h = urai_qris(bangun_qris(dasar(merchant="  ＴＯＫＯ\t\n  Fiktif  ")))
    assert h.merchant == "TOKO Fiktif"
    assert h.nama_dibersihkan is False  # spasi/tab bukan karakter berbahaya


def test_nama_dipotong_99_karakter():
    h = urai_qris(bangun_qris(dasar(merchant="A" * 99)))
    assert h.merchant == "A" * 99


def test_nama_kosong_setelah_dibersihkan():
    h = urai_qris(bangun_qris(dasar(merchant="​‮")))
    assert h.merchant is None
    assert h.nama_dibersihkan is True


def test_tanpa_merchant():
    objek = [o for o in dasar() if o[0] not in ("59", "60")]
    h = urai_qris(bangun_qris(objek))
    assert h.merchant is None
    assert h.kota is None
    assert h.nama_dibersihkan is False


def test_template_tag_51_nasional():
    h = urai_qris(bangun_qris(dasar()))
    assert h.qris_nasional is True


def test_template_gui_bukan_nasional():
    objek = [("00", "01"), ("01", "11"), ("26", tlv("00", "COM.FIKTIF.WWW")), ("59", "X")]
    assert urai_qris(bangun_qris(objek)).qris_nasional is False


def test_template_rusak_tidak_menggagalkan():
    objek = [("00", "01"), ("01", "11"), ("26", "00XX"), ("51", "0014ID"), ("59", "Toko Fiktif")]
    h = urai_qris(bangun_qris(objek))
    assert h.qris_nasional is False
    assert h.merchant == "Toko Fiktif"
    assert h.crc_valid is True


def test_template_rusak_lalu_nasional_terdeteksi():
    objek = [("00", "01"), ("26", "zz"), ("51", template_nasional()), ("59", "T")]
    assert urai_qris(bangun_qris(objek)).qris_nasional is True


def test_tag_di_luar_rentang_template_diabaikan():
    objek = [("00", "01"), ("52", tlv("00", "ID.CO.QRIS.WWW")), ("59", "T")]
    assert urai_qris(bangun_qris(objek)).qris_nasional is False


def test_masukan_sangat_panjang_tidak_lambat():
    objek = [("00", "01")] + [("62", "x" * 99) for _ in range(100)] + [("59", "Toko")]
    teks = bangun_qris(objek)
    assert len(teks) > 9_900
    mulai = time.perf_counter()
    h = urai_qris(teks)
    assert h.crc_valid is True
    sampah = "000201" + "9" * 10_000
    with pytest.raises(QrisTidakValid):
        urai_qris(sampah)
    with pytest.raises(QrisTidakValid):
        urai_qris("000201" + "5999" + "a" * 10_000)
    assert time.perf_counter() - mulai < 2


def test_hasil_beku():
    h = urai_qris(bangun_qris(dasar()))
    with pytest.raises(AttributeError):
        h.merchant = "lain"  # type: ignore[misc]


def test_properti_crc_hasil_bangun_selalu_valid():
    rng = random.Random(12345)  # noqa: S311 - bukan untuk kriptografi
    alfabet = "abcXYZ 0189-.é咖​‮"
    for _ in range(200):
        objek = [("00", "01")]
        for _ in range(rng.randint(0, 12)):
            id_ = f"{rng.choice([i for i in range(1, 100) if i != 63]):02d}"
            nilai = "".join(rng.choice(alfabet) for _ in range(rng.randint(0, 40)))
            objek.append((id_, nilai))
        teks = bangun_qris(objek)
        h = urai_qris(teks)
        assert h.crc_valid is True, teks
        # CRC di teks sama dengan hitungan modul atas awalan sampai 6304
        assert f"{crc16_ccitt_false(teks[:-4].encode()):04X}" == teks[-4:]
