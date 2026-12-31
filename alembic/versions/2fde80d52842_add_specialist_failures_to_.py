"""add specialist failures to investigations"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "2fde80d52842"
down_revision: str | None = "7498160bd1d0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "investigations",
        sa.Column(
            "specialist_failures",
            sa.JSON(),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("investigations", "specialist_failures")