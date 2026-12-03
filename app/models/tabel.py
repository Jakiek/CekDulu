"""Model tabel PostgreSQL sesuai rancangan §8."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Text,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Basis

WAKTU = DateTime(timezone=True)


class Admin(Basis):
    __tablename__ = "admin"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(Text, unique=True)
    password_hash: Mapped[str] = mapped_column(Text)
    dibuat_pada: Mapped[datetime] = mapped_column(WAKTU, server_default=func.now())


class VersiModel(Basis):
    __tablename__ = "versi_model"
    __table_args__ = (
        Index(
            "uq_versi_model_aktif",
            "aktif",
            unique=True,
            postgresql_where=text("aktif"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # Satu baris per versi: kunci upsert untuk `app.tugas.daftarkan_model`.
    nama: Mapped[str] = mapped_column(Text, unique=True)
    algoritma: Mapped[str] = mapped_column(Text)
    f1_macro: Mapped[float | None] = mapped_column(Float)
    recall_penipuan: Mapped[float | None] = mapped_column(Float)
    jumlah_data: Mapped[int | None] = mapped_column(Integer)
    dilatih_pada: Mapped[datetime | None] = mapped_column(WAKTU)
    aktif: Mapped[bool] = mapped_column(Boolean, server_default=false())


class Pemeriksaan(Basis):
    __tablename__ = "pemeriksaan"
    __table_args__ = (
        CheckConstraint("jenis IN ('pesan','tautan','gambar_qr')", name="jenis"),
        CheckConstraint("label IN ('normal','penipuan','promo')", name="label"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    waktu: Mapped[datetime] = mapped_column(WAKTU, server_default=func.now())
    jenis: Mapped[str] = mapped_column(Text)
    label: Mapped[str | None] = mapped_column(Text)
    skor: Mapped[float | None] = mapped_column(Float)
    versi_model_id: Mapped[int | None] = mapped_column(
        ForeignKey("versi_model.id", ondelete="SET NULL")
    )
    jumlah_url: Mapped[int] = mapped_column(Integer, server_default=text("0"))
    ada_apk: Mapped[bool] = mapped_column(Boolean, server_default=false())
    sesi_hash: Mapped[str | None] = mapped_column(Text, index=True)
    # Ringkasan aman dari `susun_ringkasan` (tanpa teks pesan); dipakai Bagikan dan Riwayat.
    ringkasan: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    hasil_url: Mapped[list["HasilUrl"]] = relationship(
        back_populates="pemeriksaan", cascade="all, delete-orphan", passive_deletes=True
    )
    hasil_qr: Mapped[list["HasilQr"]] = relationship(
        back_populates="pemeriksaan", cascade="all, delete-orphan", passive_deletes=True
    )
    hasil_bersama: Mapped[list["HasilBersama"]] = relationship(
        back_populates="pemeriksaan", cascade="all, delete-orphan", passive_deletes=True
    )


class HasilUrl(Basis):
    __tablename__ = "hasil_url"

    id: Mapped[int] = mapped_column(primary_key=True)
    pemeriksaan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("pemeriksaan.id", ondelete="CASCADE"), index=True
    )
    domain: Mapped[str] = mapped_column(Text)
    url_akhir: Mapped[str] = mapped_column(Text)
    jumlah_redirect: Mapped[int] = mapped_column(Integer)
    dns_ok: Mapped[bool] = mapped_column(Boolean)
    umur_domain_hari: Mapped[int | None] = mapped_column(Integer)
    tls_valid: Mapped[bool | None] = mapped_column(Boolean)
    tls_issuer: Mapped[str | None] = mapped_column(Text)
    content_type_akhir: Mapped[str | None] = mapped_column(Text)
    unduhan_apk: Mapped[bool] = mapped_column(Boolean, server_default=false())
    skor_url: Mapped[float] = mapped_column(Float)
    alasan: Mapped[list[Any]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))

    pemeriksaan: Mapped[Pemeriksaan] = relationship(back_populates="hasil_url")


class HasilQr(Basis):
    __tablename__ = "hasil_qr"
    __table_args__ = (CheckConstraint("jenis_isi IN ('url','qris','teks')", name="jenis_isi"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    pemeriksaan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("pemeriksaan.id", ondelete="CASCADE"), index=True
    )
    jenis_isi: Mapped[str] = mapped_column(Text)
    qris_merchant: Mapped[str | None] = mapped_column(Text)
    qris_kota: Mapped[str | None] = mapped_column(Text)
    qris_crc_valid: Mapped[bool | None] = mapped_column(Boolean)

    pemeriksaan: Mapped[Pemeriksaan] = relationship(back_populates="hasil_qr")


class HasilBersama(Basis):
    __tablename__ = "hasil_bersama"
    __table_args__ = (CheckConstraint("length(token_hash) = 64", name="panjang_token_hash"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(Text, unique=True)
    pemeriksaan_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("pemeriksaan.id", ondelete="CASCADE"), index=True
    )
    ringkasan: Mapped[dict[str, Any]] = mapped_column(JSONB)
    dibuat_pada: Mapped[datetime] = mapped_column(WAKTU, server_default=func.now())
    kedaluwarsa_pada: Mapped[datetime] = mapped_column(WAKTU, index=True)
    jumlah_dibuka: Mapped[int] = mapped_column(Integer, server_default=text("0"))

    pemeriksaan: Mapped[Pemeriksaan] = relationship(back_populates="hasil_bersama")


class Laporan(Basis):
    __tablename__ = "laporan"
    __table_args__ = (
        CheckConstraint("label_usulan IN ('normal','penipuan','promo')", name="label_usulan"),
        CheckConstraint("status IN ('menunggu','disetujui','ditolak')", name="status"),
        CheckConstraint("persetujuan = true", name="persetujuan"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    teks_tersamarkan: Mapped[str] = mapped_column(Text)
    label_usulan: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, server_default="menunggu")
    persetujuan: Mapped[bool] = mapped_column(Boolean)
    dimoderasi_oleh: Mapped[int | None] = mapped_column(ForeignKey("admin.id", ondelete="SET NULL"))
    waktu: Mapped[datetime] = mapped_column(WAKTU, server_default=func.now())


class DataLatihTambahan(Basis):
    __tablename__ = "data_latih_tambahan"
    __table_args__ = (CheckConstraint("label IN ('normal','penipuan','promo')", name="label"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    laporan_id: Mapped[int | None] = mapped_column(ForeignKey("laporan.id", ondelete="SET NULL"))
    teks: Mapped[str] = mapped_column(Text)
    label: Mapped[str] = mapped_column(Text)
    dipakai_di_versi: Mapped[int | None] = mapped_column(ForeignKey("versi_model.id"))


class ArtikelEdukasi(Basis):
    __tablename__ = "artikel_edukasi"

    id: Mapped[int] = mapped_column(primary_key=True)
    judul: Mapped[str] = mapped_column(Text)
    # Satu artikel per modus: kunci upsert untuk `app.tugas.isi_edukasi`.
    modus: Mapped[str] = mapped_column(Text, unique=True)
    # JSON string berstruktur (ringkasan, ciri, yang_harus_dilakukan, sumber); bukan HTML.
    isi: Mapped[str] = mapped_column(Text)
    diterbitkan: Mapped[bool] = mapped_column(Boolean, server_default=false())
