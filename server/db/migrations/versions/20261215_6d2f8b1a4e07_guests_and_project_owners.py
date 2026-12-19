"""guests and project owners

- users.expires_at: when a guest of a public demo, and everything they made, is deleted; null for every other user.
- projects.owner_id: who created the project; null for projects made before owners were recorded. A guest sees only
  their own projects (docs/demo.md).

Revision ID: 6d2f8b1a4e07
Revises: 4c8e2a7f1b93
Create Date: 2026-12-15 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '6d2f8b1a4e07'
down_revision: str | None = '4c8e2a7f1b93'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('users', sa.Column('expires_at', sa.DateTime(timezone=True), nullable=True))
    op.create_index(op.f('ix_users_expires_at'), 'users', ['expires_at'])
    op.add_column('projects', sa.Column('owner_id', sa.Integer(), nullable=True))
    op.create_foreign_key(
        op.f('fk_projects_owner_id_users'), 'projects', 'users', ['owner_id'], ['id'], ondelete='SET NULL'
    )
    op.create_index(op.f('ix_projects_owner_id'), 'projects', ['owner_id'])


def downgrade() -> None:
    op.drop_index(op.f('ix_projects_owner_id'), table_name='projects')
    op.drop_constraint(op.f('fk_projects_owner_id_users'), 'projects', type_='foreignkey')
    op.drop_column('projects', 'owner_id')
    op.drop_index(op.f('ix_users_expires_at'), table_name='users')
    op.drop_column('users', 'expires_at')
