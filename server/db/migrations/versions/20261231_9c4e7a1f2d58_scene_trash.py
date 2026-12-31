"""scene trash

- scenes.trashed_until: when a scene in its project's trash is deleted for good. Null for a scene that's in its project,
  as every scene is that was there before this.

Revision ID: 9c4e7a1f2d58
Revises: 3f6a9c2e7b15
Create Date: 2026-12-31 16:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '9c4e7a1f2d58'
down_revision: str | None = '3f6a9c2e7b15'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('scenes', sa.Column('trashed_until', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    # Deletes no scene: those in the trash are back in their projects, to be deleted again.
    op.drop_column('scenes', 'trashed_until')
