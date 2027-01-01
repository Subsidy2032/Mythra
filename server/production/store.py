"""Saves project state in PostgreSQL and media files on disk.

Projects and scenes are saved whole, from the models the pipeline works on. Each carries a version:
saving a copy when someone else has saved since it was loaded raises ConcurrentEditError. A run saves just
the output it made (save_slot), so runs on different outputs of one scene don't conflict.

A deleted scene stays in its project's trash for a while (server/production/trash.py), its rows and files where they
were. All that's read and saved here is of the scenes in their projects, as if those in the trash weren't there, but
for these: orphaned_media, which counts their takes' files as recorded, next_scene_number, which counts their numbers
as taken, a scene that's moved or added (_put_after), which leaves them their places among the others, and every_scene
and save_slot, by which what's finished in them stays so for when they're restored (Pipeline._keep_finished).

A deleted project stays in a trash too, and is one that isn't there to whatever looks for a project: project_exists,
project_summaries, load_project, save_project, and project_row, which queuing a job goes by. Its scenes are read by the
project's ID alone, so whoever reads one looks for its project first (the API does on every route, see ProjectThere in
server/api/deps.py). What still sees it: orphaned_media, for its files; project_title, for its ID; project_ids and
project_owner, since a guest's projects go with them wherever they are; and save_slot, so that what a worker has paid
for is kept should it save it there.

Media files are written when a take is added, before the take's row exists. If the save that would
record them fails, they're deleted again. Takes that aren't saved yet have no created_at.
"""

import logging
import time
from collections.abc import Iterator, Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal, NamedTuple

from sqlalchemy import ColumnElement, and_, delete, func, select, true, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from server.catalog import Catalog, ModelNotFoundError
from server.config import get_settings
from server.constants.ai_platforms import Model, ModelType, Platform
from server.db.engine import make_engine, make_session_factory
from server.db.tables import (
    CharacterRow,
    DeletedProjectRow,
    DocumentRow,
    GenerationRow,
    GraphicRow,
    LocationRow,
    ModelChoiceRow,
    ModelRow,
    PlatformRow,
    ProjectRow,
    PropRow,
    SceneRow,
    SlotRow,
    TakeRow,
    TrackRow,
)
from server.logs import log_event
from server.production.media import MediaStore, content_hash, json_hash
from server.production.models import (
    Basis,
    Character,
    Document,
    Editing,
    Graphic,
    LeftOutInput,
    Location,
    ModelChoice,
    Project,
    Prop,
    Record,
    SceneState,
    Slot,
    Take,
    TakeInput,
    TakeSource,
    Track,
    VoiceSample,
    asset_kind,
    loudness_target,
)
from server.production.names import names
from server.production.target import Target

logger = logging.getLogger(__name__)

# How old an unrecorded media file must be before it counts as orphaned.
ORPHAN_MIN_AGE = timedelta(hours=1)
# Whether a scene's row is of one in its project, or in its project's trash.
IN_PROJECT, IN_TRASH = SceneRow.trashed_until.is_(None), SceneRow.trashed_until.is_not(None)
# Whether a project's row is of one that's there, or in the trash.
PROJECT_THERE, PROJECT_IN_TRASH = ProjectRow.trashed_until.is_(None), ProjectRow.trashed_until.is_not(None)
# Scenes in the order of the story, which the person can change (_put_after). A number says which scene it is, not where
# it comes; it only settles a tie, and no two scenes of a project have one place.
STORY_ORDER = (SceneRow.position, SceneRow.number)


class ProjectSummary(NamedTuple):
    """A project as a list of projects shows it: the columns of its row that say what it is."""

    id: str
    title: str
    premise: str
    aspect_ratio: str
    created_at: datetime
    # Its workflow's ID.
    workflow: str

class ProjectNotFoundError(LookupError):
    pass


class SceneNotFoundError(LookupError):
    pass


class ConcurrentEditError(Exception):
    """The project or scene was saved by someone else after this copy was loaded."""


