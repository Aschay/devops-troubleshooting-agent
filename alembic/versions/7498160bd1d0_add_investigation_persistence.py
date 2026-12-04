
"""add investigation persistence

Revision ID: 7498160bd1d0
Revises: fe4abe3d6fd5
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "7498160bd1d0"
down_revision: Union[str, Sequence[str], None] = "fe4abe3d6fd5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "investigations",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("thread_id", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("report", sa.Text(), nullable=True),
        sa.Column("evidence", sa.JSON(), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        "ix_investigations_thread_id",
        "investigations",
        ["thread_id"],
        unique=True,
    )

    op.create_table(
        "investigation_incidents",
        sa.Column("investigation_id", sa.UUID(), nullable=False),
        sa.Column("incident_id", sa.UUID(), nullable=False),
        sa.ForeignKeyConstraint(
            ["incident_id"],
            ["incidents.id"],
        ),
        sa.ForeignKeyConstraint(
            ["investigation_id"],
            ["investigations.id"],
        ),
        sa.PrimaryKeyConstraint("investigation_id", "incident_id"),
    )


def downgrade() -> None:
    op.drop_table("investigation_incidents")

    op.drop_index(
        "ix_investigations_thread_id",
        table_name="investigations",
    )

    op.drop_table("investigations")
