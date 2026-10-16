"""catalog defaults, voices and aspect ratios

- platforms.default_voice: voice for speakers without one set; NULL (real platforms) means one must be set.
- models.is_default: the model new projects use for each type (one per type, never retired).
- models.aspect_ratios: ratios an image or video model can produce; empty until verified.

Mock gets a default voice, becomes the default for every type, and lists its aspect ratios.

Revision ID: 3c5b439968b9
Revises: 8ac2efd2a55c
Create Date: 2026-10-16 10:53:00.621929
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '3c5b439968b9'
down_revision: str | None = '8ac2efd2a55c'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

platforms = sa.table("platforms", sa.column("name", sa.String), sa.column("default_voice", sa.Text))
models = sa.table(
    "models",
    sa.column("platform", sa.String),
    sa.column("id", sa.Text),
    sa.column("is_default", sa.Boolean),
    sa.column("aspect_ratios", postgresql.ARRAY(sa.Text)),
)

MOCK_ASPECT_RATIOS = ["16:9", "9:16", "1:1"]


def upgrade() -> None:
    op.add_column('platforms', sa.Column('default_voice', sa.Text(), nullable=True))
    op.add_column(
        'models', sa.Column('aspect_ratios', postgresql.ARRAY(sa.Text()), server_default='{}', nullable=False)
    )
    op.add_column('models', sa.Column('is_default', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.create_index(
        'uq_models_default_per_type', 'models', ['type'], unique=True, postgresql_where=sa.text('is_default')
    )
    op.create_check_constraint(op.f('ck_models_default_not_retired'), 'models', 'NOT (is_default AND retired)')

    op.execute(platforms.update().where(platforms.c.name == "mock").values(default_voice="default"))
    op.execute(models.update().where(models.c.platform == "mock").values(is_default=True))
    op.execute(
        models.update()
        .where(models.c.platform == "mock", models.c.id.in_(["mock-image", "mock-video"]))
        .values(aspect_ratios=MOCK_ASPECT_RATIOS)
    )


def downgrade() -> None:
    op.drop_constraint(op.f('ck_models_default_not_retired'), 'models', type_='check')
    op.drop_index('uq_models_default_per_type', table_name='models', postgresql_where=sa.text('is_default'))
    op.drop_column('models', 'is_default')
    op.drop_column('models', 'aspect_ratios')
    op.drop_column('platforms', 'default_voice')
