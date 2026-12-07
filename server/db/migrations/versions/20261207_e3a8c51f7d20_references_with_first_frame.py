"""references with first frame

- models.supports_references_with_first_frame: a video model takes reference images in the same request as a first
  frame. Seedance 2.5 refuses the two together.

The clients declare it (server/catalog_sync.py sets it after the migrations).

Revision ID: e3a8c51f7d20
Revises: b6e2d47a9c13
Create Date: 2026-12-07 19:40:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'e3a8c51f7d20'
down_revision: str | None = 'b6e2d47a9c13'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'models',
        sa.Column('supports_references_with_first_frame', sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column('models', 'supports_references_with_first_frame')
