"""sound effects and ambience

- The `sound` model type, and `models.max_seconds` (longest clip a sound or music model makes; 0 = not set).
- Slots per sound effect (`slots.effect`) and effect IDs per scene (`scenes.next_effect_number`).
- Mock gets a sound model (the default for the type), and its music model a maximum length.

Downgrading deletes every sound effect slot and sound model choice, since the older schema can't hold them.

Revision ID: d1ef63c7c01c
Revises: 3c5b439968b9
Create Date: 2026-10-16 11:25:14.610071
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'd1ef63c7c01c'
down_revision: str | None = '3c5b439968b9'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

model_types = sa.table("model_types", sa.column("name", sa.String))
models = sa.table(
    "models",
    sa.column("platform", sa.String),
    sa.column("id", sa.Text),
    sa.column("type", sa.String),
    sa.column("max_reference_images", sa.Integer),
    sa.column("supports_first_frame", sa.Boolean),
    sa.column("clip_seconds", postgresql.ARRAY(sa.Integer)),
    sa.column("aspect_ratios", postgresql.ARRAY(sa.Text)),
    sa.column("max_seconds", sa.Integer),
    sa.column("retired", sa.Boolean),
    sa.column("is_default", sa.Boolean),
    sa.column("notes", sa.Text),
)

TARGET_COLUMNS = ['project_id', 'scene_number', 'step', 'shot', 'asset_kind', 'asset_id']


def upgrade() -> None:
    op.add_column('models', sa.Column('max_seconds', sa.Integer(), server_default='0', nullable=False))
    op.add_column('scenes', sa.Column('next_effect_number', sa.Integer(), server_default='1', nullable=False))
    op.add_column('slots', sa.Column('effect', sa.String(length=64), nullable=True))
    op.drop_constraint(op.f('uq_slots_target'), 'slots', type_='unique')
    op.create_unique_constraint(
        'uq_slots_target',
        'slots',
        ['project_id', 'scene_number', 'step', 'shot', 'effect', 'asset_kind', 'asset_id'],
        postgresql_nulls_not_distinct=True,
    )

    op.bulk_insert(model_types, [{"name": "sound"}])
    op.bulk_insert(models, [{
        "platform": "mock", "id": "mock-sound", "type": "sound", "max_reference_images": 0,
        "supports_first_frame": False, "clip_seconds": [], "aspect_ratios": [], "max_seconds": 30,
        "retired": False, "is_default": True,
        "notes": "Fake model for development and tests; makes no API calls.",
    }])
    op.execute(models.update().where(models.c.platform == "mock", models.c.id == "mock-music").values(max_seconds=300))


def downgrade() -> None:
    op.execute("DELETE FROM slots WHERE effect IS NOT NULL")
    op.execute(
        "DELETE FROM model_choices WHERE (platform, model_id) IN (SELECT platform, id FROM models WHERE type = 'sound')"
    )
    op.execute("DELETE FROM models WHERE type = 'sound'")
    op.execute("DELETE FROM model_types WHERE name = 'sound'")

    op.drop_constraint('uq_slots_target', 'slots', type_='unique')
    op.create_unique_constraint(
        op.f('uq_slots_target'), 'slots', TARGET_COLUMNS, postgresql_nulls_not_distinct=True
    )
    op.drop_column('slots', 'effect')
    op.drop_column('scenes', 'next_effect_number')
    op.drop_column('models', 'max_seconds')
