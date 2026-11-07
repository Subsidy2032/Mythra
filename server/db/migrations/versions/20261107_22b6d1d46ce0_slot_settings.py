"""slot settings

- slots.settings: what the user set on an output for its model, read with its step's SETTINGS; empty until something
  is set. It replaces slots.speaker, which held lip sync's one setting: a speaker marked there becomes
  {"speaker": {"x", "y", "keyframe"}}.

Revision ID: 22b6d1d46ce0
Revises: 70cfc4e3a3e8
Create Date: 2026-11-07 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '22b6d1d46ce0'
down_revision: str | None = '70cfc4e3a3e8'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'slots',
        sa.Column('settings', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
    )
    op.execute("UPDATE slots SET settings = jsonb_build_object('speaker', speaker) WHERE speaker IS NOT NULL")
    op.drop_column('slots', 'speaker')


def downgrade() -> None:
    op.add_column('slots', sa.Column('speaker', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.execute("UPDATE slots SET speaker = settings -> 'speaker' WHERE settings ? 'speaker'")
    op.drop_column('slots', 'settings')
