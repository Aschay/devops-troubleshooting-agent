"""add starts_at to incident alerts

Revision ID: b61f52d7011f
Revises: 8c91f4a2d730
Create Date: 2026-12-07 18:54:19.538800

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b61f52d7011f'
down_revision: Union[str, Sequence[str], None] = '8c91f4a2d730'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Add the column as nullable so existing rows can be backfilled.
    op.add_column(
        "incident_alerts",
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=True),
    )

    # Original Alertmanager startsAt values were not persisted.
    # Use the associated incident creation time as a legacy approximation.
    op.execute(
        """
        UPDATE incident_alerts
        SET starts_at = incidents.created_at
        FROM incidents
        WHERE incident_alerts.incident_id = incidents.id
        """
    )

    op.alter_column(
        "incident_alerts",
        "starts_at",
        existing_type=sa.DateTime(timezone=True),
        nullable=False,
    )

    op.drop_constraint(
        "incident_alerts_pkey",
        "incident_alerts",
        type_="primary",
    )

    op.create_primary_key(
        "incident_alerts_pkey",
        "incident_alerts",
        ["fingerprint", "starts_at"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "incident_alerts_pkey",
        "incident_alerts",
        type_="primary",
    )

    op.create_primary_key(
        "incident_alerts_pkey",
        "incident_alerts",
        ["fingerprint"],
    )

    op.drop_column("incident_alerts", "starts_at")