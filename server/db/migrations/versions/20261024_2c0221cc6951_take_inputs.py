"""take inputs

- takes.inputs: the takes of other outputs the model was given ([{"output", "take"}]). Existing takes get NULL, since
  what they were given wasn't recorded.
- takes.left_out: what the model could have been given but wasn't, and why ([{"output", "reason"}]).

Revision ID: 2c0221cc6951
Revises: 90f79ba32010
Create Date: 2026-10-24 23:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '2c0221cc6951'
down_revision: str | None = '90f79ba32010'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('takes', sa.Column('inputs', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column('takes', sa.Column('left_out', postgresql.JSONB(astext_type=sa.Text()), server_default='[]',
                                     nullable=False))


def downgrade() -> None:
    op.drop_column('takes', 'left_out')
    op.drop_column('takes', 'inputs')
