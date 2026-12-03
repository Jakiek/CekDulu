"""Cookie sesi Admin, token CSRF, kunci, dan aturan akun: logika murni tanpa HTTP dan tanpa DB."""

from __future__ import annotations

import pytest

from app.services import admin as a

KUNCI = b"k" * 40
KUNCI_LAIN = b"x" * 40
HASH = "$argon2id$v=19$m=65536,t=3,p=4$contoh$contoh"
T0 = 1_800_000_000


def cookie(admin_id: int = 7, password_hash: str = HASH, waktu: int = T0, kunci: bytes = KUNCI):
    return a.buat_cookie_sesi(kunci, admin_id, password_hash, waktu)


# ------------------------------------------------------------------ cookie


def test_cookie_sah_terbaca_kembali():
    data = a.baca_cookie_sesi(KUNCI, cookie(), T0 + 10)
    assert data == a.DataSesi(7, T0, a.sidik_password(KUNCI, HASH))


def test_cookie_tidak_memuat_hash_password_atau_rahasia():
    c = cookie()
    assert HASH not in c and "argon2" not in c and KUNCI.decode() not in c
    assert len(a.sidik_password(KUNCI, HASH)) == a.PANJANG_SIDIK


def _ubah_bagian(c: str, indeks: int, nilai: str) -> str:
    bagian = c.split(".")
    bagian[indeks] = nilai
    return ".".join(bagian)


@pytest.mark.parametrize(
    "ubah",
    [
        lambda c: c[:-1] + ("A" if c[-1] != "A" else "B"),  # tanda tangan diubah satu karakter
        lambda c: _ubah_bagian(c, 1, "8"),  # admin_id diganti, tanda tangan lama
        lambda c: _ubah_bagian(c, 2, str(T0 + 5000)),  # waktu terbit diperpanjang
        lambda c: _ubah_bagian(c, 3, "0" * a.PANJANG_SIDIK),  # sidik password diganti
        lambda c: _ubah_bagian(c, 0, "v2"),  # versi lain
        lambda c: c + ".x",  # bagian berlebih
        lambda c: c.rsplit(".", 1)[0],  # tanpa tanda tangan
        lambda c: "",
        lambda c: "v1....",
        lambda c: "sampah",
        lambda c: c.replace("v1", "v1١", 1),  # angka Unicode
        lambda c: c.upper(),
        lambda c: "é" * 80,  # bukan ASCII
    ],
)
def test_cookie_dipalsukan_ditolak(ubah):
    assert a.baca_cookie_sesi(KUNCI, ubah(cookie()), T0 + 1) is None


def test_cookie_none_dan_kunci_lain_ditolak():
    assert a.baca_cookie_sesi(KUNCI, None, T0) is None
    assert a.baca_cookie_sesi(KUNCI_LAIN, cookie(), T0) is None


def test_cookie_admin_id_dipalsukan_dengan_tanda_tangan_hasil_salin_ditolak():
    # Penyerang punya cookie sahnya sendiri (id 7) dan mencoba menempelkan id 1.
    c = cookie(admin_id=7)
    palsu = c.replace(".7.", ".1.", 1)
    assert a.baca_cookie_sesi(KUNCI, palsu, T0) is None


def test_cookie_kedaluwarsa_tepat_di_8_jam():
    c = cookie()
    assert a.MASA_SESI_DETIK == 8 * 3600
    assert a.baca_cookie_sesi(KUNCI, c, T0 + a.MASA_SESI_DETIK - 1) is not None
    assert a.baca_cookie_sesi(KUNCI, c, T0 + a.MASA_SESI_DETIK) is None
    assert a.baca_cookie_sesi(KUNCI, c, T0 + 10 * a.MASA_SESI_DETIK) is None


def test_cookie_dari_masa_depan_hanya_lolos_dalam_toleransi():
    c = cookie(waktu=T0 + 30)
    assert a.baca_cookie_sesi(KUNCI, c, T0) is not None  # selisih jam antar-VM kecil
    jauh = cookie(waktu=T0 + a.TOLERANSI_JAM_DETIK + 1)
    assert a.baca_cookie_sesi(KUNCI, jauh, T0) is None


def test_waktu_bawaan_memakai_sekarang_yang_bisa_diganti(monkeypatch):
    c = cookie()
    monkeypatch.setattr(a, "sekarang", lambda: T0 + 1)
    assert a.baca_cookie_sesi(KUNCI, c) is not None
    monkeypatch.setattr(a, "sekarang", lambda: T0 + a.MASA_SESI_DETIK + 1)
    assert a.baca_cookie_sesi(KUNCI, c) is None


