import hashlib
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from alembic import command
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.models import (
    Admin,
    HasilBersama,
    HasilQr,
    HasilUrl,
    Laporan,
    Pemeriksaan,
    VersiModel,
)

TABEL = {
    "admin",
    "pemeriksaan",
    "hasil_url",
    "hasil_qr",
    "hasil_bersama",
    "laporan",
    "data_latih_tambahan",
    "versi_model",
    "artikel_edukasi",
}


def _hash(s: str = "x") -> str:
    return hashlib.sha256(s.encode()).hexdigest()


def _pemeriksaan(**kw) -> Pemeriksaan:
    kw.setdefault("jenis", "pesan")
    return Pemeriksaan(**kw)


def test_semua_tabel_ada(engine):
    assert TABEL <= set(inspect(engine).get_table_names())


def test_migrasi_bisa_dibalik(engine, konfig_alembic):
    command.downgrade(konfig_alembic, "base")
    assert not (TABEL & set(inspect(engine).get_table_names()))
    command.upgrade(konfig_alembic, "head")
    assert TABEL <= set(inspect(engine).get_table_names())


def test_model_sama_dengan_migrasi(konfig_alembic):
    command.check(konfig_alembic)


def test_laporan_tanpa_persetujuan_ditolak(sesi):
    sesi.add(Laporan(teks_tersamarkan="t", label_usulan="penipuan", persetujuan=False))
    with pytest.raises(IntegrityError):
        sesi.flush()


def test_laporan_dengan_persetujuan_dan_default_status(sesi):
    lap = Laporan(teks_tersamarkan="t", label_usulan="penipuan", persetujuan=True)
    sesi.add(lap)
    sesi.flush()
    sesi.refresh(lap)
    assert lap.status == "menunggu"


def test_laporan_status_di_luar_daftar(sesi):
    sesi.add(Laporan(teks_tersamarkan="t", label_usulan="promo", persetujuan=True, status="lain"))
    with pytest.raises(IntegrityError):
        sesi.flush()


def test_hanya_satu_versi_model_aktif(sesi):
    urutan = iter(range(100))

    def v(aktif):
        return VersiModel(nama=f"m{next(urutan)}", algoritma="lr", aktif=aktif)

    sesi.add_all([v(False), v(False)])
    sesi.flush()
    sesi.add_all([v(True)])
    sesi.flush()
    sesi.add(v(True))
    with pytest.raises(IntegrityError):
        sesi.flush()


def test_nama_versi_model_unik(sesi):
    sesi.add(VersiModel(nama="sama", algoritma="lr"))
    sesi.flush()
    sesi.add(VersiModel(nama="sama", algoritma="svm"))
    with pytest.raises(IntegrityError):
        sesi.flush()


@pytest.mark.parametrize(("kolom", "nilai"), [("jenis", "video"), ("label", "spam")])
def test_pemeriksaan_nilai_di_luar_daftar(sesi, kolom, nilai):
    sesi.add(_pemeriksaan(**{kolom: nilai}))
    with pytest.raises(IntegrityError):
        sesi.flush()


def test_hasil_qr_jenis_isi_di_luar_daftar(sesi):
    p = _pemeriksaan(jenis="gambar_qr")
    p.hasil_qr.append(HasilQr(jenis_isi="aneh"))
    sesi.add(p)
    with pytest.raises(IntegrityError):
        sesi.flush()


def _bersama(pemeriksaan_id, token_hash) -> HasilBersama:
    return HasilBersama(
        token_hash=token_hash,
        pemeriksaan_id=pemeriksaan_id,
        ringkasan={},
        kedaluwarsa_pada=datetime.now(UTC) + timedelta(days=1),
    )


def test_token_hash_duplikat_ditolak(sesi):
    p = _pemeriksaan()
    sesi.add(p)
    sesi.flush()
    sesi.add(_bersama(p.id, _hash()))
    sesi.flush()
    sesi.add(_bersama(p.id, _hash()))
    with pytest.raises(IntegrityError):
        sesi.flush()


def test_token_hash_panjang_selain_64_ditolak(sesi):
    p = _pemeriksaan()
    sesi.add(p)
    sesi.flush()
    sesi.add(_bersama(p.id, "a" * 63))
    with pytest.raises(IntegrityError):
        sesi.flush()


def test_hapus_pemeriksaan_menghapus_anak_di_db(sesi):
    p = _pemeriksaan(jenis="gambar_qr")
    sesi.add(p)
    sesi.flush()
    sesi.add_all(
        [
            HasilUrl(
                pemeriksaan_id=p.id,
                domain="contoh.id",
                url_akhir="https://contoh.id",
                jumlah_redirect=0,
                dns_ok=True,
                skor_url=0.1,
            ),
            HasilQr(pemeriksaan_id=p.id, jenis_isi="url"),
            HasilBersama(
                token_hash=_hash("y"),
                pemeriksaan_id=p.id,
                ringkasan={"label": "normal"},
                kedaluwarsa_pada=datetime.now(UTC) + timedelta(days=1),
            ),
        ]
    )
    sesi.flush()
    sesi.expunge_all()
    # DELETE langsung agar yang bekerja adalah CASCADE di database, bukan ORM.
    sesi.execute(text("DELETE FROM pemeriksaan WHERE id = :i"), {"i": p.id})
    for model in (HasilUrl, HasilQr, HasilBersama):
        assert sesi.scalars(select(model).where(model.pemeriksaan_id == p.id)).all() == []


def test_default_uuid_dan_alasan_kosong(sesi):
    p = _pemeriksaan()
    sesi.add(p)
    sesi.flush()
    assert isinstance(p.id, uuid.UUID)
    sesi.add(
        HasilUrl(
            pemeriksaan_id=p.id,
            domain="d",
            url_akhir="u",
            jumlah_redirect=0,
            dns_ok=False,
            skor_url=0.0,
        )
    )
    sesi.flush()
    sesi.expire_all()
    assert sesi.scalars(select(HasilUrl.alasan)).one() == []


def test_username_admin_unik(sesi):
    sesi.add_all(
        [
            Admin(username="a", password_hash="hash-uji"),  # noqa: S106
            Admin(username="a", password_hash="hash-uji"),  # noqa: S106
        ]
    )
    with pytest.raises(IntegrityError):
        sesi.flush()
