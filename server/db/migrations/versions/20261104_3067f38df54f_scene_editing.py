"""scene editing

- scenes.editing: how its shots are put together (transitions, and the fades and black at its start and end); empty
  for the defaults, a fade to black at the end.

Revision ID: 3067f38df54f
Revises: 34a541c3c9c4
Create Date: 2026-11-04 19:07:58.937427
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '3067f38df54f'
down_revision: str | None = '34a541c3c9c4'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'scenes',
        sa.Column('editing', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
    )


def downgrade() -> None:
    op.drop_column('scenes', 'editing')
