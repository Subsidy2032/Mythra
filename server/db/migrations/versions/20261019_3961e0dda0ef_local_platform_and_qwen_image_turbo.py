"""local platform and qwen image turbo

The Local platform runs open-weight models on this machine's GPU (see docs/local-models.md), starting with
Qwen-Image-2.1-Turbo for images. Mock stays the default.

Revision ID: 3961e0dda0ef
Revises: 8814158b8dea
Create Date: 2026-10-19 18:11:44.738473
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '3961e0dda0ef'
down_revision: str | None = '8814158b8dea'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

platforms = sa.table("platforms", sa.column("name", sa.String))
models = sa.table(
    "models",
    sa.column("platform", sa.String),
    sa.column("id", sa.Text),
    sa.column("type", sa.String),
    sa.column("max_reference_images", sa.Integer),
    sa.column("supports_first_frame", sa.Boolean),
    sa.column("clip_seconds", postgresql.ARRAY(sa.Integer)),
    sa.column("aspect_ratios", postgresql.ARRAY(sa.Text)),
    sa.column("supports_seed", sa.Boolean),
    sa.column("retired", sa.Boolean),
    sa.column("notes", sa.Text),
)

NOTES = (
    "Verified against https://huggingface.co/Qwen/Qwen-Image-2.1-Turbo and diffusers 0.41.0's QwenImage21Pipeline "
    "on 2026-10-19. Qwen Research License: non-commercial use only. Takes up to 10 reference images; capped at 3 "
    "to keep VRAM down. Aspect ratios are the model's presets, made at about 1 MP."
)


def upgrade() -> None:
    op.bulk_insert(platforms, [{"name": "local"}])
    op.bulk_insert(models, [{
        "platform": "local",
        "id": "qwen-image-2.1-turbo",
        "type": "image",
        "max_reference_images": 3,
        "supports_first_frame": False,
        "clip_seconds": [],
        "aspect_ratios": ["16:9", "9:16", "1:1", "4:3", "3:4", "3:2", "2:3"],
        "supports_seed": True,
        "retired": False,
        "notes": NOTES,
    }])


def downgrade() -> None:
    op.execute(models.delete().where(models.c.platform == "local", models.c.id == "qwen-image-2.1-turbo"))
    op.execute(platforms.delete().where(platforms.c.name == "local"))
