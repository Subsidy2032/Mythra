"""slot speaker

- slots.speaker: a lip sync output's speaker, marked on the shot's keyframe ({"x", "y", "keyframe"}); null until it's
  marked, and for other outputs.

Revision ID: 70cfc4e3a3e8
Revises: 3067f38df54f
Create Date: 2026-11-06 14:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '70cfc4e3a3e8'
down_revision: str | None = '3067f38df54f'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('slots', sa.Column('speaker', postgresql.JSONB(astext_type=sa.Text()), nullable=True))


def downgrade() -> None:
    op.drop_column('slots', 'speaker')
