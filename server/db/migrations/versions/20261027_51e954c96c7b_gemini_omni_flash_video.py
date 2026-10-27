"""gemini omni flash video

Gemini Omni Flash for video, on the Google platform (server/clients/google_client/). Google shut down the Veo 3.1
preview models on 2026-10-22, so they're retired; projects that use them keep them until they choose another model,
but their runs fail. Mock stays the default.

Revision ID: 51e954c96c7b
Revises: 2c0221cc6951
Create Date: 2026-10-27 12:30:09.191504
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '51e954c96c7b'
down_revision: str | None = '2c0221cc6951'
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
    sa.column("aspect_ratios", postgresql.ARRAY(sa.Text)),
    sa.column("supports_seed", sa.Boolean),
    sa.column("retired", sa.Boolean),
    sa.column("notes", sa.Text),
)

NOTES = (
    "Verified against https://ai.google.dev/gemini-api/docs/omni, https://ai.google.dev/api/interactions-api and "
    "calls to the API on 2026-10-27. Makes 3 to 10 s at 24 fps, any length in between (4.5 s gave 4.50 s), in "
    "16:9 or 9:16. Takes a first frame and reference images: Google's guide shows 6, and a first frame with 12 was "
    "accepted. The same seed gave nearly the same clip. Always makes a soundtrack; the client asks for silence and "
    "drops it. About $0.10/s at 720p, no free tier."
)
VEO = ("veo-3.1-generate-preview", "veo-3.1-fast-generate-preview", "veo-3.1-lite-generate-preview")
VEO_NOTES = "Shut down by Google on 2026-10-22 (https://ai.google.dev/gemini-api/docs/deprecations)."
# The Veo models' notes before.
UNVERIFIED = "Unverified: from secondary sources, 2026-10-08. Capabilities not set yet."


def upgrade() -> None:
    op.bulk_insert(models, [{
        "platform": "google", "id": "gemini-omni-1.1-flash", "type": "video", "max_reference_images": 6,
        "supports_first_frame": True, "clip_seconds": list(range(3, 11)), "aspect_ratios": ["16:9", "9:16"],
        "supports_seed": True, "retired": False, "notes": NOTES,
    }])
    op.execute(models.update()
               .where(models.c.platform == "google", models.c.id.in_(VEO))
               .values(retired=True, notes=VEO_NOTES))


def downgrade() -> None:
    op.execute(models.update()
               .where(models.c.platform == "google", models.c.id.in_(VEO))
               .values(retired=False, notes=UNVERIFIED))
    op.execute(models.delete().where(models.c.platform == "google", models.c.id == "gemini-omni-1.1-flash"))
