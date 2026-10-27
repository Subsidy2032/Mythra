"""scene target length

- scenes.target_seconds: about how long the scene should run, which its script plans its shots' seconds to; null
  leaves it to the story.

Revision ID: 7d93b4bd971a
Revises: 51e954c96c7b
Create Date: 2026-10-27 13:45:44.989492
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '7d93b4bd971a'
down_revision: str | None = '51e954c96c7b'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('scenes', sa.Column('target_seconds', sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column('scenes', 'target_seconds')
