"""job params

- jobs.params: what a job of its kind is given besides its target, as one JSON object by name, in place of a column
  for each (a change_take job's take, change and references), so a new one needs no migration.

Revision ID: e71b4c09d2a8
Revises: c3d8e2a51f60
Create Date: 2026-12-08 17:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'e71b4c09d2a8'
down_revision: str | None = 'c3d8e2a51f60'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'jobs', sa.Column('params', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False)
    )
    # Only change_take jobs have any; the others keep an empty object.
    op.execute(
        "UPDATE jobs SET params = jsonb_build_object('take', take, 'change', change, 'references', \"references\") "
        "WHERE kind = 'change_take'"
    )
    op.drop_column('jobs', 'references')
    op.drop_column('jobs', 'change')
    op.drop_column('jobs', 'take')


def downgrade() -> None:
    op.add_column('jobs', sa.Column('take', sa.Integer(), nullable=True))
    op.add_column('jobs', sa.Column('change', sa.Text(), nullable=True))
    op.add_column(
        'jobs',
        sa.Column('references', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    )
    op.execute(
        "UPDATE jobs SET take = (params->>'take')::integer, change = params->>'change', "
        "\"references\" = COALESCE(params->'references', '[]'::jsonb)"
    )
    op.drop_column('jobs', 'params')