class ProjectStore:
    def __init__(self, sessions: sessionmaker[Session], media: MediaStore) -> None:
        self.sessions = sessions
        self.media = media

    @classmethod
    def from_settings(cls) -> "ProjectStore":
        """The store for the database and media folder in the settings (.env)."""
        settings = get_settings()
        return cls(make_session_factory(make_engine(settings.database_url())), MediaStore(settings.mythra_media_dir))

    # Model catalog

    def load_catalog(self) -> Catalog:
        with self.sessions() as session:
            models = [_model(row) for row in session.scalars(select(ModelRow))]
            platforms = [
                Platform(name=row.name, default_voice=row.default_voice) for row in session.scalars(select(PlatformRow))
            ]
            return Catalog(models, platforms)

    # The catalog comes from the clients' MODELS (server/catalog_sync.py, docs/model-catalog.md). These change it
    # beside that: the default of each type is chosen on the settings page (PUT /settings/default-models/{type}); the
    # others are for tests.

    def add_platform(self, platform: Platform) -> None:
        with self.sessions.begin() as session:
            session.add(PlatformRow(name=platform.name, default_voice=platform.default_voice))
        log_event(logger, logging.INFO, "platform added", platform=platform.name)

    def add_model(self, model: Model) -> None:
        """Add a model to the catalog, and its platform (without a default voice) if it's new."""
        with self.sessions.begin() as session:
            if session.get(PlatformRow, model.platform) is None:
                session.add(PlatformRow(name=model.platform))
                session.flush()
            session.add(
                ModelRow(
                    platform=model.platform,
                    id=model.id,
                    type=model.type.value,
                    capabilities=model.capabilities(),
                    retired=model.retired,
                    is_default=model.is_default,
                    notes=model.notes,
                )
            )
        log_event(logger, logging.INFO, "model added", model=str(model))

    def retire_model(self, platform: str, model_id: str) -> None:
        """Stop offering a model; projects that already use it keep it."""
        with self.sessions.begin() as session:
            row = session.get(ModelRow, (platform, model_id), with_for_update=True)
            if row is None:
                raise ModelNotFoundError(f"{platform} has no model {model_id!r}")
            if row.is_default:
                raise ValueError(f"{platform}/{model_id} is the default {row.type} model; choose another default first")
            row.retired = True
        log_event(logger, logging.INFO, "model retired", model=f"{platform}/{model_id}")

    def set_default_model(self, platform: str, model_id: str) -> None:
        """Make a model the one new projects use for its type, replacing the previous default."""
        with self.sessions.begin() as session:
            row = session.get(ModelRow, (platform, model_id), with_for_update=True)
            if row is None:
                raise ModelNotFoundError(f"{platform} has no model {model_id!r}")
            if row.retired:
                raise ValueError(f"{platform}/{model_id} is retired, so it can't be the default")
            # Lock the type's rows, so two defaults chosen at once wait for each other rather than clash on the
            # one-default-per-type index.
            session.scalars(select(ModelRow).where(ModelRow.type == row.type).with_for_update()).all()
            session.execute(update(ModelRow).where(ModelRow.type == row.type).values(is_default=False))
            session.flush()
            row.is_default = True
        log_event(logger, logging.INFO, "default model changed", model=f"{platform}/{model_id}")

    # Projects

    def project_exists(self, project_id: str) -> bool:
        """Whether the project is there: not one in the trash, whose ID is still taken (project_title)."""
        with self.sessions() as session:
            there = select(ProjectRow.id).where(ProjectRow.id == project_id, PROJECT_THERE)
            return session.scalar(there) is not None

    def project_title(self, project_id: str) -> str | None:
        """The title of the project that has an ID; None when the ID is free. An ID is never given again, so a deleted
        project's isn't free, whether it's in the trash or gone for good: its title is then "", which is no other's."""
        with self.sessions() as session:
            row = session.execute(select(ProjectRow.title, PROJECT_THERE).where(ProjectRow.id == project_id)).first()
            if row is None:
                return None if session.get(DeletedProjectRow, project_id) is None else ""
            title, there = row
            return title if there else ""

    def project_ids(self, owner_id: int | None = None) -> list[str]:
        """Every project's ID, or with owner_id, those of the projects that user created; those in the trash too."""
        with self.sessions() as session:
            query = select(ProjectRow.id).order_by(ProjectRow.id)
            if owner_id is not None:
                query = query.where(ProjectRow.owner_id == owner_id)
            return list(session.scalars(query))

    def project_owner(self, project_id: str) -> int | None:
        """Who created the project, in the trash too (None for a project made before owners were recorded);
        ProjectNotFoundError for a project that doesn't exist."""
        with self.sessions() as session:
            row = session.execute(select(ProjectRow.owner_id).where(ProjectRow.id == project_id)).first()
        if row is None:
            raise ProjectNotFoundError(f"No project {project_id!r}")
        return row.owner_id

    def project_summaries(self, owner_id: int | None = None) -> list["ProjectSummary"]:
        """Every project, or with owner_id, the projects that user created, newest first, without loading the rest of
        each project."""
        with self.sessions() as session:
            query = (
                select(*(getattr(ProjectRow, field) for field in ProjectSummary._fields))
                .where(PROJECT_THERE)
                .order_by(ProjectRow.created_at.desc(), ProjectRow.id)
            )
            if owner_id is not None:
                query = query.where(ProjectRow.owner_id == owner_id)
            return [ProjectSummary(*row) for row in session.execute(query)]

    def load_project(self, project_id: str) -> Project:
        with self.sessions() as session:
            row = project_row(session, project_id)
            characters = session.scalars(
                select(CharacterRow).where(CharacterRow.project_id == project_id).order_by(CharacterRow.position)
            )
            locations = session.scalars(
                select(LocationRow).where(LocationRow.project_id == project_id).order_by(LocationRow.position)
            )
            props = session.scalars(select(PropRow).where(PropRow.project_id == project_id).order_by(PropRow.position))
            documents = session.scalars(
                select(DocumentRow).where(DocumentRow.project_id == project_id).order_by(DocumentRow.position)
            )
            tracks = session.scalars(
                select(TrackRow).where(TrackRow.project_id == project_id).order_by(TrackRow.position)
            )
            graphics = session.scalars(
                select(GraphicRow).where(GraphicRow.project_id == project_id).order_by(GraphicRow.position)
            )
            choices = session.scalars(select(ModelChoiceRow).where(ModelChoiceRow.project_id == project_id))
            return Project(
                id=row.id,
                title=row.title,
                premise=row.premise,
                style=row.style,
                aspect_ratio=row.aspect_ratio,
                loudness=loudness_target(row.loudness),
                workflow=row.workflow,
                workflow_choices=row.workflow_choices,
                narrator_voices=row.narrator_voices,
                narrator_voice_sample=_voice_sample(row.narrator_voice_sample),
                characters=[
                    Character(id=c.id, name=c.name, description=c.description, voices=c.voices,
                              voice_sample=_voice_sample(c.voice_sample), extra_images=c.extra_images, seed=c.seed)
                    for c in characters
                ],
                locations=[
                    Location(id=loc.id, name=loc.name, description=loc.description, extra_images=loc.extra_images,
                             seed=loc.seed)
                    for loc in locations
                ],
                props=[
                    Prop(id=p.id, name=p.name, description=p.description, must_match=p.must_match,
                         extra_images=p.extra_images, seed=p.seed)
                    for p in props
                ],
                documents=[Document(id=d.id, name=d.name, text=d.text) for d in documents],
                rules=row.rules,
                tracks=[
                    # Validated from a dict, which turns the stored strings into their Literal types.
                    Track.model_validate(dict(
                        id=t.id, name=t.name, description=t.description, kind=t.kind,
                        owner=None if t.owner_kind is None else dict(kind=t.owner_kind, id=t.owner_id),
                        media_key=t.media_key, content_hash=t.content_hash, duration_seconds=t.duration_seconds,
                    ))
                    for t in tracks
                ],
                graphics=[
                    Graphic(id=g.id, name=g.name, media_key=g.media_key, content_hash=g.content_hash, width=g.width,
                            height=g.height)
                    for g in graphics
                ],
                model_choices={c.step: ModelChoice(platform=c.platform, model_id=c.model_id) for c in choices},
                # Validated, which turns the stored type names into ModelTypes.
                seeds=row.seeds,
                project_slots=_load_slots(session, project_id, None),
                version=row.version,
            )

    def save_project(self, project: Project, *, owner_id: int | None = None) -> None:
        """Save the project whole. owner_id: who creates it, when this creates it (an owner never changes). A deleted
        project isn't saved, nor is a new one under its ID (ConcurrentEditError)."""
        unsaved = _unsaved_takes(project.project_slots)
        try:
            with self.sessions.begin() as session:
                row = session.get(ProjectRow, project.id, with_for_update=True)
                if row is None:
                    # Its ID was free as it was made or chosen, but one deleted for good since can have had it.
                    if project.version != 0 or session.get(DeletedProjectRow, project.id) is not None:
                        raise ConcurrentEditError(f"Project {project.id!r} was deleted")
                    row = ProjectRow(id=project.id, owner_id=owner_id)
                    session.add(row)
                elif row.trashed_until is not None:
                    raise ConcurrentEditError(f"Project {project.id!r} was deleted")
                elif row.version != project.version:
                    raise ConcurrentEditError(f"Project {project.id!r} was changed by someone else since it was loaded")
                row.title = project.title
                row.premise = project.premise
                row.style = project.style
                row.aspect_ratio = project.aspect_ratio
                row.loudness = project.loudness
                row.workflow = project.workflow
                row.workflow_choices = project.workflow_choices
                row.narrator_voices = project.narrator_voices
                row.narrator_voice_sample = _json(project.narrator_voice_sample)
                row.seeds = {model_type.value: seed for model_type, seed in project.seeds.items()}
                row.rules = project.rules
                row.version = project.version + 1
                _flush(session, f"Project {project.id!r} was created by someone else at the same time")

                for table in (CharacterRow, LocationRow, PropRow, DocumentRow, TrackRow, GraphicRow, ModelChoiceRow):
                    session.execute(delete(table).where(table.project_id == project.id))
                session.add_all(
                    CharacterRow(project_id=project.id, id=c.id, position=i, name=c.name, description=c.description,
                                 voices=c.voices, voice_sample=_json(c.voice_sample),
                                 extra_images=_json_list(c.extra_images), seed=c.seed)
                    for i, c in enumerate(project.characters)
                )
                session.add_all(
                    LocationRow(project_id=project.id, id=loc.id, position=i, name=loc.name,
                                description=loc.description, extra_images=_json_list(loc.extra_images), seed=loc.seed)
                    for i, loc in enumerate(project.locations)
                )
                session.add_all(
                    PropRow(project_id=project.id, id=p.id, position=i, name=p.name, description=p.description,
                            must_match=p.must_match, extra_images=_json_list(p.extra_images), seed=p.seed)
                    for i, p in enumerate(project.props)
                )
                session.add_all(
                    DocumentRow(project_id=project.id, id=d.id, position=i, name=d.name, text=d.text)
                    for i, d in enumerate(project.documents)
                )
                session.add_all(
                    TrackRow(project_id=project.id, id=t.id, position=i, name=t.name, description=t.description,
                             kind=t.kind, owner_kind=t.owner and t.owner.kind, owner_id=t.owner and t.owner.id,
                             media_key=t.media_key, content_hash=t.content_hash, duration_seconds=t.duration_seconds)
                    for i, t in enumerate(project.tracks)
                )
                session.add_all(
                    GraphicRow(project_id=project.id, id=g.id, position=i, name=g.name, media_key=g.media_key,
                               content_hash=g.content_hash, width=g.width, height=g.height)
                    for i, g in enumerate(project.graphics)
                )
                session.add_all(
                    ModelChoiceRow(project_id=project.id, step=step, platform=c.platform, model_id=c.model_id)
                    for step, c in project.model_choices.items()
                )
                added, removed = _save_slots(session, project.id, None, project.project_slots)
        except Exception as error:
            if isinstance(error, ConcurrentEditError):
                log_event(logger, logging.WARNING, "save conflict", project=project.id, version=project.version,
                          error=str(error))
            self._discard(unsaved)
            raise
        project.version += 1
        _mark_saved(added)
        self._delete_files(removed)

    # Scenes

    def scene_numbers(self, project_id: str) -> list[int]:
        """The project's scenes, by number, in the order of the story."""
        with self.sessions() as session:
            query = select(SceneRow.number).where(SceneRow.project_id == project_id, IN_PROJECT)
            return list(session.scalars(query.order_by(*STORY_ORDER)))

    def next_scene_number(self, project_id: str) -> int:
        """The number of the project's next scene: the one after the highest there ever was, since a number is never
        given again. That counts those in the trash, which have it back once they're restored, and those deleted for
        good: a page left open, or their files as they're being deleted, can still name them."""
        highest = select(func.max(SceneRow.number)).where(SceneRow.project_id == project_id).scalar_subquery()
        given = select(func.greatest(highest, ProjectRow.last_deleted_scene)).where(ProjectRow.id == project_id)
        with self.sessions() as session:
            return (session.scalar(given) or 0) + 1

    def selected_contents(
        self, project_id: str, step_name: str, *, of: ColumnElement[bool] = IN_PROJECT
    ) -> dict[int, dict | None]:
        """The content of the selected take of a step's scene output (such as the script) in every scene, by scene
        number, in the order of the story; None for a scene without one. Reads only those takes, not the scenes' other
        outputs. of: which scenes, those in the project or in its trash."""
        slot = and_(
            SlotRow.project_id == SceneRow.project_id,
            SlotRow.scene_number == SceneRow.number,
            SlotRow.step == step_name,
            SlotRow.shot.is_(None),
        )
        take = and_(TakeRow.slot_id == SlotRow.id, TakeRow.number == SlotRow.selected)
        query = (
            select(SceneRow.number, TakeRow.content)
            .outerjoin(SlotRow, slot)
            .outerjoin(TakeRow, take)
            .where(SceneRow.project_id == project_id, of)
            .order_by(*STORY_ORDER)
        )
        with self.sessions() as session:
            return {number: content for number, content in session.execute(query)}

    def load_scene(self, project_id: str, number: int) -> SceneState:
        with self.sessions() as session:
            return _scene_state(session, scene_row(session, project_id, number))

    def every_scene(self, project_id: str) -> Iterator[SceneState]:
        """The project's scenes, those in its trash too, each read as it's reached."""
        with self.sessions() as session:
            numbers = session.scalars(select(SceneRow.number).where(SceneRow.project_id == project_id)).all()
        for number in numbers:
            with self.sessions() as session:
                row = session.get(SceneRow, (project_id, number))
                scene = None if row is None else _scene_state(session, row)
            if scene is not None:
                yield scene

    def save_scene(self, project_id: str, scene: SceneState, *, after: int | Literal["end"] | None = "end") -> None:
        """Save the scene whole. after: where a new one goes in the story: directly after this scene, with None before
        all of them, or at the end, after whichever is the last by then. SceneNotFoundError, adding none, when the scene
        it's to go after isn't there."""
        unsaved = _unsaved_takes(scene.slots)
        try:
            with self.sessions.begin() as session:
                row = session.get(SceneRow, (project_id, scene.number), with_for_update=True)
                if row is None and scene.version == 0:
                    # After every scene there is, those in the trash too, which keep their places.
                    last = select(func.max(SceneRow.position)).where(SceneRow.project_id == project_id)
                    position = (session.scalar(last) or 0) + 1
                    row = SceneRow(project_id=project_id, number=scene.number, position=position)
                    session.add(row)
                elif row is None or row.trashed_until is not None:
                    raise ConcurrentEditError(f"The {names().scene} was deleted")
                elif row.version != scene.version:
                    raise ConcurrentEditError(f"The {names().scene} was changed by someone else since it was loaded")
                row.direction = scene.direction
                row.target_seconds = scene.target_seconds
                row.editing = scene.editing.model_dump(mode="json")
                row.next_shot_number = scene.next_shot_number
                row.next_effect_number = scene.next_effect_number
                row.version = scene.version + 1
                _flush(session, f"Another {names().scene} was added at the same time")
                if after != "end":
                    _put_after(session, project_id, scene.number, after)
                added, removed = _save_slots(session, project_id, scene.number, scene.slots)
        except Exception as error:
            if isinstance(error, ConcurrentEditError):
                log_event(logger, logging.WARNING, "save conflict", project=project_id, scene=scene.number,
                          version=scene.version, error=str(error))
            self._discard(unsaved)
            raise
        scene.version += 1
        _mark_saved(added)
        self._delete_files(removed)

    def move_scene(self, project_id: str, number: int, after: int | None) -> None:
        """Put a scene directly after another in the story, or with None, before all of them. Its version stays as it
        is, so an edit or a run of any scene is saved beside the move."""
        if number == after:
            raise ValueError(f"A {names().scene} can't go after itself")
        with self.sessions.begin() as session:
            _put_after(session, project_id, number, after)

    # Slots and takes

    def save_slot(
        self, project_id: str, step_name: str, target: Target, slot: Slot, *, trashed: bool = False
    ) -> None:
        """Save one output's slot with its new takes and leave the rest of the project as it is, so runs on different
        outputs save side by side.

        It still counts as a change to its scene (to the project, for a bible asset's output or the project's own), so
        a whole save of a copy loaded before it raises ConcurrentEditError. It relies on no one else adding takes to
        the slot meanwhile, which a job's generations ensure (JobQueue.start_generation): a take number that's been
        saved since raises ConcurrentEditError. trashed: save it in the trash too.
        """
        unsaved = _unsaved_takes({step_name: slot})
        try:
            with self.sessions.begin() as session:
                # Bumping the version locks the row, so a whole save of it waits for this one.
                if target.scene is None:
                    owner = update(ProjectRow).where(ProjectRow.id == project_id)
                    bumped = owner.values(version=ProjectRow.version + 1).returning(ProjectRow.id)
                    if session.execute(bumped).first() is None:
                        raise ProjectNotFoundError(f"No project {project_id!r}")
                else:
                    owner = update(SceneRow).where(
                        SceneRow.project_id == project_id, SceneRow.number == target.scene,
                        true() if trashed else IN_PROJECT,
                    )
                    bumped = owner.values(version=SceneRow.version + 1).returning(SceneRow.number)
                    if session.execute(bumped).first() is None:
                        raise _no_such_scene(project_id)
                matches = target_matches(SlotRow, project_id, step_name, target)
                row = session.scalars(select(SlotRow).where(matches)).first()
                saved_takes = {}
                if row is not None:
                    query = select(TakeRow).where(TakeRow.slot_id == row.id)
                    saved_takes = {(take.slot_id, take.number): take for take in session.scalars(query)}
                    taken = {number for _, number in saved_takes} & {take.number for take in unsaved}
                    if taken:
                        raise ConcurrentEditError(
                            f"Take {min(taken)} of {step_name} was saved by someone else since it was loaded"
                        )
                added = _save_slot(
                    session, project_id, target.scene, target.slot_key(step_name), slot, row, saved_takes
                )
                session.flush()
        except Exception as error:
            if isinstance(error, ConcurrentEditError):
                log_event(logger, logging.WARNING, "save conflict", project=project_id, step=step_name,
                          target=target.describe(), error=str(error))
            self._discard(unsaved)
            raise
        _mark_saved(added)

    def add_take(
        self,
        project_id: str,
        step_name: str,
        target: Target,
        slot: Slot,
        *,
        data: bytes | None = None,
        content: dict | None = None,
        extension: str = "",
        input_hash: str,
        prompt: str = "",
        source: TakeSource = "generated",
        duration_seconds: float | None = None,
        seed: int | None = None,
        model: str | None = None,
        inputs: list[TakeInput] | None = None,
        left_out: list[LeftOutInput] | None = None,
        based_on: Basis | None = None,
    ) -> Take:
        """Add a take holding either a media file (written now) or JSON content, and select it.

        The take is recorded in the database when the slot's project or scene is saved.
        """
        if (data is None) == (content is None):
            raise ValueError("A take needs either data or content")
        number = max((take.number for take in slot.takes), default=0) + 1
        if data is not None:
            media_key = _media_key(project_id, step_name, target, number, extension)
            digest = self.media.write(media_key, data)
        else:
            assert content is not None
            media_key = None
            digest = json_hash(content)
        take = Take(
            number=number,
            media_key=media_key,
            content=content,
            content_hash=digest,
            input_hash=input_hash,
            prompt=prompt,
            source=source,
            duration_seconds=duration_seconds,
            seed=seed,
            model=model,
            inputs=inputs,
            left_out=left_out or [],
            based_on=based_on,
        )
        slot.takes.append(take)
        slot.selected = number
        slot.skipped_hash = None
        slot.error = None
        return take

    def write_track_file(self, project_id: str, track_id: str, data: bytes, extension: str) -> tuple[str, str]:
        """Write a track's file, named by its content so a replaced file never reuses a key; returns key and hash."""
        digest = content_hash(data)
        key = f"{project_id}/tracks/{track_id}/{digest[:12]}{extension}"
        self.media.write(key, data)
        return key, digest

    def write_graphic_file(self, project_id: str, graphic_id: str, data: bytes) -> tuple[str, str]:
        """Write a graphic's PNG, named by its content so a replaced file never reuses a key; returns key and hash."""
        digest = content_hash(data)
        key = f"{project_id}/graphics/{graphic_id}/{digest[:12]}.png"
        self.media.write(key, data)
        return key, digest

    def write_voice_sample_file(
        self, project_id: str, character_id: str | None, data: bytes, extension: str
    ) -> tuple[str, str]:
        """Write the recording a character's (or the narrator's, with None) voice is cloned from; returns key, hash."""
        digest = content_hash(data)
        speaker = "narrator" if character_id is None else f"characters/{character_id}"
        key = f"{project_id}/voice_samples/{speaker}/{digest[:12]}{extension}"
        self.media.write(key, data)
        return key, digest

    def delete_media_file(self, key: str) -> None:
        self.media.delete(key)

    def media_path(self, take: Take) -> Path:
        if take.media_key is None:
            raise ValueError(f"Take {take.number} has no media file")
        return self.media.path(take.media_key)

    def read_media(self, take: Take) -> bytes:
        return self.media_path(take).read_bytes()

    def orphaned_media(self, min_age: timedelta = ORPHAN_MIN_AGE) -> list[str]:
        """Keys of media files that no take, track, graphic or voice sample points to and that are older than min_age.
        All of these count in the trash too, a scene's and a project's: their files are kept for as long as they are.

        Newer files are left alone: a run writes its file just before saving the take that points to it.
        """
        cutoff = time.time() - min_age.total_seconds()
        candidates = [key for key in self.media.keys() if self.media.path(key).stat().st_mtime < cutoff]
        with self.sessions() as session:
            recorded = set(session.scalars(select(TakeRow.media_key).where(TakeRow.media_key.is_not(None))))
            recorded |= set(session.scalars(select(TrackRow.media_key)))
            recorded |= set(session.scalars(select(GraphicRow.media_key)))
            for column in (CharacterRow.voice_sample, ProjectRow.narrator_voice_sample):
                samples = session.scalars(select(column))
                recorded |= {sample["media_key"] for sample in samples if sample is not None}
        return [key for key in candidates if key not in recorded]

    def delete_orphaned_media(self, min_age: timedelta = ORPHAN_MIN_AGE) -> list[str]:
        """Delete orphaned media files (see orphaned_media) and the folders they leave empty."""
        orphans = self.orphaned_media(min_age)
        for key in orphans:
            self.media.delete(key)
            log_event(logger, logging.DEBUG, "deleted orphaned media file", key=key)
        self.media.remove_empty_folders()
        log_event(logger, logging.INFO, "deleted orphaned media", files=len(orphans))
        return orphans

    def _delete_files(self, keys: list[str]) -> None:
        """Delete the media files of slots a save removed. Failing leaves orphans, which delete_orphaned_media finds."""
        for key in keys:
            self.media.delete(key)

    def _discard(self, takes: list[Take]) -> None:
        """Delete the media files of takes whose save failed."""
        keys = [take.media_key for take in takes if take.media_key is not None]
        for key in keys:
            self.media.delete(key)
        if keys:
            log_event(logger, logging.WARNING, "discarded media from failed save", files=len(keys))


