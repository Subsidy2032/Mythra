"""restrict models to known types

Adds the model_types lookup table, so a model with a misspelled type can't be stored. Its rows must
match ModelType in server/constants/ai_platforms.py: a new type needs that code and a migration adding
the row here. A test checks the two agree.

Revision ID: 8ac2efd2a55c
Revises: e557635d8767
Create Date: 2026-10-16 10:42:37.091496
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '8ac2efd2a55c'
down_revision: str | None = 'e557635d8767'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TYPES = ["text", "image", "video", "speech", "music", "lipsync"]


def upgrade() -> None:
    model_types = op.create_table(
        'model_types',
        sa.Column('name', sa.String(length=16), nullable=False),
        sa.PrimaryKeyConstraint('name', name=op.f('pk_model_types')),
    )
    # The types must exist before models can point to them.
    op.bulk_insert(model_types, [{"name": name} for name in TYPES])
    op.create_foreign_key(
        op.f('fk_models_type_model_types'), 'models', 'model_types', ['type'], ['name'], ondelete='RESTRICT'
    )


def downgrade() -> None:
    op.drop_constraint(op.f('fk_models_type_model_types'), 'models', type_='foreignkey')
    op.drop_table('model_types')
