"""Database tables: project state, the job queue and users. Media files stay on disk; takes hold their keys.

Changing a table here needs a matching Alembic migration (server/db/migrations); a test checks they agree.
"""

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Fixed constraint names, so migrations stay stable.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}

Id = String(64)


def _one_of(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(value) for value in values)})"


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class PlatformRow(Base):
    """An AI platform. Models only run when a client is registered for the platform's name."""

    __tablename__ = "platforms"

    name: Mapped[str] = mapped_column(Id, primary_key=True)
    # Voice for speakers without one set on this platform; NULL means a voice must be set.
    default_voice: Mapped[str | None] = mapped_column(Text)


class ModelTypeRow(Base):
    """A valid model type. Must match ModelType in server/constants/ai_platforms.py; a test checks they agree."""

    __tablename__ = "model_types"

    name: Mapped[str] = mapped_column(String(16), primary_key=True)


class ModelRow(Base):
    """A model in the catalog. Retire models instead of deleting them; projects may still refer to them."""

    __tablename__ = "models"
    __table_args__ = (
        # One default per type, and never a retired one: new projects use it.
        Index("uq_models_default_per_type", "type", unique=True, postgresql_where=text("is_default")),
        CheckConstraint("NOT (is_default AND retired)", name="default_not_retired"),
    )

    platform: Mapped[str] = mapped_column(Id, ForeignKey("platforms.name", ondelete="RESTRICT"), primary_key=True)
    id: Mapped[str] = mapped_column(Text, primary_key=True)
    type: Mapped[str] = mapped_column(String(16), ForeignKey("model_types.name", ondelete="RESTRICT"))
    # What the model can do, as its client declares it (Model.capabilities()), synced by server/catalog_sync.py.
    capabilities: Mapped[dict] = mapped_column(JSONB, server_default="{}")
    retired: Mapped[bool] = mapped_column(Boolean)
    is_default: Mapped[bool] = mapped_column(Boolean, server_default=false())
    notes: Mapped[str] = mapped_column(Text)


