"""local music model

ACE-Step 1.5 XL Turbo for music, on the Local platform (see docs/local-models.md). It takes a reference track,
which variations on a project's theme use. Mock stays the default.

Revision ID: 69dedc720736
Revises: 9b495301113f
Create Date: 2026-10-20 19:32:05.161842
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '69dedc720736'
down_revision: str | None = '9b495301113f'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

models = sa.table(
    "models",
    sa.column("platform", sa.String),
    sa.column("id", sa.Text),
    sa.column("type", sa.String),
    sa.column("max_reference_images", sa.Integer),
    sa.column("supports_first_frame", sa.Boolean),
    sa.column("clip_seconds", postgresql.ARRAY(sa.Integer)),
    sa.column("max_seconds", sa.Integer),
    sa.column("supports_seed", sa.Boolean),
    sa.column("supports_audio_reference", sa.Boolean),
    sa.column("retired", sa.Boolean),
    sa.column("notes", sa.Text),
)

NOTES = (
    "Verified against https://huggingface.co/ACE-Step/acestep-v15-xl-turbo-diffusers, "
    "https://github.com/ace-step/ACE-Step-1.5 and diffusers 0.41.0's AceStepPipeline on 2026-10-20. MIT. "
    "Makes 10 s to 10 min of music (600 s ran on an RTX 5080); takes a seed and a reference track for its style."
)


def upgrade() -> None:
    op.bulk_insert(models, [{
        "platform": "local", "id": "acestep-v1.5-xl-turbo", "type": "music", "max_reference_images": 0,
        "supports_first_frame": False, "clip_seconds": [], "max_seconds": 600, "supports_seed": True,
        "supports_audio_reference": True, "retired": False, "notes": NOTES,
    }])


def downgrade() -> None:
    op.execute(models.delete().where(models.c.platform == "local", models.c.id == "acestep-v1.5-xl-turbo"))
