"""slots selected before skip

- slots.selected_before_skip: the take that was in use when the output turned out not to be needed, such as a location's
  set that was turned off, so the same one is used once it's needed again. Null for those skipped before this, which go
  back to the newest take that still fits, as they did.

Revision ID: 4a8e2d6f9c13
Revises: c1f47a9e2b63
Create Date: 2027-01-01 05:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '4a8e2d6f9c13'
down_revision: str | None = 'c1f47a9e2b63'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('slots', sa.Column('selected_before_skip', sa.Integer(), nullable=True))


def downgrade() -> None:
    # What's turned off then comes back with its newest take that fits, as before.
    op.drop_column('slots', 'selected_before_skip')