def _model(row: ModelRow) -> Model:
    return Model.from_catalog(
        row.platform, row.id, ModelType(row.type), row.capabilities,
        retired=row.retired, is_default=row.is_default, notes=row.notes,
    )


def _json(record: Record | None) -> dict | None:
    """A record as it's stored in a JSONB column."""
    return None if record is None else record.model_dump(mode="json")


def _json_list(records: Sequence[Record]) -> list[dict]:
    return [record.model_dump(mode="json") for record in records]


def _voice_sample(data: dict | None) -> VoiceSample | None:
    return None if data is None else VoiceSample.model_validate(data)


def _flush(session: Session, conflict_message: str) -> None:
    try:
        session.flush()
    except IntegrityError as error:
        raise ConcurrentEditError(conflict_message) from error


def project_row(session: Session, project_id: str, *, lock: bool | dict[str, bool] = False) -> ProjectRow:
    """The row of a project that's there; lock: locked until the transaction ends, as with_for_update takes it. Raises
    ProjectNotFoundError for one that isn't there, and the same for one in the trash."""
    row = session.get(ProjectRow, project_id, with_for_update=lock)
    if row is None or row.trashed_until is not None:
        raise ProjectNotFoundError(f"No project {project_id!r}")
    return row


def scene_row(session: Session, project_id: str, number: int, *, lock: bool = False) -> SceneRow:
    """The row of a scene that's in its project; lock: locked until the transaction ends. Raises SceneNotFoundError for
    one the project doesn't have, and the same for one in its trash."""
    row = session.get(SceneRow, (project_id, number), with_for_update=lock)
    if row is None or row.trashed_until is not None:
        raise _no_such_scene(project_id)
    return row


