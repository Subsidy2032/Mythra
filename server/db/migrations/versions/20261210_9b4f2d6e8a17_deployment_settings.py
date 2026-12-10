"""deployment settings

- deployment_settings: the prices (a platform's billing and plan, a model's rates by billing) and limits this
  deployment set on the settings page, over server/model_prices.toml's and server/model_limits.toml's. Starts empty:
  MYTHRA_MODEL_PRICES and MYTHRA_MODEL_LIMITS aren't read any more, and their values are entered on the page.
- settings_version: one row, counted up with each change to them, so running processes read them again.

Revision ID: 9b4f2d6e8a17
Revises: 7d3e9a1c5b28
Create Date: 2026-12-10 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '9b4f2d6e8a17'
down_revision: str | None = '7d3e9a1c5b28'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('deployment_settings',
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('name', sa.Text(), nullable=False),
    sa.Column('value', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_by', sa.Integer(), nullable=True),
    sa.CheckConstraint("kind IN ('platform_price', 'model_price', 'limit')", name=op.f('ck_deployment_settings_kind')),
    sa.ForeignKeyConstraint(['updated_by'], ['users.id'], name=op.f('fk_deployment_settings_updated_by_users'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('kind', 'name', name=op.f('pk_deployment_settings'))
    )
    op.create_table('settings_version',
    sa.Column('id', sa.Integer(), autoincrement=False, nullable=False),
    sa.Column('version', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.CheckConstraint('id = 1', name=op.f('ck_settings_version_one_row')),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_settings_version'))
    )
    op.execute("INSERT INTO settings_version (id, version) VALUES (1, 0)")


def downgrade() -> None:
    op.drop_table('settings_version')
    op.drop_table('deployment_settings')