class ProjectRow(Base):
    __tablename__ = "projects"

    id: Mapped[str] = mapped_column(Id, primary_key=True)
    title: Mapped[str] = mapped_column(Text)
    premise: Mapped[str] = mapped_column(Text)
    style: Mapped[str] = mapped_column(Text)
    # An AspectRatio (server/production/models.py), which is no longer than this.
    aspect_ratio: Mapped[str] = mapped_column(String(16))
    # A LoudnessTarget (server/production/models.py).
    loudness: Mapped[str] = mapped_column(String(16), server_default="web")
    # Its workflow's ID (server/workflows/), and the option it picked for each of the workflow's choices.
    workflow: Mapped[str] = mapped_column(String(64), server_default="film")
    workflow_choices: Mapped[dict] = mapped_column(JSONB, server_default="{}")
    narrator_voices: Mapped[dict] = mapped_column(JSONB)
    # A VoiceSample (server/production/models.py), or null.
    narrator_voice_sample: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    # The seed of every output made by a model of a type, by type; a type left out gets a new seed each run.
    seeds: Mapped[dict] = mapped_column(JSONB, server_default="{}")
    # What every script must keep to, in order (Project.rules).
    rules: Mapped[list] = mapped_column(JSONB, server_default="[]")
    version: Mapped[int] = mapped_column(Integer)
    # The highest number of a scene of it that was deleted for good, 0 for none, so that no scene is ever given one's
    # number again (ProjectStore.next_scene_number). Only that deletion writes it (server/production/trash.py): saving
    # the project leaves it as it is.
    last_deleted_scene: Mapped[int] = mapped_column(Integer, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Who created it; NULL for projects made before owners were recorded. A guest sees only their own (docs/demo.md).
    owner_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"), index=True)
    # When a project in the trash is deleted for good (server/production/trash.py); NULL for one that's there, which is
    # never deleted for good.
    trashed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DeletedProjectRow(Base):
    """The ID of a project that was deleted for good, which no project is given again (ProjectStore.project_title): a
    page left open, or its files as they're being deleted, can still name it. A demo's guests' aren't kept."""

    __tablename__ = "deleted_projects"

    id: Mapped[str] = mapped_column(Id, primary_key=True)


class CharacterRow(Base):
    __tablename__ = "characters"

    project_id: Mapped[str] = mapped_column(Id, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    id: Mapped[str] = mapped_column(Id, primary_key=True)
    position: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    voices: Mapped[dict] = mapped_column(JSONB)
    # A VoiceSample (server/production/models.py), or null.
    voice_sample: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    # ExtraImages (server/production/models.py): reference images besides the main one.
    extra_images: Mapped[list] = mapped_column(JSONB, server_default="[]")
    # The seed of the entry's reference images, or null for the project's image seed.
    seed: Mapped[int | None] = mapped_column(Integer)


class LocationRow(Base):
    __tablename__ = "locations"

    project_id: Mapped[str] = mapped_column(Id, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    id: Mapped[str] = mapped_column(Id, primary_key=True)
    position: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    extra_images: Mapped[list] = mapped_column(JSONB, server_default="[]")
    seed: Mapped[int | None] = mapped_column(Integer)


class PropRow(Base):
    __tablename__ = "props"

    project_id: Mapped[str] = mapped_column(Id, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    id: Mapped[str] = mapped_column(Id, primary_key=True)
    position: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    must_match: Mapped[bool] = mapped_column(Boolean, server_default=false())
    extra_images: Mapped[list] = mapped_column(JSONB, server_default="[]")
    seed: Mapped[int | None] = mapped_column(Integer)


class DocumentRow(Base):
    __tablename__ = "documents"

    project_id: Mapped[str] = mapped_column(Id, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    id: Mapped[str] = mapped_column(Id, primary_key=True)
    position: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)


TRACK_KINDS = ("music", "effect", "ambience")


class TrackRow(Base):
    """A project's own music, sound effect or ambience; its file is in the media folder, like takes'."""

    __tablename__ = "tracks"
    __table_args__ = (
        CheckConstraint(_one_of("kind", TRACK_KINDS), name="kind"),
        CheckConstraint("(owner_kind IS NULL) = (owner_id IS NULL)", name="whole_owner"),
    )

    project_id: Mapped[str] = mapped_column(Id, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    id: Mapped[str] = mapped_column(Id, primary_key=True)
    position: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(16), server_default="music")
    # The character, location or prop it belongs to; both NULL for a track of the whole project.
    owner_kind: Mapped[str | None] = mapped_column(String(16))
    owner_id: Mapped[str | None] = mapped_column(Id)
    media_key: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64))
    duration_seconds: Mapped[float] = mapped_column(Float)


class GraphicRow(Base):
    """A project's own image (a logo, an end card) drawn over scenes when they're put together; its file is in the
    media folder, like tracks'."""

    __tablename__ = "graphics"

    project_id: Mapped[str] = mapped_column(Id, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    id: Mapped[str] = mapped_column(Id, primary_key=True)
    position: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(Text)
    media_key: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64))
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)


