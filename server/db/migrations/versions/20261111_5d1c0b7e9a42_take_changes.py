"""take changes

- jobs.kind: change_take, a new take of an image output changed from one of its takes as the user described.
- jobs.take and jobs.change: the take a change_take job changes, and the change as described.

Revision ID: 5d1c0b7e9a42
Revises: 22b6d1d46ce0
Create Date: 2026-11-11 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '5d1c0b7e9a42'
down_revision: str | None = '22b6d1d46ce0'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KINDS = "kind IN ('run', 'redo', 'run_all', 'generate_asset', 'change_take')"
OLD_KINDS = "kind IN ('run', 'redo', 'run_all', 'generate_asset')"


def upgrade() -> None:
    op.add_column('jobs', sa.Column('take', sa.Integer(), nullable=True))
    op.add_column('jobs', sa.Column('change', sa.Text(), nullable=True))
    op.drop_constraint(op.f('ck_jobs_kind'), 'jobs', type_='check')
    op.create_check_constraint(op.f('ck_jobs_kind'), 'jobs', KINDS)


def downgrade() -> None:
    # Their generations go with them (generations.job_id cascades).
    op.execute("DELETE FROM jobs WHERE kind = 'change_take'")
    op.drop_constraint(op.f('ck_jobs_kind'), 'jobs', type_='check')
    op.create_check_constraint(op.f('ck_jobs_kind'), 'jobs', OLD_KINDS)
    op.drop_column('jobs', 'change')
    op.drop_column('jobs', 'take')
