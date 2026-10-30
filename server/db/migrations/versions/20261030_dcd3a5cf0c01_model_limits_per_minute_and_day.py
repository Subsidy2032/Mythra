"""model limits per minute and day

- limit_uses: when each generation under a limit per minute or day started, kept for a day so the limits can count
  generations that have ended.
- jobs.waiting: what a running job waits to start, and why.

Revision ID: dcd3a5cf0c01
Revises: b87cc97e8a27
Create Date: 2026-10-30 13:23:53.118645
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'dcd3a5cf0c01'
down_revision: str | None = 'b87cc97e8a27'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('limit_uses',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('limit_key', sa.Text(), nullable=False),
    sa.Column('used_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_limit_uses'))
    )
    op.create_index('ix_limit_uses_limit_key_used_at', 'limit_uses', ['limit_key', 'used_at'], unique=False)
    op.add_column('jobs', sa.Column('waiting', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False))


def downgrade() -> None:
    op.drop_column('jobs', 'waiting')
    op.drop_index('ix_limit_uses_limit_key_used_at', table_name='limit_uses')
    op.drop_table('limit_uses')