class ModelChoiceRow(Base):
    __tablename__ = "model_choices"
    __table_args__ = (
        ForeignKeyConstraint(
            ["platform", "model_id"],
            ["models.platform", "models.id"],
            ondelete="RESTRICT",
            name="fk_model_choices_model",
        ),
    )

    project_id: Mapped[str] = mapped_column(Id, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    step: Mapped[str] = mapped_column(Id, primary_key=True)
    platform: Mapped[str] = mapped_column(Id)
    model_id: Mapped[str] = mapped_column(Text)


class SceneRow(Base):
    __tablename__ = "scenes"

    project_id: Mapped[str] = mapped_column(Id, ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    number: Mapped[int] = mapped_column(Integer, primary_key=True)
    direction: Mapped[str | None] = mapped_column(Text)
    target_seconds: Mapped[int | None] = mapped_column(Integer)
    # An Editing (server/production/models.py); empty for its defaults.
    editing: Mapped[dict] = mapped_column(JSONB, server_default="{}")
    next_shot_number: Mapped[int] = mapped_column(Integer)
    next_effect_number: Mapped[int] = mapped_column(Integer, server_default="1")
    version: Mapped[int] = mapped_column(Integer)
    # Where it comes in the story: where it's added, or was moved since (_put_after in server/production/store.py).
    # Saving the scene leaves it as it is, and the scene's number stays, with its outputs and files. It isn't the place
    # people number the scene by, since the trash's scenes have theirs too, and those deleted for good leave gaps.
    position: Mapped[int] = mapped_column(Integer)
    # When a scene in the project's trash is deleted for good (server/production/trash.py); NULL for one in its project,
    # which is never deleted for good.
    trashed_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SlotRow(Base):
    """Every take of one output. Scene and shot outputs have a scene_number; bible assets and the project's own outputs
    (the whole film, with no asset either) don't."""

    __tablename__ = "slots"
    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "scene_number",
            "step",
            "shot",
            "effect",
            "asset_kind",
            "asset_id",
            "asset_image",
            name="uq_slots_target",
            postgresql_nulls_not_distinct=True,
        ),
        ForeignKeyConstraint(
            ["project_id", "scene_number"],
            ["scenes.project_id", "scenes.number"],
            ondelete="CASCADE",
            name="fk_slots_scene",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(Id, ForeignKey("projects.id", ondelete="CASCADE"))
    scene_number: Mapped[int | None] = mapped_column(Integer)
    step: Mapped[str] = mapped_column(Id)
    shot: Mapped[str | None] = mapped_column(Id)
    # A sound effect within the shot, for outputs made per effect.
    effect: Mapped[str | None] = mapped_column(Id)
    # A bible asset; or with a scene_number, the place of the scene that the output is of ('location' and its ID), such
    # as its staging there.
    asset_kind: Mapped[str | None] = mapped_column(String(16))
    asset_id: Mapped[str | None] = mapped_column(Id)
    # One of the asset's extra images; NULL for its main image.
    asset_image: Mapped[str | None] = mapped_column(Id)
    selected: Mapped[int | None] = mapped_column(Integer)
    skipped_hash: Mapped[str | None] = mapped_column(String(64))
    # The take that was in use when it was last skipped.
    selected_before_skip: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(Text)
    # A seed every run uses (a pinned seed), or null for a new one each run.
    seed: Mapped[int | None] = mapped_column(Integer)
    # What the user set on the output for its model, read with its step's SETTINGS (such as lip sync's
    # {"speaker": {"x", "y", "keyframe"}}); empty until something is set.
    settings: Mapped[dict] = mapped_column(JSONB, server_default="{}")


class TakeRow(Base):
    """One generated, edited or uploaded version of an output: a media file on disk, or JSON content."""

    __tablename__ = "takes"
    __table_args__ = (CheckConstraint("(media_key IS NULL) <> (content IS NULL)", name="one_payload"),)

    slot_id: Mapped[int] = mapped_column(Integer, ForeignKey("slots.id", ondelete="CASCADE"), primary_key=True)
    number: Mapped[int] = mapped_column(Integer, primary_key=True)
    media_key: Mapped[str | None] = mapped_column(Text)
    content: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    content_hash: Mapped[str] = mapped_column(String(64))
    input_hash: Mapped[str] = mapped_column(String(64))
    prompt: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(16))
    duration_seconds: Mapped[float | None] = mapped_column(Float)
    seed: Mapped[int | None] = mapped_column(Integer)
    # The model that made it ("platform/id"); NULL for a take no model made, and for takes made before it was recorded.
    model: Mapped[str | None] = mapped_column(Text)
    # The takes of other outputs the model was given ([{"output", "take"}]), and what it left out ([{"output",
    # "reason"}]); inputs is NULL for takes made before they were recorded, or not by running the step.
    inputs: Mapped[list | None] = mapped_column(JSONB(none_as_null=True))
    left_out: Mapped[list] = mapped_column(JSONB, server_default="[]")
    # What it counts as made from (a Basis in server/production/models.py), for a take of a step that looks back at it
    # (Step.LOOKS_BACK); NULL for the others, and for takes made before it was recorded.
    based_on: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


JOB_KINDS = ("run", "redo", "run_all", "generate_asset", "change_take", "make_film")
JOB_STATUSES = ("queued", "running", "succeeded", "failed", "cancelled")


class JobRow(Base):
    """A run queued for a worker. Its targets run as generations (GenerationRow), alongside other jobs' too."""

    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(_one_of("kind", JOB_KINDS), name="kind"),
        CheckConstraint(_one_of("status", JOB_STATUSES), name="status"),
        Index("ix_jobs_project_status", "project_id", "status"),
        ForeignKeyConstraint(
            ["project_id", "scene_number"],
            ["scenes.project_id", "scenes.number"],
            ondelete="CASCADE",
            name="fk_jobs_scene",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    project_id: Mapped[str] = mapped_column(Id, ForeignKey("projects.id", ondelete="CASCADE"))
    # NULL for bible asset jobs and the whole film's.
    scene_number: Mapped[int | None] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(16))
    step: Mapped[str | None] = mapped_column(Id)
    shot: Mapped[str | None] = mapped_column(Id)
    effect: Mapped[str | None] = mapped_column(Id)
    # As in SlotRow; for a step's run or redo in a scene, NULL is for every place of it.
    asset_kind: Mapped[str | None] = mapped_column(String(16))
    asset_id: Mapped[str | None] = mapped_column(Id)
    # One of the asset's extra images; NULL for its main image.
    asset_image: Mapped[str | None] = mapped_column(Id)
    # What a job of its kind is given besides its target, by the name of its field on Job (server/production/jobs.py),
    # such as a change_take job's take, change and references: a new one is a field there, not a column here.
    params: Mapped[dict] = mapped_column(JSONB, server_default="{}")
    # Who queued it; its generations' calls are charged to them (server/costs/).
    user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    status: Mapped[str] = mapped_column(String(16), server_default="queued")
    cancel_requested: Mapped[bool] = mapped_column(Boolean, server_default=false())
    # Targets finished so far, as Target fields.
    progress: Mapped[list] = mapped_column(JSONB, server_default="[]")
    # What a running job waits to start and why, the same way with a "reason"; empty while it waits for nothing.
    waiting: Mapped[list] = mapped_column(JSONB, server_default="[]")
    error: Mapped[str | None] = mapped_column(Text)
    # A failed job's error in parts, where it's one output's: the output as Target fields, with the "reason" alone, how
    # many "more" failed and whether the "rest_made" (Job.failure); NULL otherwise.
    failure: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    worker: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Updated while a worker runs the job; a stale heartbeat means the worker stopped.
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GenerationRow(Base):
    """A target a running job is generating now. The rows say what may start next: one generation per output, as many
    per model as its limit allows (server/model_limits.toml), and nothing else in a project beside an exclusive one."""

    __tablename__ = "generations"
    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "scene_number",
            "step",
            "shot",
            "effect",
            "asset_kind",
            "asset_id",
            "asset_image",
            name="uq_generations_target",
            postgresql_nulls_not_distinct=True,
        ),
        Index("ix_generations_limit_key", "limit_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[int] = mapped_column(Integer, ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[str] = mapped_column(Id, ForeignKey("projects.id", ondelete="CASCADE"))
    # The target, as in SlotRow.
    scene_number: Mapped[int | None] = mapped_column(Integer)
    step: Mapped[str] = mapped_column(Id)
    shot: Mapped[str | None] = mapped_column(Id)
    effect: Mapped[str | None] = mapped_column(Id)
    asset_kind: Mapped[str | None] = mapped_column(String(16))
    asset_id: Mapped[str | None] = mapped_column(Id)
    asset_image: Mapped[str | None] = mapped_column(Id)
    # What it counts against: its model's group or name (server/production/limits.py); NULL for a run that
    # calls no model.
    limit_key: Mapped[str | None] = mapped_column(Text)
    # Whether its step changes more of the project than its output, so nothing else in the project runs beside it.
    exclusive: Mapped[bool] = mapped_column(Boolean)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LimitUseRow(Base):
    """A generation started under a limit with a limit per minute or day, which counts it for as long as the day lasts
    (server/model_limits.toml). Kept after the generation ends, and deleted once it's a day old."""

    __tablename__ = "limit_uses"
    __table_args__ = (Index("ix_limit_uses_limit_key_used_at", "limit_key", "used_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    limit_key: Mapped[str] = mapped_column(Text)
    used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UserRow(Base):
    """Someone who can log in to the client. The first one, "mythra", is created when the API starts; a public demo
    creates guests, who expire."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)
    # scrypt parameters, salt and hash (see server/auth/users.py).
    password_hash: Mapped[str] = mapped_column(Text)
    # Set for generated passwords: the user has to choose a new one before doing anything else.
    must_change_password: Mapped[bool] = mapped_column(Boolean, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Set for a guest of a public demo: when they're deleted with everything they made (docs/demo.md). NULL for every
    # other user.
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)


class SessionRow(Base):
    """A login. Only the token's hash is stored, so a leaked table can't be used to log in."""

    __tablename__ = "sessions"
    __table_args__ = (Index("ix_sessions_user_id", "user_id"),)

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


CHARGE_KINDS = ("take", "change", "suggestion", "voice_sample")


class ChargeRow(Base):
    """One call of a model: what it used and what it cost (server/costs/ledger.py). Kept when what it paid for is
    deleted, so spending and how a user works outlive scenes and projects."""

    __tablename__ = "charges"
    __table_args__ = (
        CheckConstraint(_one_of("kind", CHARGE_KINDS), name="kind"),
        Index("ix_charges_user_id_step", "user_id", "step"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # Who the call was for; NULL when no one asked through the API (or the user was deleted).
    user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    # The project it was for; set to NULL when the project is deleted for good.
    project_id: Mapped[str | None] = mapped_column(Id, ForeignKey("projects.id", ondelete="SET NULL"), index=True)
    # The output (slot) it was made for. Deliberately not a foreign key, so the row outlives the slot; slot IDs aren't
    # reused. NULL for suggestions and voice samples.
    slot_id: Mapped[int | None] = mapped_column(Integer, index=True)
    step: Mapped[str | None] = mapped_column(Id)
    # The take it made; NULL when the call failed, its take was lost, or it made none (a suggestion).
    take: Mapped[int | None] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(16))
    # "platform/id".
    model: Mapped[str] = mapped_column(Text)
    # Meters by name, in the provider's units ({"seconds": 5}).
    usage: Mapped[dict] = mapped_column(JSONB, server_default="{}")
    # In server/costs/prices.py's CURRENCY, at the prices when it was made; NULL when they didn't say.
    cost: Mapped[Decimal | None] = mapped_column(Numeric)
    succeeded: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ApiKeyRow(Base):
    """A provider's API key, as set on the settings page (server/deployment/keys.py): encrypted with the deployment's
    secret key file, which stays outside the database."""

    __tablename__ = "api_keys"

    # The platform whose clients use it. Not a foreign key: only platforms whose clients take a key are set.
    platform: Mapped[str] = mapped_column(Id, primary_key=True)
    # The key, encrypted (a Fernet token).
    ciphertext: Mapped[str] = mapped_column(Text)
    # Its last few characters, for the page to show which key it is; NULL for a key too short to show any of.
    hint: Mapped[str | None] = mapped_column(String(8))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Who set it; NULL when that user is gone.
    updated_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))


SETTING_KINDS = ("platform_price", "model_price", "limit")


class DeploymentSettingRow(Base):
    """A price or a limit this deployment set on the settings page, over the tracked file's (server/model_prices.toml,
    server/model_limits.toml); see server/deployment/settings.py. Only what was changed is here."""

    __tablename__ = "deployment_settings"
    __table_args__ = (CheckConstraint(_one_of("kind", SETTING_KINDS), name="kind"),)

    kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    # A platform, a model ("platform/id"), or a limits group.
    name: Mapped[str] = mapped_column(Text, primary_key=True)
    # As the file would give it: a platform's whole entry, a model's rates by billing, a limit's fields.
    value: Mapped[dict] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # Who set it; NULL when that user is gone.
    updated_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id", ondelete="SET NULL"))


class SettingsVersionRow(Base):
    """How many times the deployment's settings have changed: one row, counted up with every change, so each process
    knows to read them again without reading them all every time."""

    __tablename__ = "settings_version"
    __table_args__ = (CheckConstraint("id = 1", name="one_row"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    version: Mapped[int] = mapped_column(Integer, server_default=text("0"))
