"""charges

- charges: one row per call of a model, with what it used and what it cost, for the costs of takes, shots, scenes and
  projects, and how many takes a user usually makes. Starts empty: takes made before it have no recorded cost.
- jobs.user_id: who queued a job, whose its calls are.

Revision ID: c0575e9d1a3b
Revises: 5d1c0b7e9a42
Create Date: 2026-11-20 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'c0575e9d1a3b'
down_revision: str | None = '5d1c0b7e9a42'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('charges',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=True),
    sa.Column('project_id', sa.String(length=64), nullable=True),
    sa.Column('slot_id', sa.Integer(), nullable=True),
    sa.Column('step', sa.String(length=64), nullable=True),
    sa.Column('take', sa.Integer(), nullable=True),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('model', sa.Text(), nullable=False),
    sa.Column('usage', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
    sa.Column('cost', sa.Numeric(), nullable=True),
    sa.Column('succeeded', sa.Boolean(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("kind IN ('take', 'change', 'suggestion', 'voice_sample')", name=op.f('ck_charges_kind')),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], name=op.f('fk_charges_project_id_projects'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_charges_user_id_users'), ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_charges'))
    )
    op.create_index(op.f('ix_charges_project_id'), 'charges', ['project_id'], unique=False)
    op.create_index(op.f('ix_charges_slot_id'), 'charges', ['slot_id'], unique=False)
    op.create_index('ix_charges_user_id_step', 'charges', ['user_id', 'step'], unique=False)
    op.add_column('jobs', sa.Column('user_id', sa.Integer(), nullable=True))
    op.create_foreign_key(op.f('fk_jobs_user_id_users'), 'jobs', 'users', ['user_id'], ['id'], ondelete='SET NULL')


def downgrade() -> None:
    op.drop_constraint(op.f('fk_jobs_user_id_users'), 'jobs', type_='foreignkey')
    op.drop_column('jobs', 'user_id')
    op.drop_index('ix_charges_user_id_step', table_name='charges')
    op.drop_index(op.f('ix_charges_slot_id'), table_name='charges')
    op.drop_index(op.f('ix_charges_project_id'), table_name='charges')
    op.drop_table('charges')
