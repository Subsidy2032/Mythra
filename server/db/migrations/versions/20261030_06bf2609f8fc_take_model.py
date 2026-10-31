"""take model

- takes.model: the model that made a take ("platform/id"), now that choosing another model doesn't make takes stale,
  so it can't be told from their state; NULL for takes no model made, and for those made before.

Revision ID: 06bf2609f8fc
Revises: dcd3a5cf0c01
Create Date: 2026-10-30 13:49:20.719154
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '06bf2609f8fc'
down_revision: str | None = 'dcd3a5cf0c01'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('takes', sa.Column('model', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('takes', 'model')
