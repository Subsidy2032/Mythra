"""video changes and change references

- models.max_change_seconds: the longest video a video model can change as described (0 when it can't).
- jobs.references: the takes of other images a change_take job sends with the take it changes.

The clients declare the capability (server/catalog_sync.py sets it after the migrations).

Revision ID: 8e4f1a6c2b57
Revises: 5b9f2c7e1d34
Create Date: 2026-12-08 15:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '8e4f1a6c2b57'
down_revision: str | None = '5b9f2c7e1d34'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('models', sa.Column('max_change_seconds', sa.Integer(), server_default='0', nullable=False))
    op.add_column(
        'jobs', sa.Column('references', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False)
    )


def downgrade() -> None:
    op.drop_column('jobs', 'references')
    op.drop_column('models', 'max_change_seconds')
