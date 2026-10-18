"""seeds

- models.supports_seed: the model takes a seed, which makes a result repeatable with the same request. Mock's
  models do: the same seed picks the same output.
- slots.seed: a seed every run of the output uses (pinned), or null for a new one each run.
- takes.seed: the seed a generated take was made with.

Revision ID: 87719e0c93aa
Revises: 5169014138e8
Create Date: 2026-10-18 22:04:51.118202
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '87719e0c93aa'
down_revision: str | None = '5169014138e8'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

models = sa.table("models", sa.column("platform", sa.String), sa.column("supports_seed", sa.Boolean))


def upgrade() -> None:
    op.add_column('models', sa.Column('supports_seed', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column('slots', sa.Column('seed', sa.Integer(), nullable=True))
    op.add_column('takes', sa.Column('seed', sa.Integer(), nullable=True))
    op.execute(models.update().where(models.c.platform == "mock").values(supports_seed=True))


def downgrade() -> None:
    op.drop_column('takes', 'seed')
    op.drop_column('slots', 'seed')
    op.drop_column('models', 'supports_seed')
