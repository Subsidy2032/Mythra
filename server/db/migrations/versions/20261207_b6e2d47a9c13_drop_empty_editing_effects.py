"""drop empty editing effects

- scenes.editing: edits_by_take (05a3a56f3fa9) moved each effect's edit from editing.effects into its shot's edit, but
  left an empty editing.effects where a scene had no shot or effect edits to move, and Editing refuses a scene that
  still has one. Any editing.effects left is empty, so it's dropped. Downgrading leaves it out, as Editing did by
  default before.

Revision ID: b6e2d47a9c13
Revises: 7c41e0b2d915
Create Date: 2026-12-07 13:00:00.000000
"""

from collections.abc import Sequence

from alembic import op

revision: str = 'b6e2d47a9c13'
down_revision: str | None = '7c41e0b2d915'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("UPDATE scenes SET editing = editing - 'effects' WHERE editing ? 'effects'")


def downgrade() -> None:
    pass
