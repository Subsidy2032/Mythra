"""job failure

- jobs.failure: a failed job's error in parts, where it's one output's: the output's step and target, why (without
  naming them), how many more failed, and whether the job made everything else it could. A client that names the job
  in its own words then says what failed once. Null for every job that failed before this: its error says it whole.

Revision ID: 3f6a9c2e7b15
Revises: 6d2f8b1a4e07
Create Date: 2026-12-31 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '3f6a9c2e7b15'
down_revision: str | None = '6d2f8b1a4e07'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('jobs', sa.Column('failure', postgresql.JSONB(none_as_null=True), nullable=True))


def downgrade() -> None:
    # Nothing is lost with it: each job's error still says the whole sentence.
    op.drop_column('jobs', 'failure')
