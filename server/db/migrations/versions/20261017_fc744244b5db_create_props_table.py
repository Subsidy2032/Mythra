"""create props table

Props are a project's objects: products, props and logos, with `must_match` set for real objects whose uploaded
reference image must be followed exactly. Their reference images are asset slots of kind `prop`.

Downgrading deletes props' reference image slots and jobs, since the older code doesn't know the kind, and takes
the props out of saved scripts (`new_props`, and each shot's `props`), which the older code would reject.

Revision ID: fc744244b5db
Revises: 938628785b93
Create Date: 2026-10-17 19:18:32.033453
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = 'fc744244b5db'
down_revision: str | None = '938628785b93'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'props',
        sa.Column('project_id', sa.String(length=64), nullable=False),
        sa.Column('id', sa.String(length=64), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('description', sa.Text(), nullable=False),
        sa.Column('must_match', sa.Boolean(), server_default=sa.text('false'), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], name=op.f('fk_props_project_id_projects'),
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('project_id', 'id', name=op.f('pk_props')),
    )


def downgrade() -> None:
    op.execute("DELETE FROM slots WHERE asset_kind = 'prop'")
    op.execute("DELETE FROM jobs WHERE asset_kind = 'prop'")
    op.execute("""
        UPDATE takes SET content = (content - 'new_props') || jsonb_build_object('shots', (
            SELECT coalesce(jsonb_agg(shot - 'props' ORDER BY position), '[]'::jsonb)
            FROM jsonb_array_elements(content -> 'shots') WITH ORDINALITY AS shots(shot, position)
        ))
        WHERE jsonb_typeof(content -> 'shots') = 'array'
    """)
    op.drop_table('props')
