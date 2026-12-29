"""Walk-forward-analyser (#72)

Revision: 0005
Föregående: 0004
Skapad: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: str | Sequence[str] | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Migreringar beror inte på modellerna, eftersom de kan ändras senare.
JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "walkforwards",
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
        sa.Column("train_months", sa.Integer(), nullable=False),
        sa.Column("test_months", sa.Integer(), nullable=False),
        sa.Column("anchored", sa.Boolean(), nullable=False),
        sa.Column("select_by", sa.String(32), nullable=False),
        sa.Column("windows", JSON, nullable=False),
        sa.Column("metrics", JSON, nullable=False),
        sa.Column("train_sharpe_mean", sa.Float(), nullable=True),
        sa.Column("efficiency", sa.Float(), nullable=True),
        sa.Column("distinct_params", sa.Integer(), nullable=False),
        sa.Column("seconds", sa.Float(), nullable=False),
        sa.Column("workers", sa.Integer(), nullable=False),
        sa.Column("git_commit", sa.String(64), nullable=True),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("engine_hash", sa.String(64), nullable=False),
        sa.Column("variants_tested_total", sa.Integer(), nullable=False),
        sa.Column("warnings", JSON, nullable=False),
        sa.Column("results_sha256", sa.String(64), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_walkforwards"),
    )
    op.create_index("ix_walkforwards_created_at", "walkforwards", ["created_at"])
    op.create_index("ix_walkforwards_strategy", "walkforwards", ["strategy"])


def downgrade() -> None:
    op.drop_index("ix_walkforwards_strategy", table_name="walkforwards")
    op.drop_index("ix_walkforwards_created_at", table_name="walkforwards")
    op.drop_table("walkforwards")
