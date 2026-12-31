"""scene trash

- scenes.trashed_until: when a scene in its project's trash is deleted for good. Null for a scene that's in its project,
  as every scene is that was there before this.
- projects.last_deleted_scene: the highest number of a scene that was deleted for good, which no scene is given again. 0
  for a project no scene of which was, and for every project there was before this: which numbers were given in it isn't
  known, and nothing is left of the scenes that had them.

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
    # The projects first, as whatever queues a job in a scene takes them.
    op.add_column('projects', sa.Column('last_deleted_scene', sa.Integer(), server_default='0', nullable=False))
    op.add_column('scenes', sa.Column('trashed_until', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    # Deletes no scene: those in the trash are back in their projects, to be deleted again.
    op.drop_column('projects', 'last_deleted_scene')
    op.drop_column('scenes', 'trashed_until')
