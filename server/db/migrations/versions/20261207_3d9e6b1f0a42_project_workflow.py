"""project workflow

- projects.workflow: the workflow the project runs (server/workflows/); projects made before get "film", which runs
  what they ran.
- projects.workflow_choices: the option it picked for each of its workflow's choices; none picked uses the defaults.

Revision ID: 3d9e6b1f0a42
Revises: 05a3a56f3fa9
Create Date: 2026-12-07 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '3d9e6b1f0a42'
down_revision: str | None = '05a3a56f3fa9'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('projects', sa.Column('workflow', sa.String(length=64), server_default='film', nullable=False))
    op.add_column('projects', sa.Column('workflow_choices', postgresql.JSONB(astext_type=sa.Text()),
                                        server_default='{}', nullable=False))


def downgrade() -> None:
    op.drop_column('projects', 'workflow_choices')
    op.drop_column('projects', 'workflow')
