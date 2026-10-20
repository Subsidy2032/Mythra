"""project sounds

- tracks.kind: a project's track is music, a sound effect or ambience, so scenes can reuse effects and ambience
  as well as music. Existing tracks are music.
- tracks.owner_kind / owner_id: the character, location or prop a track belongs to, or neither for the project's.
- models.supports_audio_reference: a music model can make a variation on a track. Mock's music model can.
- Scripts can use effect and ambience tracks (`sounds[].track`, `ambience.track`) and ask for music that's a
  variation on a track (`music.variation_of`).

Downgrading takes those fields out of saved scripts, since the older code rejects them, and deletes effect and
ambience tracks. Their files are left for the orphaned media cleanup.

Revision ID: 9b495301113f
Revises: 46487366e96c
Create Date: 2026-10-20 18:41:38.971705
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '9b495301113f'
down_revision: str | None = '46487366e96c'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

models = sa.table(
    "models",
    sa.column("platform", sa.String),
    sa.column("id", sa.Text),
    sa.column("supports_audio_reference", sa.Boolean),
)


def upgrade() -> None:
    op.add_column('tracks', sa.Column('kind', sa.String(length=16), server_default='music', nullable=False))
    op.add_column('tracks', sa.Column('owner_kind', sa.String(length=16), nullable=True))
    op.add_column('tracks', sa.Column('owner_id', sa.String(length=64), nullable=True))
    op.create_check_constraint(op.f('ck_tracks_kind'), 'tracks', "kind IN ('music', 'effect', 'ambience')")
    op.create_check_constraint(op.f('ck_tracks_whole_owner'), 'tracks', "(owner_kind IS NULL) = (owner_id IS NULL)")
    op.add_column(
        'models', sa.Column('supports_audio_reference', sa.Boolean(), server_default=sa.false(), nullable=False)
    )
    op.execute(
        models.update().where(models.c.platform == "mock", models.c.id == "mock-music")
        .values(supports_audio_reference=True)
    )


def downgrade() -> None:
    op.execute("""
        UPDATE takes SET content = jsonb_set(content, '{music}', (content -> 'music') - 'variation_of')
        WHERE jsonb_typeof(content -> 'music') = 'object'
    """)
    op.execute("""
        UPDATE takes SET content = jsonb_set(content, '{ambience}', (content -> 'ambience') - 'track')
        WHERE jsonb_typeof(content -> 'ambience') = 'object'
    """)
    op.execute("""
        UPDATE takes SET content = content || jsonb_build_object('shots', (
            SELECT coalesce(jsonb_agg(
                CASE WHEN jsonb_typeof(shot -> 'sounds') = 'array' THEN shot || jsonb_build_object('sounds', (
                    SELECT coalesce(jsonb_agg(sound - 'track' ORDER BY number), '[]'::jsonb)
                    FROM jsonb_array_elements(shot -> 'sounds') WITH ORDINALITY AS sounds(sound, number)
                )) ELSE shot END
                ORDER BY position
            ), '[]'::jsonb)
            FROM jsonb_array_elements(content -> 'shots') WITH ORDINALITY AS shots(shot, position)
        ))
        WHERE jsonb_typeof(content -> 'shots') = 'array'
    """)
    op.execute("DELETE FROM tracks WHERE kind <> 'music'")
    op.drop_column('models', 'supports_audio_reference')
    op.drop_constraint(op.f('ck_tracks_whole_owner'), 'tracks', type_='check')
    op.drop_constraint(op.f('ck_tracks_kind'), 'tracks', type_='check')
    op.drop_column('tracks', 'owner_id')
    op.drop_column('tracks', 'owner_kind')
    op.drop_column('tracks', 'kind')
