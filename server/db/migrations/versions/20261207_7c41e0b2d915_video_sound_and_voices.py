"""video sound and voices

- models.supports_sound: a video model can make its clip's soundtrack from a description, for workflows that make
  sound with the picture.
- models.max_voices: how many speakers' voices (of its platform) a video model that speaks lines takes.

The clients declare both (server/catalog_sync.py sets them after the migrations).

Revision ID: 7c41e0b2d915
Revises: 3d9e6b1f0a42
Create Date: 2026-12-07 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '7c41e0b2d915'
down_revision: str | None = '3d9e6b1f0a42'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('models', sa.Column('supports_sound', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column('models', sa.Column('max_voices', sa.Integer(), server_default='0', nullable=False))


def downgrade() -> None:
    op.drop_column('models', 'max_voices')
    op.drop_column('models', 'supports_sound')
