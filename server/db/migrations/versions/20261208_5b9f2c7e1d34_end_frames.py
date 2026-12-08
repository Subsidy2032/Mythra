"""end frames

- models.supports_last_frame: a video model can end on a given image (a shot's end frame), after a first frame.
- model_choices: every project's end frame step uses the model its keyframe step does, so a shot's two pictures are
  drawn alike (new projects get one for every step).

The clients declare the capability (server/catalog_sync.py sets it after the migrations).

Revision ID: 5b9f2c7e1d34
Revises: e3a8c51f7d20
Create Date: 2026-12-08 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '5b9f2c7e1d34'
down_revision: str | None = 'e3a8c51f7d20'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'models',
        sa.Column('supports_last_frame', sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.execute(
        "INSERT INTO model_choices (project_id, step, platform, model_id) "
        "SELECT project_id, 'end_frame', platform, model_id FROM model_choices WHERE step = 'keyframe' "
        "ON CONFLICT DO NOTHING"
    )


def downgrade() -> None:
    op.execute("DELETE FROM model_choices WHERE step = 'end_frame'")
    op.drop_column('models', 'supports_last_frame')
