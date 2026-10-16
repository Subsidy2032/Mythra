"""link model choices to the catalog

Projects can then only choose models that exist, and a model in use can't be deleted (retire it instead).
Runs after the seed, so choices saved before the catalog existed already point to real models.

Revision ID: e557635d8767
Revises: a2c7c1e9f76b
Create Date: 2026-10-16 10:34:56.889034
"""

from collections.abc import Sequence

from alembic import op

revision: str = 'e557635d8767'
down_revision: str | None = 'a2c7c1e9f76b'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_foreign_key(
        'fk_model_choices_model',
        'model_choices',
        'models',
        ['platform', 'model_id'],
        ['platform', 'id'],
        ondelete='RESTRICT',
    )


def downgrade() -> None:
    op.drop_constraint('fk_model_choices_model', 'model_choices', type_='foreignkey')
