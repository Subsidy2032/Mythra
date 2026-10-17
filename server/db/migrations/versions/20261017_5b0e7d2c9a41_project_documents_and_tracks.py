"""project documents and tracks

- `documents`: text the script step and suggestions follow, such as a brief or brand guidelines.
- `tracks`: a project's own music tracks, with their files in the media folder. A scene's script can pick
  one as its music, which the music step copies in as a take with source `track`.

Downgrading takes `music.track` out of saved scripts and makes `track` takes `uploaded`, since the older code
rejects both. Track files are left for the orphaned media cleanup.

Revision ID: 5b0e7d2c9a41
Revises: fc744244b5db
Create Date: 2026-10-17 19:52:10.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '5b0e7d2c9a41'
down_revision: str | None = 'fc744244b5db'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        'documents',
        sa.Column('project_id', sa.String(length=64), nullable=False),
        sa.Column('id', sa.String(length=64), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], name=op.f('fk_documents_project_id_projects'),
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('project_id', 'id', name=op.f('pk_documents')),
    )
    op.create_table(
        'tracks',
        sa.Column('project_id', sa.String(length=64), nullable=False),
        sa.Column('id', sa.String(length=64), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('description', sa.Text(), nullable=False),
        sa.Column('media_key', sa.Text(), nullable=False),
        sa.Column('content_hash', sa.String(length=64), nullable=False),
        sa.Column('duration_seconds', sa.Float(), nullable=False),
        sa.ForeignKeyConstraint(['project_id'], ['projects.id'], name=op.f('fk_tracks_project_id_projects'),
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('project_id', 'id', name=op.f('pk_tracks')),
    )


def downgrade() -> None:
    op.execute("""
        UPDATE takes SET content = jsonb_set(content, '{music}', (content -> 'music') - 'track')
        WHERE jsonb_typeof(content -> 'music') = 'object'
    """)
    op.execute("UPDATE takes SET source = 'uploaded' WHERE source = 'track'")
    op.drop_table('tracks')
    op.drop_table('documents')
