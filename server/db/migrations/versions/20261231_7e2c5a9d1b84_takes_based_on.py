"""takes based on

- takes.based_on: the takes of other outputs a take counts as made from, and the seed that was set for it, for a step
  that looks back at them to tell what has changed since: a scene's staging, which then stays as far as it still fits
  its script and its set. Null for every other step's takes, and for the stagings made before this, which go by their
  input_hash alone, as they did.

Revision ID: 7e2c5a9d1b84
Revises: 4a8e2d6f9c13
Create Date: 2026-12-31 21:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '7e2c5a9d1b84'
down_revision: str | None = '4a8e2d6f9c13'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('takes', sa.Column('based_on', postgresql.JSONB(none_as_null=True), nullable=True))


def downgrade() -> None:
    # Nothing that was made is lost with it: a staging then goes out of date with any change, as before.
    op.drop_column('takes', 'based_on')
