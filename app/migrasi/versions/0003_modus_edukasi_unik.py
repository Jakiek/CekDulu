"""Satu artikel edukasi per modus (kunci upsert pengisi artikel)

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-03
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_unique_constraint(op.f("uq_artikel_edukasi_modus"), "artikel_edukasi", ["modus"])


def downgrade() -> None:
    op.drop_constraint(op.f("uq_artikel_edukasi_modus"), "artikel_edukasi", type_="unique")
