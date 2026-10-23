"""job current target

- jobs.current: the step and target a running job is working on, so a client can say what's being made, not only
  what's finished.

Revision ID: 7813957ced81
Revises: 85de3242eef5
Create Date: 2026-10-23 16:40:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '7813957ced81'
down_revision: str | None = '85de3242eef5'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('jobs', sa.Column('current', postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    op.drop_column('jobs', 'current')
