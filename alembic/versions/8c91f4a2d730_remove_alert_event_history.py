
"""remove alert event history and obsolete association columns"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "8c91f4a2d730"
down_revision: Union[str, None] = "2fde80d52842"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Remove the event history table.
    op.drop_index(
        op.f("ix_alert_events_fingerprint"),
        table_name="alert_events",
    )
    op.drop_table("alert_events")

    # Remove fields no longer used by IncidentAlert.
    op.drop_column("incident_alerts", "status")
    op.drop_column("incident_alerts", "last_event_hash")


def downgrade() -> None:
    # Restore the old association columns.
    op.add_column(
        "incident_alerts",
        sa.Column("status", sa.String(length=20), nullable=True),
    )
    op.add_column(
        "incident_alerts",
        sa.Column("last_event_hash", sa.String(length=64), nullable=True),
    )

    # Restore an empty alert event history table.
    op.create_table(
        "alert_events",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("fingerprint", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("event_hash", sa.String(length=64), nullable=False),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )

    op.create_index(
        op.f("ix_alert_events_fingerprint"),
        "alert_events",
        ["fingerprint"],
        unique=False,
    )
