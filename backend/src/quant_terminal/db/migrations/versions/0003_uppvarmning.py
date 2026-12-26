"""Uppvärmning: markerar körningar och svep där signalerna fick data före start (#51)

Befintliga rader får false, eftersom de gjordes med data klippt vid start och ska
återskapas så.

Revision: 0003
Föregående: 0002
Skapad: 2026-12-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    for table in ("runs", "sweeps"):
        with op.batch_alter_table(table) as batch:
            batch.add_column(
                sa.Column("warmup", sa.Boolean(), nullable=False, server_default=sa.false())
            )


def downgrade() -> None:
    for table in ("runs", "sweeps"):
        with op.batch_alter_table(table) as batch:
            batch.drop_column("warmup")
