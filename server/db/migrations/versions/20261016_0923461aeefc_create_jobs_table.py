"""create jobs table

Runs queued for workers; a project's jobs run one at a time, in the order they were queued.

Revision ID: 0923461aeefc
Revises: d1ef63c7c01c
Create Date: 2026-10-16 12:11:46.118370
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0923461aeefc'
down_revision: str | None = 'd1ef63c7c01c'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('jobs',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('project_id', sa.String(length=64), nullable=False),
    sa.Column('scene_number', sa.Integer(), nullable=True),
    sa.Column('kind', sa.String(length=16), nullable=False),
    sa.Column('step', sa.String(length=64), nullable=True),
    sa.Column('shot', sa.String(length=64), nullable=True),
    sa.Column('effect', sa.String(length=64), nullable=True),
    sa.Column('asset_kind', sa.String(length=16), nullable=True),
    sa.Column('asset_id', sa.String(length=64), nullable=True),
    sa.Column('status', sa.String(length=16), server_default='queued', nullable=False),
    sa.Column('cancel_requested', sa.Boolean(), server_default=sa.text('false'), nullable=False),
    sa.Column('progress', postgresql.JSONB(astext_type=sa.Text()), server_default='[]', nullable=False),
    sa.Column('error', sa.Text(), nullable=True),
    sa.Column('worker', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('heartbeat_at', sa.DateTime(timezone=True), nullable=True),
    sa.CheckConstraint("kind IN ('run', 'redo', 'run_all', 'generate_asset')", name=op.f('ck_jobs_kind')),
    sa.CheckConstraint("status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')", name=op.f('ck_jobs_status')),
    sa.ForeignKeyConstraint(['project_id', 'scene_number'], ['scenes.project_id', 'scenes.number'], name='fk_jobs_scene', ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], name=op.f('fk_jobs_project_id_projects'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_jobs'))
    )
    op.create_index('ix_jobs_project_status', 'jobs', ['project_id', 'status'], unique=False)
    op.create_index('uq_jobs_running_per_project', 'jobs', ['project_id'], unique=True, postgresql_where=sa.text("status = 'running'"))


def downgrade() -> None:
    op.drop_index('uq_jobs_running_per_project', table_name='jobs', postgresql_where=sa.text("status = 'running'"))
    op.drop_index('ix_jobs_project_status', table_name='jobs')
    op.drop_table('jobs')