def test_sidik_berubah_jika_password_hash_berubah():
    assert a.sidik_password(KUNCI, HASH) != a.sidik_password(KUNCI, HASH + "x")
    assert a.sidik_password(KUNCI, HASH) != a.sidik_password(KUNCI_LAIN, HASH)


# ------------------------------------------------------------------ CSRF


def test_token_csrf_terikat_ke_sesi_dan_kunci():
    c1, c2 = cookie(waktu=T0), cookie(waktu=T0 + 1)
    t1 = a.token_csrf_sesi(KUNCI, c1)
    assert t1 == a.token_csrf_sesi(KUNCI, c1)
    assert t1 != a.token_csrf_sesi(KUNCI, c2)
    assert t1 != a.token_csrf_sesi(KUNCI_LAIN, c1)
    assert len(t1) == 43


def test_token_csrf_tidak_bisa_dipakai_lintas_tujuan():
    nonce = a.buat_nonce()
    assert a.token_csrf_pra(KUNCI, nonce) != a.token_csrf_sesi(KUNCI, nonce)
    # Tanda tangan sesi dan token CSRF memakai subkunci berbeda.
    c = cookie()
    assert c.rsplit(".", 1)[1] != a.token_csrf_sesi(KUNCI, c.rsplit(".", 1)[0])


def test_nonce_acak_dan_berbentuk_wajar():
    n = {a.buat_nonce() for _ in range(50)}
    assert len(n) == 50
    assert all(a.nonce_wajar(x) for x in n)
    assert not a.nonce_wajar(None) and not a.nonce_wajar("pendek") and not a.nonce_wajar("!" * 22)


def test_sama_aman_untuk_non_ascii_dan_beda_panjang():
    assert a.sama("abc", "abc")
    assert not a.sama("abc", "abd") and not a.sama("abc", "abcd")
    assert not a.sama("é", "e")  # tidak melempar TypeError


# ------------------------------------------------------------------ kunci


def test_kunci_dari_env(monkeypatch):
    monkeypatch.delenv(a.NAMA_ENV_KUNCI, raising=False)
    assert a.kunci_dari_env() is None
    monkeypatch.setenv(a.NAMA_ENV_KUNCI, "")
    assert a.kunci_dari_env() is None
    monkeypatch.setenv(a.NAMA_ENV_KUNCI, "a" * 31)
    assert a.kunci_dari_env() is None
    monkeypatch.setenv(a.NAMA_ENV_KUNCI, "a" * 32)
    assert a.kunci_dari_env() == b"a" * 32
    monkeypatch.setenv(a.NAMA_ENV_KUNCI, "é" * 16)  # 16 karakter = 32 byte UTF-8
    assert a.kunci_dari_env() is not None


# ------------------------------------------------------------------ hash dan aturan akun


def test_hash_adalah_argon2id_dengan_garam_acak():
    h1, h2 = a.HASHER.hash("password-uji-123"), a.HASHER.hash("password-uji-123")
    assert h1.startswith("$argon2id$") and h1 != h2
    assert "password-uji-123" not in h1
    assert a.HASHER.verify(h1, "password-uji-123")
    assert not a.HASHER.check_needs_rehash(h1)


def test_username_dinormalisasi_dan_dibatasi():
    assert a.normalisasi_username("  Budi.Santoso ") == "budi.santoso"
    kelvin = "\u212aevin"  # "Kevin" dengan Kelvin sign; lower() menjadikannya "kevin" ASCII
    assert kelvin.lower() == "kevin"
    buruk_semua = ["", "ab", "a" * 33, "bu di", "bu\ndi", "BUDI;DROP", "büdi", ".budi", "-budi"]
    for buruk in [*buruk_semua, kelvin]:
        assert a.normalisasi_username(buruk) is None, buruk


def test_syarat_password():
    assert a.periksa_syarat("Budi", "x" * a.PASSWORD_MIN) == "budi"
    with pytest.raises(a.DataAdminTidakValid):
        a.periksa_syarat("budi", "x" * (a.PASSWORD_MIN - 1))
    with pytest.raises(a.DataAdminTidakValid):
        a.periksa_syarat("budi", "x" * (a.PASSWORD_MAKS + 1))
    with pytest.raises(a.DataAdminTidakValid):
        a.periksa_syarat("b d", "x" * 20)
    assert a.PASSWORD_MIN == 12
