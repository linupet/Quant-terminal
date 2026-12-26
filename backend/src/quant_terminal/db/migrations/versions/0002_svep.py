"""Parametersvep

Revision: 0002
Föregående: 0001
Skapad: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "sweeps",
        sa.Column("id", sa.String(64), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("strategy", sa.String(64), nullable=False),
        sa.Column("grid", JSON, nullable=False),
        sa.Column("universe", sa.String(64), nullable=False),
        sa.Column("snapshot", sa.String(64), nullable=False),
        sa.Column("start", sa.Date(), nullable=True),
        sa.Column("end", sa.Date(), nullable=True),
        sa.Column("engine_config", JSON, nullable=False),
        sa.Column("benchmark", sa.String(16), nullable=True),
        sa.Column("variants", sa.Integer(), nullable=False),
        sa.Column("failed", sa.Integer(), nullable=False),
        sa.Column("seconds", sa.Float(), nullable=False),
        sa.Column("workers", sa.Integer(), nullable=False),
        sa.Column("git_commit", sa.String(64), nullable=True),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("engine_hash", sa.String(64), nullable=False),
        sa.Column("variants_tested_total", sa.Integer(), nullable=False),
        sa.Column("best", JSON, nullable=True),
        sa.Column("warnings", JSON, nullable=False),
        sa.Column("results_sha256", sa.String(64), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_sweeps"),
    )
    op.create_index("ix_sweeps_created_at", "sweeps", ["created_at"])
    op.create_index("ix_sweeps_strategy", "sweeps", ["strategy"])


def downgrade() -> None:
    op.drop_index("ix_sweeps_strategy", table_name="sweeps")
    op.drop_index("ix_sweeps_created_at", table_name="sweeps")
    op.drop_table("sweeps")
