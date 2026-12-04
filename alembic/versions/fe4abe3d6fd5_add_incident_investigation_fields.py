"""add incident investigation fields

Revision ID: fe4abe3d6fd5
Revises: 12bb27c0f5a2
Create Date: 2026-12-04 12:34:06.065346

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'fe4abe3d6fd5'
down_revision: Union[str, Sequence[str], None] = '12bb27c0f5a2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "incidents",
        sa.Column(
            "investigation_status",
            sa.String(length=20),
            server_default="pending",
            nullable=False,
        ),
    )
    op.add_column(
        "incidents",
        sa.Column(
            "last_investigated_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )
    op.add_column(
        "incidents",
        sa.Column(
            "investigation_thread_id",
            sa.String(length=255),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("incidents", "investigation_thread_id")
    op.drop_column("incidents", "last_investigated_at")
    op.drop_column("incidents", "investigation_status")