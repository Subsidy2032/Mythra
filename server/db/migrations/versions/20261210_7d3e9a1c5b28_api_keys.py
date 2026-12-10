"""api keys

- api_keys: each provider's API key, as set on the settings page, encrypted with the deployment's secret key file.
  Starts empty: keys in the environment or .env aren't read any more, and are entered again on the page.

Revision ID: 7d3e9a1c5b28
Revises: 4a7c1e9b3f05
Create Date: 2026-12-10 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '7d3e9a1c5b28'
down_revision: str | None = '4a7c1e9b3f05'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('api_keys',
    sa.Column('platform', sa.String(length=64), nullable=False),
    sa.Column('ciphertext', sa.Text(), nullable=False),
    sa.Column('hint', sa.String(length=8), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['updated_by'], ['users.id'], name=op.f('fk_api_keys_updated_by_users'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('platform', name=op.f('pk_api_keys'))
    )


def downgrade() -> None:
    op.drop_table('api_keys')
