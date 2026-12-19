
"""add fingerprints to investigations

Revision ID: 1866546c330a
Revises: a6c41d8e92b7
Create Date: 2026-12-19 12:47:14.533649

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "1866546c330a"
down_revision: Union[str, Sequence[str], None] = "a6c41d8e92b7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "investigations",
        sa.Column(
            "fingerprints",
            sa.JSON(),
            nullable=True,
            server_default=sa.text("'[]'::json"),
        ),
    )

    # Backfill fingerprints using the incident associations currently available.
    op.execute(
        sa.text(
            """
            UPDATE investigations AS i
            SET fingerprints = COALESCE(
                (
                    SELECT json_agg(DISTINCT a.fingerprint)
                    FROM investigation_incidents AS ii
                    JOIN incident_alerts AS a
                        ON a.incident_id = ii.incident_id
                    WHERE ii.investigation_id = i.id
                ),
                '[]'::json
            )
            """
        )
    )

    op.alter_column(
        "investigations",
        "fingerprints",
        existing_type=sa.JSON(),
        nullable=False,
    )


def downgrade() -> None:
    op.drop_column("investigations", "fingerprints")
