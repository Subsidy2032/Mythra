"""project rules

- projects.rules: what every script must keep to, in the user's words, in order.

Revision ID: 4a7c1e9b3f05
Revises: e71b4c09d2a8
Create Date: 2026-12-09 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '4a7c1e9b3f05'
down_revision: str | None = 'e71b4c09d2a8'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'projects', sa.Column('rules', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False)
    )


def downgrade() -> None:
    op.drop_column('projects', 'rules')