def _scene_state(session: Session, row: SceneRow) -> SceneState:
    return SceneState(
        number=row.number,
        direction=row.direction,
        target_seconds=row.target_seconds,
        editing=Editing.model_validate(row.editing),
        next_shot_number=row.next_shot_number,
        next_effect_number=row.next_effect_number,
        slots=_load_slots(session, row.project_id, row.number),
        version=row.version,
    )


def _no_such_scene(project_id: str) -> SceneNotFoundError:
    """A scene that isn't in the project, for people: without its number, by which they don't know it (its place, which
    they do, went with it). The log has it from the call or the job (log_context)."""
    return SceneNotFoundError(f"Project {project_id!r} has no such {names().scene}")


def _put_after(session: Session, project_id: str, number: int, after: int | None) -> None:
    """Give a project's scenes their places, with this one directly after another, or with None, before all of them.
    The trash's have places among the rest, so one that's restored comes where it did among them."""
    # Held until the transaction ends, so another scene's move waits, and so does deleting one for good (delete_scene in
    # server/production/trash.py). The places are read only then: they're those the one before it left.
    project = select(ProjectRow.id).where(ProjectRow.id == project_id)
    session.execute(project.with_for_update(key_share=True))
    rows = session.scalars(select(SceneRow).where(SceneRow.project_id == project_id).order_by(*STORY_ORDER)).all()
    moved = scene_row(session, project_id, number)
    order = [row for row in rows if row is not moved]
    at = 0
    if after is not None:
        # Among the others, since a new scene isn't one that was there to go after.
        there = [row.number for row in order if row.trashed_until is None]
        if after not in there:
            raise SceneNotFoundError(f"The {names().scene} it was to go after isn't there any more")
        at = [row.number for row in order].index(after) + 1
    order.insert(at, moved)
    for position, row in enumerate(order, start=1):
        row.position = position


