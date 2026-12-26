"""Körregister: körningar och testade varianter

Revision: 0001
Föregående:
Skapad: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "runs",
        sa.Column("id", sa.String(64), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("finished_at", TS, nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("strategy", sa.String(64), nullable=False),
        sa.Column("params", JSON, nullable=False),
        sa.Column("params_hash", sa.String(64), nullable=False),
        sa.Column("universe", sa.String(64), nullable=False),
        sa.Column("snapshot", sa.String(64), nullable=False),
        sa.Column("start", sa.Date(), nullable=True),
        sa.Column("end", sa.Date(), nullable=True),
        sa.Column("engine_config", JSON, nullable=False),
        sa.Column("benchmark", sa.String(16), nullable=True),
        sa.Column("git_commit", sa.String(64), nullable=True),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("engine_hash", sa.String(64), nullable=False),
        sa.Column("metrics", JSON, nullable=True),
        sa.Column("warnings", JSON, nullable=False),
        sa.Column("artifacts_sha256", sa.String(64), nullable=True),
        sa.Column("sweep_id", sa.String(64), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_runs"),
    )
    op.create_index("ix_runs_created_at", "runs", ["created_at"])
    op.create_index("ix_runs_status", "runs", ["status"])
    op.create_index("ix_runs_strategy", "runs", ["strategy"])
    op.create_index("ix_runs_sweep_id", "runs", ["sweep_id"])

    op.create_table(
        "strategy_trials",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("strategy", sa.String(64), nullable=False),
        sa.Column("params_hash", sa.String(64), nullable=False),
        sa.Column("params", JSON, nullable=False),
        sa.Column("first_seen", TS, nullable=False),
        sa.Column("source", sa.String(64), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_strategy_trials"),
        sa.UniqueConstraint("strategy", "params_hash", name="uq_strategy_trials_variant"),
    )
    op.create_index("ix_strategy_trials_strategy", "strategy_trials", ["strategy"])


def downgrade() -> None:
    op.drop_index("ix_strategy_trials_strategy", table_name="strategy_trials")
    op.drop_table("strategy_trials")
    for name in ("sweep_id", "strategy", "status", "created_at"):
        op.drop_index(f"ix_runs_{name}", table_name="runs")
    op.drop_table("runs")
