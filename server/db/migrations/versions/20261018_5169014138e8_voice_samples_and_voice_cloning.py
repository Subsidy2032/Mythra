"""voice samples and voice cloning

- models.supports_voice_cloning: a speech model can make a new voice from a recording. Mock's can.
- characters.voice_sample, projects.narrator_voice_sample: the recording a speaker's voice was cloned from (its file
  in the media folder, its length, and who confirmed the speaker's consent, and when), or null.

Downgrading leaves the recordings' files for the orphaned media cleanup.

Revision ID: 5169014138e8
Revises: 5b0e7d2c9a41
Create Date: 2026-10-18 21:08:06.289283
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '5169014138e8'
down_revision: str | None = '5b0e7d2c9a41'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

models = sa.table("models", sa.column("platform", sa.String), sa.column("id", sa.Text),
                  sa.column("supports_voice_cloning", sa.Boolean))


def upgrade() -> None:
    op.add_column('models', sa.Column('supports_voice_cloning', sa.Boolean(), server_default=sa.false(),
                                      nullable=False))
    op.add_column('characters', sa.Column('voice_sample', postgresql.JSONB(none_as_null=True), nullable=True))
    op.add_column('projects', sa.Column('narrator_voice_sample', postgresql.JSONB(none_as_null=True), nullable=True))
    op.execute(models.update().where(models.c.platform == "mock", models.c.id == "mock-speech")
               .values(supports_voice_cloning=True))


def downgrade() -> None:
    op.drop_column('projects', 'narrator_voice_sample')
    op.drop_column('characters', 'voice_sample')
    op.drop_column('models', 'supports_voice_cloning')
