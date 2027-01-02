"""The trash: a deleted project stays in it for TRASH_DAYS, and so does a deleted scene in its project's, and can be
restored until it's deleted for good, by the person or by a worker once its time is up (purge).

What's in the trash is a row of projects or scenes with a trashed_until, when it's deleted for good. All it has (its
outputs, their takes, its jobs, its files and what was paid for them) stays where it was, so restoring it is only taking
that away. Everything else leaves it out (IN_PROJECT and PROJECT_THERE in store.py), and nothing is made in it: its jobs
are stopped, and no new one can be queued.

This is the only place anything of the two is deleted for good (a scene also goes with its whole project), and only
ever what its own row still says is in the trash, as it's deleted: what's there, or was restored a moment ago, isn't
found.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial

import pydantic
from sqlalchemy import ColumnElement, and_, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from server.db.tables import DeletedProjectRow, ProjectRow, SceneRow, UserRow
from server.logs import log_event
from server.production.failures import failure_of
from server.production.jobs import GENERATIONS_LOCK, check_editable, stop_jobs
from server.production.models import Script, required
from server.production.names import names
from server.production.steps.script_step import ScriptStep
from server.production.store import (
    IN_PROJECT,
    IN_TRASH,
    PROJECT_IN_TRASH,
    ProjectNotFoundError,
    ProjectStore,
    SceneNotFoundError,
    project_row,
    scene_folder,
    scene_row,
)

logger = logging.getLogger(__name__)

# How long a deleted scene or project can be restored. A page says it before one is deleted (GET /project-rules), and
# each keeps the date it was given then.
TRASH_DAYS = 30


@dataclass(frozen=True)
class TrashedProject:
    """A project in the trash, as a list of them shows it."""

    id: str
    title: str
    # Its workflow's ID.
    workflow: str
    # How many scenes it has, without those in a trash of its own.
    scenes: int
    # When it's deleted for good.
    trashed_until: datetime


@dataclass(frozen=True)
class TrashedScene:
    """A scene in the trash, as a list of them shows it."""

    number: int
    direction: str | None
    # Its script's summary and how many shots it has; None and 0 for a scene without a usable script.
    summary: str | None
    shots: int
    # When it's deleted for good.
    trashed_until: datetime


# Projects


def projects(store: ProjectStore, owner_id: int | None = None) -> list[TrashedProject]:
    """The projects in the trash, or with owner_id, those that user created, the last deleted first."""
    query = (
        select(ProjectRow.id, ProjectRow.title, ProjectRow.workflow, func.count(SceneRow.number),
               ProjectRow.trashed_until)
        .outerjoin(SceneRow, and_(SceneRow.project_id == ProjectRow.id, IN_PROJECT))
        .where(PROJECT_IN_TRASH)
        .group_by(ProjectRow.id)
        .order_by(ProjectRow.trashed_until.desc(), ProjectRow.id)
    )
    if owner_id is not None:
        query = query.where(ProjectRow.owner_id == owner_id)
    with store.sessions() as session:
        return [
            TrashedProject(project_id, title, workflow, scenes, required(until, "A project in the trash has a time"))
            for project_id, title, workflow, scenes, until in session.execute(query)
        ]


def put_project(store: ProjectStore, project_id: str) -> bool:
    """Move a project to the trash, stopping all its jobs, and say whether it's kept there. A demo's guest's isn't: what
    a guest deletes goes at once (docs/demo.md), so its time is up as it's moved, and the caller deletes it for good; if
    that's cut short, the next purge does. Refused (ProjectBusyError) while anything in it is being made."""
    with store.sessions.begin() as session:
        # As in put_scene: nothing in it starts being made between the check and the move.
        session.execute(select(func.pg_advisory_xact_lock(GENERATIONS_LOCK)))
        # Nor is a job queued in it (_require_project in jobs.py).
        row = project_row(session, project_id, lock=True)
        check_editable(session, project_id, lambda action: True)
        kept = not _is_guest(session, row.owner_id)
        row.trashed_until = func.now() + timedelta(days=TRASH_DAYS if kept else 0)
        stop_jobs(session, project_id)
    return kept