def scene_folder(number: int) -> str:
    """Where in its project's media folder a scene's files are."""
    return f"scenes/{number:03d}"


def _media_key(project_id: str, step_name: str, target: Target, number: int, extension: str) -> str:
    if target.is_asset:
        folder = f"assets/{target.asset_kind}/{target.asset_id}/{step_name}"
        if target.image is not None:
            folder += f"/{target.image}"
    elif target.scene is None:
        # The project's own output, such as the whole film.
        folder = step_name
    elif target.effect is not None:
        folder = f"{scene_folder(target.scene_number)}/shots/{target.shot}/{step_name}/{target.effect}"
    elif target.shot is not None:
        folder = f"{scene_folder(target.scene_number)}/shots/{target.shot}/{step_name}"
    else:
        folder = f"{scene_folder(target.scene_number)}/{step_name}"
    return f"{project_id}/{folder}/take_{number:02d}{extension}"


def _slots_query(project_id: str, scene_number: int | None):
    scene_filter = SlotRow.scene_number.is_(None) if scene_number is None else SlotRow.scene_number == scene_number
    return select(SlotRow).where(SlotRow.project_id == project_id, scene_filter)


def target_matches(table: type[SlotRow] | type[GenerationRow], project_id: str, step_name: str, target: Target):
    """A filter for the rows of a table holding targets (slots, generations) that are a step's for target."""
    return and_(
        table.project_id == project_id,
        table.scene_number.is_not_distinct_from(target.scene),
        table.step == step_name,
        table.shot.is_not_distinct_from(target.shot),
        table.effect.is_not_distinct_from(target.effect),
        table.asset_kind.is_not_distinct_from(target.asset_kind),
        table.asset_id.is_not_distinct_from(target.asset_id),
        table.asset_image.is_not_distinct_from(target.image),
    )


