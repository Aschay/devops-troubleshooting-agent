
"""restore fingerprint as the sole incident alert identity

Revision ID: c8d4a21f9b60
Revises: b61f52d7011f
"""

from typing import Sequence, Union

from alembic import op


revision: str = "c8d4a21f9b60"
down_revision: Union[str, Sequence[str], None] = "b61f52d7011f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Keep one association per fingerprint.
    # Resolved incidents take priority; otherwise keep the oldest incident.
    # Tie-breakers make the selection deterministic.
    op.execute(
        """
        WITH ranked_associations AS (
            SELECT
                ia.ctid AS association_ctid,
                ROW_NUMBER() OVER (
                    PARTITION BY ia.fingerprint
                    ORDER BY
                        CASE
                            WHEN i.status = 'resolved' THEN 0
                            ELSE 1
                        END,
                        i.created_at ASC,
                        ia.starts_at ASC,
                        ia.incident_id ASC
                ) AS row_number
            FROM incident_alerts AS ia
            JOIN incidents AS i
                ON i.id = ia.incident_id
        )
        DELETE FROM incident_alerts
        WHERE ctid IN (
            SELECT association_ctid
            FROM ranked_associations
            WHERE row_number > 1
        )
        """
    )

    # Fingerprint is the sole identity of an alert.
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


def downgrade() -> None:
    # This restores the composite key structure, but cannot restore
    # duplicate association rows removed by the upgrade.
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
