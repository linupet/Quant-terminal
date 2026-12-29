"""Motor per körning: den vektoriserade eller NautilusTrader (#73)

Befintliga körningar gjordes med den vektoriserade motorn.

Revision: 0006
Föregående: 0005
Skapad: 2026-12-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | Sequence[str] | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        batch.add_column(
            sa.Column("engine", sa.String(16), nullable=False, server_default="vectorized")
        )
        batch.add_column(sa.Column("capital", sa.Float(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("runs") as batch:
        batch.drop_column("capital")
        batch.drop_column("engine")
