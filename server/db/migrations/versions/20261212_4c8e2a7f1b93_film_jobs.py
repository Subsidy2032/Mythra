"""film jobs

- jobs.kind: make_film, which makes the whole film (its captions, then its video) from the scenes put together.

The film's takes need no table of their own: its slots are the project's, with no scene and no asset.

Revision ID: 4c8e2a7f1b93
Revises: 9b4f2d6e8a17
Create Date: 2026-12-12 10:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = '4c8e2a7f1b93'
down_revision: str | None = '9b4f2d6e8a17'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KINDS = "kind IN ('run', 'redo', 'run_all', 'generate_asset', 'change_take', 'make_film')"
OLD_KINDS = "kind IN ('run', 'redo', 'run_all', 'generate_asset', 'change_take')"


def upgrade() -> None:
    op.drop_constraint(op.f('ck_jobs_kind'), 'jobs', type_='check')
    op.create_check_constraint(op.f('ck_jobs_kind'), 'jobs', KINDS)


def downgrade() -> None:
    # Their generations go with them (generations.job_id cascades).
    op.execute("DELETE FROM jobs WHERE kind = 'make_film'")
    op.drop_constraint(op.f('ck_jobs_kind'), 'jobs', type_='check')
    op.create_check_constraint(op.f('ck_jobs_kind'), 'jobs', OLD_KINDS)
