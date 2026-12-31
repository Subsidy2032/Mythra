"""project trash

- projects.trashed_until: when a project in the trash is deleted for good. Null for a project that's there, as every
  project is that was there before this.
- deleted_projects: the IDs of the projects that were deleted for good, which no project is given again. It starts
  empty: which IDs the projects deleted before this had isn't known.

Revision ID: c1f47a9e2b63
Revises: 5d8b3c1e7a42
Create Date: 2026-12-31 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'c1f47a9e2b63'
down_revision: str | None = '5d8b3c1e7a42'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('projects', sa.Column('trashed_until', sa.DateTime(timezone=True), nullable=True))
    op.create_table('deleted_projects',
    sa.Column('id', sa.String(length=64), nullable=False),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_deleted_projects'))
    )


def downgrade() -> None:
    # Deletes no project: those in the trash are among the others again, to be deleted again.
    op.drop_table('deleted_projects')
    op.drop_column('projects', 'trashed_until')