def slot_key_of(row: SlotRow) -> str:
    # The row holds the target's fields as save_scene wrote them.
    target = Target(
        scene=row.scene_number,
        shot=row.shot,
        effect=row.effect,
        asset_kind=None if row.asset_kind is None else asset_kind(row.asset_kind),
        asset_id=row.asset_id,
        image=row.asset_image,
    )
    return target.slot_key(row.step)


def _load_slots(session: Session, project_id: str, scene_number: int | None) -> dict[str, Slot]:
    rows = list(session.scalars(_slots_query(project_id, scene_number)))
    takes: dict[int, list[Take]] = {row.id: [] for row in rows}
    query = select(TakeRow).where(TakeRow.slot_id.in_(takes)).order_by(TakeRow.slot_id, TakeRow.number)
    for take in session.scalars(query):
        takes[take.slot_id].append(
            Take.model_validate(dict(
                number=take.number,
                media_key=take.media_key,
                content=take.content,
                content_hash=take.content_hash,
                input_hash=take.input_hash,
                prompt=take.prompt,
                source=take.source,
                duration_seconds=take.duration_seconds,
                seed=take.seed,
                model=take.model,
                inputs=take.inputs,
                left_out=take.left_out,
                based_on=take.based_on,
                created_at=take.created_at,
            ))
        )
    return {
        slot_key_of(row): Slot(takes=takes[row.id], selected=row.selected, skipped_hash=row.skipped_hash,
                             selected_before_skip=row.selected_before_skip, error=row.error, seed=row.seed,
                             settings=row.settings)
        for row in rows
    }


