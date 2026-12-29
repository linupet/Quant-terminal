"""Avskild testperiod: markerar körningar som använde den och registrerar tittar (#71)

Befintliga körningar får holdout = false. De gjordes utan någon testperiod och körs
om med sitt eget slutdatum.

Revision: 0004
Föregående: 0003
Skapad: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# Migreringar beror inte på modellerna, eftersom de kan ändras senare.
JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
TS = sa.DateTime(timezone=True)

revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        batch.add_column(
            sa.Column("holdout", sa.Boolean(), nullable=False, server_default=sa.false())
        )
    op.create_table(
        "holdout_looks",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("strategy", sa.String(64), nullable=False),
        sa.Column("params", JSON, nullable=False),
        sa.Column("params_hash", sa.String(64), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("holdout_start", sa.Date(), nullable=True),
        sa.Column("run_id", sa.String(64), nullable=False),
        sa.Column("snapshot", sa.String(64), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_holdout_looks"),
    )
    op.create_index("ix_holdout_looks_created_at", "holdout_looks", ["created_at"])
    op.create_index("ix_holdout_looks_strategy", "holdout_looks", ["strategy"])


def downgrade() -> None:
    op.drop_index("ix_holdout_looks_strategy", table_name="holdout_looks")
    op.drop_index("ix_holdout_looks_created_at", table_name="holdout_looks")
    op.drop_table("holdout_looks")
    with op.batch_alter_table("runs") as batch:
        batch.drop_column("holdout")
