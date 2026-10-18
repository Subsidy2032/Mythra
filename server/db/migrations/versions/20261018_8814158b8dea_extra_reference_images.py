"""extra reference images

- characters, locations, props: extra_images, reference images besides the main one ([{"id", "label"}]).
- slots.asset_image, jobs.asset_image: which extra image of an asset a slot or job is for; NULL for the main
  image, so existing slots and jobs keep meaning the main image. It joins the slot's unique target.

Downgrading deletes the extra images' slots (their takes go with them; their files are left for the orphaned media
cleanup) and jobs, and takes the shots' images out of saved scripts, since the older code rejects them.

Revision ID: 8814158b8dea
Revises: 87719e0c93aa
Create Date: 2026-10-18 22:01:25.336109
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '8814158b8dea'
down_revision: str | None = '87719e0c93aa'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TARGET_COLUMNS = ['project_id', 'scene_number', 'step', 'shot', 'effect', 'asset_kind', 'asset_id']


def upgrade() -> None:
    for table in ('characters', 'locations', 'props'):
        op.add_column(table, sa.Column('extra_images', postgresql.JSONB(astext_type=sa.Text()), server_default='[]',
                                       nullable=False))
    op.add_column('slots', sa.Column('asset_image', sa.String(length=64), nullable=True))
    op.add_column('jobs', sa.Column('asset_image', sa.String(length=64), nullable=True))
    op.drop_constraint('uq_slots_target', 'slots', type_='unique')
    op.create_unique_constraint(
        'uq_slots_target', 'slots', TARGET_COLUMNS + ['asset_image'], postgresql_nulls_not_distinct=True
    )


def downgrade() -> None:
    op.execute("DELETE FROM slots WHERE asset_image IS NOT NULL")
    op.execute("DELETE FROM jobs WHERE asset_image IS NOT NULL")
    op.execute("""
        UPDATE takes SET content = jsonb_set(
            content, '{shots}', (SELECT jsonb_agg(shot - 'images') FROM jsonb_array_elements(content -> 'shots') shot)
        )
        WHERE jsonb_typeof(content -> 'shots') = 'array' AND jsonb_array_length(content -> 'shots') > 0
    """)
    op.drop_constraint('uq_slots_target', 'slots', type_='unique')
    op.create_unique_constraint('uq_slots_target', 'slots', TARGET_COLUMNS, postgresql_nulls_not_distinct=True)
    op.drop_column('jobs', 'asset_image')
    op.drop_column('slots', 'asset_image')
    for table in ('characters', 'locations', 'props'):
        op.drop_column(table, 'extra_images')