def restore_project(store: ProjectStore, project_id: str) -> None:
    """Take a project out of the trash, as it was. Its jobs stay stopped."""
    trashed = update(ProjectRow).where(ProjectRow.id == project_id, PROJECT_IN_TRASH)
    with store.sessions.begin() as session:
        if session.execute(trashed.values(trashed_until=None).returning(ProjectRow.id)).first() is None:
            raise _project_not_in_trash()


def delete_project(store: ProjectStore, project_id: str, still: ColumnElement[bool] = PROJECT_IN_TRASH) -> int:
    """Delete a project in the trash for good, with all its rows, then its media files; returns how many files went.
    What its calls cost stays recorded, and its ID stays taken (ProjectStore.project_title), but for a guest's: that one
    ends with a random suffix, and nothing of a guest's is kept. still: what the project's row has to say as it's
    deleted, as in delete_scene, which is never so of a project that isn't in the trash."""
    gone = delete(ProjectRow).where(ProjectRow.id == project_id, still).returning(ProjectRow.owner_id)
    with store.sessions.begin() as session:
        row = session.execute(gone).first()
        if row is None:
            raise _project_not_in_trash()
        if not _is_guest(session, row.owner_id):
            session.execute(insert(DeletedProjectRow).values(id=project_id).on_conflict_do_nothing())
    return store.media.delete_folder(project_id)


def _is_guest(session: Session, user_id: int | None) -> bool:
    """Whether a user is a demo's guest (User.guest); no one, the owner of a project made before owners were recorded,
    isn't."""
    if user_id is None:
        return False
    return session.scalar(select(UserRow.expires_at).where(UserRow.id == user_id)) is not None


def _project_not_in_trash() -> ProjectNotFoundError:
    return ProjectNotFoundError("That project isn't in the trash")


# Scenes


def scripts(store: ProjectStore, project_id: str) -> dict[int, Script]:
    """The scripts in use of the scenes in a project's trash, by scene number; none for a scene without a
    usable one."""
    found = {}
    for number, content in store.selected_contents(project_id, ScriptStep.NAME, of=IN_TRASH).items():
        try:
            found[number] = Script.model_validate(content)
        except pydantic.ValidationError:
            continue
    return found


def scenes(store: ProjectStore, project_id: str) -> list[TrashedScene]:
    """The scenes in a project's trash, the last deleted first."""
    written = scripts(store, project_id)
    query = select(SceneRow.number, SceneRow.direction, SceneRow.trashed_until).where(
        SceneRow.project_id == project_id, IN_TRASH
    )
    found = []
    with store.sessions() as session:
        rows = session.execute(query.order_by(SceneRow.trashed_until.desc(), SceneRow.number.desc())).all()
    for number, direction, until in rows:
        script = written.get(number)
        found.append(TrashedScene(
            number=number,
            direction=direction,
            summary=script.summary if script else None,
            shots=len(script.shots) if script else 0,
            trashed_until=required(until, "A scene in the trash has a time"),
        ))
    return found


def put_scene(store: ProjectStore, project_id: str, number: int) -> None:
    """Move a scene to its project's trash, stopping its jobs. Refused (ProjectBusyError) while one of its outputs is
    being made, or the whole film, which reads its video, or a script, as any edit is."""
    with store.sessions.begin() as session:
        # Held until this ends. Starting a generation takes it too (JobQueue.start_generation), so none of the scene's
        # starts between the check and the move, to be paid for and have no scene to be saved in.
        session.execute(select(func.pg_advisory_xact_lock(GENERATIONS_LOCK)))
        row = scene_row(session, project_id, number, lock=True)
        check_editable(session, project_id, lambda action: action.target.scene == number or action.target.is_project)
        row.trashed_until = func.now() + timedelta(days=TRASH_DAYS)
        stop_jobs(session, project_id, number)


