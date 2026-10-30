"""concurrent generations

A project's jobs no longer run one at a time; their targets run as generations, as many at once as their models'
limits allow.

- generations: one row per target being generated now, which decides what may start next.
- jobs: the unique running job per project goes, and so does jobs.current: a job's generations are what it's working
  on.

Revision ID: b87cc97e8a27
Revises: 7d93b4bd971a
Create Date: 2026-10-30 12:06:33.024842
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'b87cc97e8a27'
down_revision: str | None = '7d93b4bd971a'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('generations',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('job_id', sa.Integer(), nullable=False),
    sa.Column('project_id', sa.String(length=64), nullable=False),
    sa.Column('scene_number', sa.Integer(), nullable=True),
    sa.Column('step', sa.String(length=64), nullable=False),
    sa.Column('shot', sa.String(length=64), nullable=True),
    sa.Column('effect', sa.String(length=64), nullable=True),
    sa.Column('asset_kind', sa.String(length=16), nullable=True),
    sa.Column('asset_id', sa.String(length=64), nullable=True),
    sa.Column('asset_image', sa.String(length=64), nullable=True),
    sa.Column('limit_key', sa.Text(), nullable=True),
    sa.Column('exclusive', sa.Boolean(), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['job_id'], ['jobs.id'], name=op.f('fk_generations_job_id_jobs'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], name=op.f('fk_generations_project_id_projects'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_generations')),
    sa.UniqueConstraint('project_id', 'scene_number', 'step', 'shot', 'effect', 'asset_kind', 'asset_id', 'asset_image', name='uq_generations_target', postgresql_nulls_not_distinct=True)
    )
    op.create_index(op.f('ix_generations_job_id'), 'generations', ['job_id'], unique=False)
    op.create_index('ix_generations_limit_key', 'generations', ['limit_key'], unique=False)
    op.drop_index(op.f('uq_jobs_running_per_project'), table_name='jobs', postgresql_where="((status)::text = 'running'::text)")
    op.drop_column('jobs', 'current')


def downgrade() -> None:
    op.add_column('jobs', sa.Column('current', postgresql.JSONB(astext_type=sa.Text()), autoincrement=False, nullable=True))
    op.create_index(op.f('uq_jobs_running_per_project'), 'jobs', ['project_id'], unique=True, postgresql_where="((status)::text = 'running'::text)")
    op.drop_index('ix_generations_limit_key', table_name='generations')
    op.drop_index(op.f('ix_generations_job_id'), table_name='generations')
    op.drop_table('generations')