def _unsaved_takes(slots: dict[str, Slot]) -> list[Take]:
    return [take for slot in slots.values() for take in slot.takes if take.created_at is None]


def _mark_saved(added: list[tuple[Take, TakeRow]]) -> None:
    for take, row in added:
        take.created_at = row.created_at


def _save_slots(
    session: Session, project_id: str, scene_number: int | None, slots: dict[str, Slot]
) -> tuple[list[tuple[Take, TakeRow]], list[str]]:
    """Write slots and their takes, returning the takes added and the media keys of the slots removed: slots are
    saved whole, so a slot that isn't there any more (a deleted entry's reference images) is deleted with its takes.
    Saved takes only ever change what they count as made from (accept): input_hash and based_on."""
    added = []
    rows = {slot_key_of(row): row for row in session.scalars(_slots_query(project_id, scene_number))}
    saved_takes = {
        (take.slot_id, take.number): take
        for take in session.scalars(select(TakeRow).where(TakeRow.slot_id.in_([row.id for row in rows.values()])))
    }
    gone = {row.id for key, row in rows.items() if key not in slots}
    removed = [take.media_key for take in saved_takes.values() if take.slot_id in gone and take.media_key]
    if gone:
        # Their takes go with them (ON DELETE CASCADE).
        session.execute(delete(SlotRow).where(SlotRow.id.in_(gone)))
    for key, slot in slots.items():
        added += _save_slot(session, project_id, scene_number, key, slot, rows.get(key), saved_takes)
    # Flushing fills in created_at, which marks the takes as saved once the transaction commits.
    session.flush()
    return added, removed


