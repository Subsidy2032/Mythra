"""seed initial model catalog

The models that used to be hardcoded, plus the Mock platform the pipeline uses by default.

Catalog changes are data migrations like this one (see docs/model-catalog.md). Write rows as literal
values and never import app code: a migration must keep doing exactly what it did when it was written.

Revision ID: a2c7c1e9f76b
Revises: 8c763088b90a
Create Date: 2026-10-16 10:35:12.483551
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'a2c7c1e9f76b'
down_revision: str | None = '8c763088b90a'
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
    sa.column("retired", sa.Boolean),
    sa.column("notes", sa.Text),
)

UNVERIFIED = "Unverified: from secondary sources, 2026-10-08. Capabilities not set yet."
MOCK = "Fake model for development and tests; makes no API calls."


def model(platform, model_id, model_type, notes, *, max_reference_images=0, supports_first_frame=False,
          clip_seconds=()):
    return {
        "platform": platform,
        "id": model_id,
        "type": model_type,
        "max_reference_images": max_reference_images,
        "supports_first_frame": supports_first_frame,
        "clip_seconds": list(clip_seconds),
        "retired": False,
        "notes": notes,
    }


MODELS = [
    model("anthropic", "claude-fable-5-1", "text", UNVERIFIED),
    model("anthropic", "claude-opus-5-5", "text", UNVERIFIED),
    model("anthropic", "claude-sonnet-5-5", "text", UNVERIFIED),
    model("anthropic", "claude-haiku-5-5", "text", UNVERIFIED),
    model("openai", "gpt-5.6", "text", UNVERIFIED),
    model("openai", "gpt-5.5", "text", UNVERIFIED),
    model("openai", "gpt-image-2", "image", UNVERIFIED),
    model("google", "gemini-3.1-pro-preview", "text", UNVERIFIED),
    model("google", "gemini-3.6-flash", "text", UNVERIFIED),
    model("google", "gemini-3.5-flash-lite", "text", UNVERIFIED),
    model("google", "veo-3.1-generate-preview", "video", UNVERIFIED),
    model("google", "veo-3.1-fast-generate-preview", "video", UNVERIFIED),
    model("google", "veo-3.1-lite-generate-preview", "video", UNVERIFIED),
    model("elevenlabs", "eleven_v4", "speech", UNVERIFIED),
    model("elevenlabs", "eleven_v4_turbo", "speech", UNVERIFIED),
    model("elevenlabs", "eleven_v3", "speech", UNVERIFIED),
    model("elevenlabs", "eleven_multilingual_v2", "speech", UNVERIFIED),
    model("mock", "mock-text", "text", MOCK),
    model("mock", "mock-image", "image", MOCK),
    model("mock", "mock-video", "video", MOCK, max_reference_images=3, supports_first_frame=True,
          clip_seconds=(4, 6, 8)),
    model("mock", "mock-speech", "speech", MOCK),
    model("mock", "mock-music", "music", MOCK),
    model("mock", "mock-lipsync", "lipsync", MOCK),
]
PLATFORMS = sorted({row["platform"] for row in MODELS})


def upgrade() -> None:
    op.bulk_insert(platforms, [{"name": name} for name in PLATFORMS])
    op.bulk_insert(models, MODELS)


def downgrade() -> None:
    for row in MODELS:
        op.execute(models.delete().where(models.c.platform == row["platform"], models.c.id == row["id"]))
    op.execute(platforms.delete().where(platforms.c.name.in_(PLATFORMS)))
