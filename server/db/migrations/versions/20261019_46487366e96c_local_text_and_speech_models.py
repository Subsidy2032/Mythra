"""local text and speech models

Qwen3.5-9B for text, run by Ollama, and Kokoro-82M for speech, on the Local platform (see docs/local-models.md).
Kokoro is Local's only speech model, so its best voice becomes the platform's default. Mock stays the default.

Revision ID: 46487366e96c
Revises: 3961e0dda0ef
Create Date: 2026-10-19 20:35:37.187752
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '46487366e96c'
down_revision: str | None = '3961e0dda0ef'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

platforms = sa.table("platforms", sa.column("name", sa.String), sa.column("default_voice", sa.Text))
models = sa.table(
    "models",
    sa.column("platform", sa.String),
    sa.column("id", sa.Text),
    sa.column("type", sa.String),
    sa.column("max_reference_images", sa.Integer),
    sa.column("supports_first_frame", sa.Boolean),
    sa.column("clip_seconds", postgresql.ARRAY(sa.Integer)),
    sa.column("supports_seed", sa.Boolean),
    sa.column("supports_voice_cloning", sa.Boolean),
    sa.column("retired", sa.Boolean),
    sa.column("notes", sa.Text),
)

TEXT_NOTES = (
    "Verified against https://ollama.com/library/qwen3.5 (tag qwen3.5:9b) and https://docs.ollama.com/api/chat "
    "on 2026-10-19. Apache 2.0. Takes a seed through Ollama's options."
)
SPEECH_NOTES = (
    "Verified against https://huggingface.co/hexgrad/Kokoro-82M and kokoro 0.9.4 on 2026-10-19. Apache 2.0. "
    "Offers its 28 English voices; no seed and no voice cloning."
)


def model(model_id, model_type, notes, *, supports_seed):
    return {
        "platform": "local",
        "id": model_id,
        "type": model_type,
        "max_reference_images": 0,
        "supports_first_frame": False,
        "clip_seconds": [],
        "supports_seed": supports_seed,
        "supports_voice_cloning": False,
        "retired": False,
        "notes": notes,
    }


def upgrade() -> None:
    op.bulk_insert(models, [
        model("qwen3.5-9b", "text", TEXT_NOTES, supports_seed=True),
        model("kokoro-82m", "speech", SPEECH_NOTES, supports_seed=False),
    ])
    op.execute(platforms.update().where(platforms.c.name == "local").values(default_voice="af_heart"))


def downgrade() -> None:
    op.execute(platforms.update().where(platforms.c.name == "local").values(default_voice=None))
    op.execute(models.delete().where(models.c.platform == "local", models.c.id.in_(["qwen3.5-9b", "kokoro-82m"])))
