"""project seeds

- projects.seeds: the seed of every output made by a model of a type, by type ({"image": 42}). Existing projects get
  none, so their outputs keep a new seed each run and nothing goes stale.
- characters, locations, props: seed, the seed of the entry's reference images, over the project's image seed.

Revision ID: c4e1a9b7d203
Revises: 7813957ced81
Create Date: 2026-10-24 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'c4e1a9b7d203'
down_revision: str | None = '7813957ced81'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('projects', sa.Column('seeds', postgresql.JSONB(astext_type=sa.Text()), server_default='{}',
                                        nullable=False))
    for table in ('characters', 'locations', 'props'):
        op.add_column(table, sa.Column('seed', sa.Integer(), nullable=True))


def downgrade() -> None:
    for table in ('characters', 'locations', 'props'):
        op.drop_column(table, 'seed')
    op.drop_column('projects', 'seeds')