def _save_slot(
    session: Session,
    project_id: str,
    scene_number: int | None,
    key: str,
    slot: Slot,
    row: SlotRow | None,
    saved_takes: dict[tuple[int, int], TakeRow],
) -> list[tuple[Take, TakeRow]]:
    """Write a slot to its row (a new one when row is None) with the takes saved_takes doesn't hold, returning those."""
    if row is None:
        if slot == Slot():
            return []
        step_name, target = Target.from_slot_key(key, scene_number)
        row = SlotRow(
            project_id=project_id,
            scene_number=scene_number,
            step=step_name,
            shot=target.shot,
            effect=target.effect,
            asset_kind=target.asset_kind,
            asset_id=target.asset_id,
            asset_image=target.image,
        )
        session.add(row)
        session.flush()
    row.selected = slot.selected
    row.skipped_hash = slot.skipped_hash
    row.selected_before_skip = slot.selected_before_skip
    row.error = slot.error
    row.seed = slot.seed
    row.settings = slot.settings
    added = []
    for take in slot.takes:
        saved = saved_takes.get((row.id, take.number))
        if saved is not None:
            saved.input_hash, saved.based_on = take.input_hash, _json(take.based_on)
            continue
        take_row = TakeRow(
            slot_id=row.id,
            number=take.number,
            media_key=take.media_key,
            content=take.content,
            content_hash=take.content_hash,
            input_hash=take.input_hash,
            prompt=take.prompt,
            source=take.source,
            duration_seconds=take.duration_seconds,
            seed=take.seed,
            model=take.model,
            inputs=None if take.inputs is None else [each.model_dump() for each in take.inputs],
            left_out=[each.model_dump() for each in take.left_out],
            based_on=_json(take.based_on),
        )
        session.add(take_row)
        added.append((take, take_row))
    return added
