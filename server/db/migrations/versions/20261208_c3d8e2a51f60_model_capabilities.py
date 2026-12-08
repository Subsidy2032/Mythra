"""model capabilities

- models.capabilities: what a model can do, as one JSON object by capability, in place of a column for each, so a new
  capability needs no migration (the clients declare them; server/catalog_sync.py syncs them after the migrations).

Revision ID: c3d8e2a51f60
Revises: 8e4f1a6c2b57
Create Date: 2026-12-08 16:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'c3d8e2a51f60'
down_revision: str | None = '8e4f1a6c2b57'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Each column the capabilities replace: its type, the SQL that reads it back from the JSON object, and its default.
COLUMNS = {
    'max_reference_images': (sa.Integer(), "(capabilities->>'max_reference_images')::integer", '0'),
    'supports_first_frame': (sa.Boolean(), "(capabilities->>'supports_first_frame')::boolean", 'false'),
    'supports_references_with_first_frame': (
        sa.Boolean(), "(capabilities->>'supports_references_with_first_frame')::boolean", 'false',
    ),
    'supports_last_frame': (sa.Boolean(), "(capabilities->>'supports_last_frame')::boolean", 'false'),
    'clip_seconds': (
        postgresql.ARRAY(sa.Integer()),
        "ARRAY(SELECT jsonb_array_elements_text(capabilities->'clip_seconds')::integer)",
        "'{}'",
    ),
    'max_change_seconds': (sa.Integer(), "(capabilities->>'max_change_seconds')::integer", '0'),
    'aspect_ratios': (
        postgresql.ARRAY(sa.Text()), "ARRAY(SELECT jsonb_array_elements_text(capabilities->'aspect_ratios'))", "'{}'",
    ),
    'max_seconds': (sa.Integer(), "(capabilities->>'max_seconds')::integer", '0'),
    'supports_voice_cloning': (sa.Boolean(), "(capabilities->>'supports_voice_cloning')::boolean", 'false'),
    'supports_seed': (sa.Boolean(), "(capabilities->>'supports_seed')::boolean", 'false'),
    'supports_audio_reference': (sa.Boolean(), "(capabilities->>'supports_audio_reference')::boolean", 'false'),
    'supports_sound': (sa.Boolean(), "(capabilities->>'supports_sound')::boolean", 'false'),
    'max_voices': (sa.Integer(), "(capabilities->>'max_voices')::integer", '0'),
}
# The columns that had no default, but had to be given.
WITHOUT_DEFAULT = ('max_reference_images', 'supports_first_frame', 'clip_seconds')


def upgrade() -> None:
    op.add_column(
        'models',
        sa.Column('capabilities', postgresql.JSONB(astext_type=sa.Text()), server_default='{}', nullable=False),
    )
    pairs = ", ".join(f"'{name}', {name}" for name in COLUMNS)
    op.execute(f"UPDATE models SET capabilities = jsonb_build_object({pairs})")
    for name in COLUMNS:
        op.drop_column('models', name)


def downgrade() -> None:
    for name, (column_type, _, default) in COLUMNS.items():
        op.add_column('models', sa.Column(name, column_type, server_default=sa.text(default), nullable=False))
    assignments = ", ".join(
        f"{name} = COALESCE({read}, {default})" for name, (_, read, default) in COLUMNS.items()
    )
    op.execute(f"UPDATE models SET {assignments}")
    for name in WITHOUT_DEFAULT:
        op.alter_column('models', name, server_default=None)
    op.drop_column('models', 'capabilities')
