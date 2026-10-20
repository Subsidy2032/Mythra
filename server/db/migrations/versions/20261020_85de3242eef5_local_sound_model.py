"""local sound model

Stable Audio 3 Medium for sound effects and ambience, on the Local platform (see docs/local-models.md). Mock stays
the default.

Revision ID: 85de3242eef5
Revises: 69dedc720736
Create Date: 2026-10-20 20:01:12.507330
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '85de3242eef5'
down_revision: str | None = '69dedc720736'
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
    sa.column("retired", sa.Boolean),
    sa.column("notes", sa.Text),
)

NOTES = (
    "Verified against https://huggingface.co/stabilityai/stable-audio-3-medium, "
    "https://github.com/Stability-AI/stable-audio-3 and diffusers 0.41.0's StableAudio3Pipeline on 2026-10-20. "
    "Stability AI Community License: free under US$1M annual revenue, commercial use needs registering with "
    "Stability. The model makes up to 380 s, but decoding memory grows with length (9 GB at 120 s on an RTX 5080), "
    "so it's capped at 120 s; ambience loops. Takes a seed."
)


def upgrade() -> None:
    op.bulk_insert(models, [{
        "platform": "local", "id": "stable-audio-3-medium", "type": "sound", "max_reference_images": 0,
        "supports_first_frame": False, "clip_seconds": [], "max_seconds": 120, "supports_seed": True,
        "retired": False, "notes": NOTES,
    }])


def downgrade() -> None:
    op.execute(models.delete().where(models.c.platform == "local", models.c.id == "stable-audio-3-medium"))
