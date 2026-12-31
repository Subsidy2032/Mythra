"""scene positions

- scenes.position: where a scene comes in its project's story, which a person can change. The scenes there were before
  this came in the order of their numbers, those in the trash too.

Revision ID: 5d8b3c1e7a42
Revises: 9c4e7a1f2d58
Create Date: 2026-12-31 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '5d8b3c1e7a42'
down_revision: str | None = '9c4e7a1f2d58'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('scenes', sa.Column('position', sa.Integer(), nullable=True))
    op.execute('UPDATE scenes SET position = number')
    op.alter_column('scenes', 'position', nullable=False)


def downgrade() -> None:
    # The scenes come in the order of their numbers again, wherever they were moved.
    op.drop_column('scenes', 'position')