def restore_scene(store: ProjectStore, project_id: str, number: int) -> None:
    """Put a scene in the trash back in its project, as it was and where it was among the others, wherever they were
    moved meanwhile. Its jobs stay stopped."""
    trashed = update(SceneRow).where(SceneRow.project_id == project_id, SceneRow.number == number, IN_TRASH)
    with store.sessions.begin() as session:
        if session.execute(trashed.values(trashed_until=None).returning(SceneRow.number)).first() is None:
            raise _not_in_trash()


def delete_scene(store: ProjectStore, project_id: str, number: int, still: ColumnElement[bool] = IN_TRASH) -> int:
    """Delete a scene in the trash for good, with its takes and jobs, then its media files; returns how many files went.
    Rows go first: if deleting files then fails, they're orphans that delete_orphaned_media removes. Its number is kept
    on the project, so no scene is given it again (ProjectStore.next_scene_number). still: what the scene's row has to
    say as it's deleted, which is never so of a scene in its project."""
    # Undone with the rest when there's no such scene. The project's row first, as deleting the project takes them.
    number_kept = update(ProjectRow).where(ProjectRow.id == project_id).values(
        last_deleted_scene=func.greatest(ProjectRow.last_deleted_scene, number)
    )
    gone = delete(SceneRow).where(SceneRow.project_id == project_id, SceneRow.number == number, still)
    with store.sessions.begin() as session:
        session.execute(number_kept)
        if session.execute(gone.returning(SceneRow.number)).first() is None:
            raise _not_in_trash()
    return store.media.delete_folder(f"{project_id}/{scene_folder(number)}")


def _not_in_trash() -> SceneNotFoundError:
    return SceneNotFoundError(f"That {names().scene} isn't in the trash")


# Both


def purge(store: ProjectStore, now: datetime | None = None) -> int:
    """Delete for good the projects whose time in the trash is up, and the scenes of every other project whose is;
    returns how many of the two went whole. A scene goes by its own time in a trashed project too: it's the one the
    person was told. Each is looked at again as it's deleted, so one restored since it was found is kept, and of two
    workers doing this at once, only one deletes it. One that fails is logged, and the rest go on. It's found again by
    the next purge only if its rows are still there: when it was its files that couldn't be deleted, they aren't, and
    the files left are orphans, which DELETE /media/orphans finds (a demo's sweep does too). now: when it is, instead of
    the database's time."""
    at = func.now() if now is None else now
    # Neither is ever so of what isn't in the trash, which has no time.
    projects_due, scenes_due = ProjectRow.trashed_until <= at, SceneRow.trashed_until <= at
    with store.sessions() as session:
        project_ids = session.scalars(select(ProjectRow.id).where(projects_due)).all()
        numbers = session.execute(select(SceneRow.project_id, SceneRow.number).where(scenes_due)).all()
    purged = 0
    # The projects first, since their scenes go with them.
    for project_id in project_ids:
        purged += _purged("project", partial(delete_project, store, project_id, projects_due), project_id)
    for project_id, number in numbers:
        gone = partial(delete_scene, store, project_id, number, scenes_due)
        purged += _purged("scene", gone, project_id, number)
    return purged


def _purged(kind: str, delete_it: Callable[[], int], project_id: str, scene: int | None = None) -> bool:
    """Whether a project or a scene (kind) that's due was deleted for good. One that isn't due any more is passed over,
    and one that fails is logged."""
    try:
        files = delete_it()
    except (ProjectNotFoundError, SceneNotFoundError):
        return False
    except Exception as error:
        failure = failure_of(error)
        log_event(logger, logging.ERROR, f"purging a {kind} failed", project=project_id, scene=scene,
                  error=failure.detail, ref=failure.ref, exc_info=True)
        return False
    log_event(logger, logging.INFO, f"{kind} purged from the trash", project=project_id, scene=scene, files=files)
    return True
