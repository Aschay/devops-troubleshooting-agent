
"""repair investigation fingerprints from original Alertmanager payload

Revision ID: b7d3e9a21f64
Revises: 1866546c330a
Create Date: 2026-12-23
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = "b7d3e9a21f64"
down_revision: Union[str, Sequence[str], None] = "1866546c330a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Repair fingerprints using each investigation's original payload."""

    bind = op.get_bind()

    investigations = sa.table(
        "investigations",
        sa.column("id", postgresql.UUID(as_uuid=True)),
        sa.column("alertmanager_payload", sa.JSON()),
        sa.column("fingerprints", sa.JSON()),
    )

    rows = bind.execute(
        sa.select(
            investigations.c.id,
            investigations.c.alertmanager_payload,
        ).where(investigations.c.alertmanager_payload.is_not(None))
    ).mappings()

    for row in rows:
        payload = row["alertmanager_payload"]

        if not isinstance(payload, dict):
            continue

        alerts = payload.get("alerts")

        if not isinstance(alerts, list):
            continue

        fingerprints = sorted(
            {
                alert["fingerprint"]
                for alert in alerts
                if (
                    isinstance(alert, dict)
                    and isinstance(alert.get("fingerprint"), str)
                    and alert["fingerprint"]
                )
            }
        )

        # Keep existing data when the original payload has no
        # usable fingerprints.
        if not fingerprints:
            continue

        bind.execute(
            sa.update(investigations)
            .where(investigations.c.id == row["id"])
            .values(fingerprints=fingerprints)
        )


def downgrade() -> None:
    """Data repair is intentionally irreversible."""
