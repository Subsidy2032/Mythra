"""project loudness

- projects.loudness: the loudness standard its scenes are mixed to; projects made before get "web".

Revision ID: 34a541c3c9c4
Revises: 06bf2609f8fc
Create Date: 2026-11-04 18:59:39.986442
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '34a541c3c9c4'
down_revision: str | None = '06bf2609f8fc'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('projects', sa.Column('loudness', sa.String(length=16), server_default='web', nullable=False))


def downgrade() -> None:
    op.drop_column('projects', 'loudness')
