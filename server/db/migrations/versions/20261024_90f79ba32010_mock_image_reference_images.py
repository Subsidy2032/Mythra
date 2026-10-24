"""mock image reference images

Keyframes now get only as many reference images as their image model takes (max_reference_images), and mock-image
took none, so mock keyframes would lose theirs. It takes 4, one more than mock-video, so the two limits differ.

Revision ID: 90f79ba32010
Revises: c4e1a9b7d203
Create Date: 2026-10-24 16:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '90f79ba32010'
down_revision: str | None = 'c4e1a9b7d203'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

models = sa.table(
    "models",
    sa.column("platform", sa.String),
    sa.column("id", sa.Text),
    sa.column("max_reference_images", sa.Integer),
)


def _set(max_reference_images: int) -> None:
    op.execute(
        models.update()
        .where(models.c.platform == "mock", models.c.id == "mock-image")
        .values(max_reference_images=max_reference_images)
    )


def upgrade() -> None:
    _set(4)


def downgrade() -> None:
    _set(0)
