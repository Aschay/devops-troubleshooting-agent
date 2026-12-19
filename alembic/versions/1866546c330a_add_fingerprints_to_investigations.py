"""add fingerprints to investigations

Revision ID: 1866546c330a
Revises: a6c41d8e92b7
Create Date: 2026-12-19 12:47:14.533649

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '1866546c330a'
down_revision: Union[str, Sequence[str], None] = 'a6c41d8e92b7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
