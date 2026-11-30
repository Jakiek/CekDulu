"""Skema awal PostgreSQL (rancangan §8)

Revision ID: 0001
Revises:
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TIGA_KELAS = "('normal','penipuan','promo')"


def _waktu(nama: str, **kw) -> sa.Column:
    return sa.Column(nama, sa.DateTime(timezone=True), **kw)


def upgrade() -> None:
    op.create_table(
        "admin",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("username", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        _waktu("dibuat_pada", server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_admin")),
        sa.UniqueConstraint("username", name=op.f("uq_admin_username")),
    )
    op.create_table(
        "versi_model",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("nama", sa.Text(), nullable=False),
        sa.Column("algoritma", sa.Text(), nullable=False),
        sa.Column("f1_macro", sa.Float(), nullable=True),
        sa.Column("recall_penipuan", sa.Float(), nullable=True),
        sa.Column("jumlah_data", sa.Integer(), nullable=True),
        _waktu("dilatih_pada", nullable=True),
        sa.Column("aktif", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_versi_model")),
    )
    op.create_index(
        "uq_versi_model_aktif",
        "versi_model",
        ["aktif"],
        unique=True,
        postgresql_where=sa.text("aktif"),
    )
    op.create_table(
        "pemeriksaan",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        _waktu("waktu", server_default=sa.text("now()"), nullable=False),
        sa.Column("jenis", sa.Text(), nullable=False),
        sa.Column("label", sa.Text(), nullable=True),
        sa.Column("skor", sa.Float(), nullable=True),
        sa.Column("versi_model_id", sa.Integer(), nullable=True),
        sa.Column("jumlah_url", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("ada_apk", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("sesi_hash", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "jenis IN ('pesan','tautan','gambar_qr')", name=op.f("ck_pemeriksaan_jenis")
        ),
        sa.CheckConstraint(f"label IN {TIGA_KELAS}", name=op.f("ck_pemeriksaan_label")),
        sa.ForeignKeyConstraint(
            ["versi_model_id"],
            ["versi_model.id"],
            name=op.f("fk_pemeriksaan_versi_model_id_versi_model"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_pemeriksaan")),
    )
    op.create_index(op.f("ix_pemeriksaan_sesi_hash"), "pemeriksaan", ["sesi_hash"])
    op.create_table(
        "hasil_url",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("pemeriksaan_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("domain", sa.Text(), nullable=False),
        sa.Column("url_akhir", sa.Text(), nullable=False),
        sa.Column("jumlah_redirect", sa.Integer(), nullable=False),
        sa.Column("dns_ok", sa.Boolean(), nullable=False),
        sa.Column("umur_domain_hari", sa.Integer(), nullable=True),
        sa.Column("tls_valid", sa.Boolean(), nullable=True),
        sa.Column("tls_issuer", sa.Text(), nullable=True),
        sa.Column("content_type_akhir", sa.Text(), nullable=True),
        sa.Column("unduhan_apk", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("skor_url", sa.Float(), nullable=False),
        sa.Column(
            "alasan",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["pemeriksaan_id"],
            ["pemeriksaan.id"],
            name=op.f("fk_hasil_url_pemeriksaan_id_pemeriksaan"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hasil_url")),
    )
    op.create_index(op.f("ix_hasil_url_pemeriksaan_id"), "hasil_url", ["pemeriksaan_id"])
    op.create_table(
        "hasil_qr",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("pemeriksaan_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("jenis_isi", sa.Text(), nullable=False),
        sa.Column("qris_merchant", sa.Text(), nullable=True),
        sa.Column("qris_kota", sa.Text(), nullable=True),
        sa.Column("qris_crc_valid", sa.Boolean(), nullable=True),
        sa.CheckConstraint(
            "jenis_isi IN ('url','qris','teks')", name=op.f("ck_hasil_qr_jenis_isi")
        ),
        sa.ForeignKeyConstraint(
            ["pemeriksaan_id"],
            ["pemeriksaan.id"],
            name=op.f("fk_hasil_qr_pemeriksaan_id_pemeriksaan"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hasil_qr")),
    )
    op.create_index(op.f("ix_hasil_qr_pemeriksaan_id"), "hasil_qr", ["pemeriksaan_id"])
    op.create_table(
        "hasil_bersama",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.Text(), nullable=False),
        sa.Column("pemeriksaan_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ringkasan", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        _waktu("dibuat_pada", server_default=sa.text("now()"), nullable=False),
        _waktu("kedaluwarsa_pada", nullable=False),
        sa.Column("jumlah_dibuka", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.CheckConstraint(
            "length(token_hash) = 64", name=op.f("ck_hasil_bersama_panjang_token_hash")
        ),
        sa.ForeignKeyConstraint(
            ["pemeriksaan_id"],
            ["pemeriksaan.id"],
            name=op.f("fk_hasil_bersama_pemeriksaan_id_pemeriksaan"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hasil_bersama")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_hasil_bersama_token_hash")),
    )
    op.create_index(op.f("ix_hasil_bersama_pemeriksaan_id"), "hasil_bersama", ["pemeriksaan_id"])
    op.create_index(
        op.f("ix_hasil_bersama_kedaluwarsa_pada"), "hasil_bersama", ["kedaluwarsa_pada"]
    )
    op.create_table(
        "laporan",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("teks_tersamarkan", sa.Text(), nullable=False),
        sa.Column("label_usulan", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), server_default="menunggu", nullable=False),
        sa.Column("persetujuan", sa.Boolean(), nullable=False),
        sa.Column("dimoderasi_oleh", sa.Integer(), nullable=True),
        _waktu("waktu", server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(f"label_usulan IN {TIGA_KELAS}", name=op.f("ck_laporan_label_usulan")),
        sa.CheckConstraint(
            "status IN ('menunggu','disetujui','ditolak')", name=op.f("ck_laporan_status")
        ),
        sa.CheckConstraint("persetujuan = true", name=op.f("ck_laporan_persetujuan")),
        sa.ForeignKeyConstraint(
            ["dimoderasi_oleh"],
            ["admin.id"],
            name=op.f("fk_laporan_dimoderasi_oleh_admin"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_laporan")),
    )
    op.create_table(
        "data_latih_tambahan",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("laporan_id", sa.Integer(), nullable=True),
        sa.Column("teks", sa.Text(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("dipakai_di_versi", sa.Integer(), nullable=True),
        sa.CheckConstraint(f"label IN {TIGA_KELAS}", name=op.f("ck_data_latih_tambahan_label")),
        sa.ForeignKeyConstraint(
            ["dipakai_di_versi"],
            ["versi_model.id"],
            name=op.f("fk_data_latih_tambahan_dipakai_di_versi_versi_model"),
        ),
        sa.ForeignKeyConstraint(
            ["laporan_id"],
            ["laporan.id"],
            name=op.f("fk_data_latih_tambahan_laporan_id_laporan"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_data_latih_tambahan")),
    )
    op.create_table(
        "artikel_edukasi",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("judul", sa.Text(), nullable=False),
        sa.Column("modus", sa.Text(), nullable=False),
        sa.Column("isi", sa.Text(), nullable=False),
        sa.Column("diterbitkan", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_artikel_edukasi")),
    )


def downgrade() -> None:
    op.drop_table("artikel_edukasi")
    op.drop_table("data_latih_tambahan")
    op.drop_table("laporan")
    op.drop_table("hasil_bersama")
    op.drop_table("hasil_qr")
    op.drop_table("hasil_url")
    op.drop_table("pemeriksaan")
    op.drop_table("versi_model")
    op.drop_table("admin")
