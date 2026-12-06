"""graphics

- graphics: a project's own images (logos, end cards), with their files in the media folder, which a scene's end card
  draws over it when it's put together.

Revision ID: 8f3a61c2d4e7
Revises: c0575e9d1a3b
Create Date: 2026-12-06 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '8f3a61c2d4e7'
down_revision: str | None = 'c0575e9d1a3b'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'graphics',
        sa.Column('project_id', sa.String(length=64), nullable=False),
        sa.Column('id', sa.String(length=64), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('media_key', sa.Text(), nullable=False),
        sa.Column('content_hash', sa.String(length=64), nullable=False),
        sa.Column('width', sa.Integer(), nullable=False),
        sa.Column('height', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], name=op.f('fk_graphics_project_id_projects'),
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('project_id', 'id', name=op.f('pk_graphics')),
    )


def downgrade() -> None:
    op.drop_table('graphics')
