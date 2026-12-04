"""add specialist failures to investigations"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "REPLACE_WITH_GENERATED_REVISION"
down_revision: Union[str, None] = "7498160bd1d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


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