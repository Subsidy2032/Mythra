"""create model catalog tables

Revision ID: 8c763088b90a
Revises: bd9db98e3ef2
Create Date: 2026-10-16 10:34:48.144287
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '8c763088b90a'
down_revision: str | None = 'bd9db98e3ef2'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('platforms',
    sa.Column('name', sa.String(length=64), nullable=False),
    sa.PrimaryKeyConstraint('name', name=op.f('pk_platforms'))
    )
    op.create_table('models',
    sa.Column('platform', sa.String(length=64), nullable=False),
    sa.Column('id', sa.Text(), nullable=False),
    sa.Column('type', sa.String(length=16), nullable=False),
    sa.Column('max_reference_images', sa.Integer(), nullable=False),
    sa.Column('supports_first_frame', sa.Boolean(), nullable=False),
    sa.Column('clip_seconds', postgresql.ARRAY(sa.Integer()), nullable=False),
    sa.Column('retired', sa.Boolean(), nullable=False),
    sa.Column('notes', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['platform'], ['platforms.name'], name=op.f('fk_models_platform_platforms'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('platform', 'id', name=op.f('pk_models'))
    )


def downgrade() -> None:
    op.drop_table('models')
    op.drop_table('platforms')
