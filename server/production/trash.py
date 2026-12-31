"""A project's trash: a deleted scene stays in it for TRASH_DAYS, and can be restored until it's deleted for good, by
the person or by a worker once its time is up (purge).

A scene in the trash is a row of scenes with a trashed_until, when it's deleted for good. Its outputs, their takes, its
jobs, its files and what was paid for them stay where they were, so restoring it is only taking that away. Everything
else that reads scenes leaves it out (IN_PROJECT in store.py), and nothing is made in it: its jobs are stopped, and no
new one can be queued.

This is the only place a scene is deleted for good (but for its whole project's deletion), and only ever one whose own
row still says that it's in the trash, as it's deleted: one in its project, or restored a moment ago, isn't found.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

import pydantic
from sqlalchemy import ColumnElement, delete, func, select, update

from server.db.tables import ProjectRow, SceneRow
from server.logs import log_event
from server.production.failures import failure_of
from server.production.jobs import GENERATIONS_LOCK, check_editable, stop_scene_jobs
from server.production.models import Script, required
from server.production.names import names
from server.production.steps.script_step import ScriptStep
from server.production.store import IN_TRASH, ProjectStore, SceneNotFoundError, scene_folder, scene_row

logger = logging.getLogger(__name__)

# How long a deleted scene can be restored. A page says it before a scene is deleted (GET /project-rules), and each
# scene keeps the date it was given then.
TRASH_DAYS = 30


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
        stop_scene_jobs(session, project_id, number)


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


def purge(store: ProjectStore, now: datetime | None = None) -> int:
    """Delete for good the scenes whose time in the trash is up, of every project; returns how many went whole.
    Each is looked at again as it's deleted, so one restored since it was found is kept, and of two workers doing this
    at once, only one deletes it. One that fails is logged, and the rest go on. It's found again by the next purge only
    if its rows are still there: when it was its files that couldn't be deleted, they aren't, and the files left are
    orphans, which DELETE /media/orphans finds (a demo's sweep does too). now: when it is, instead of the database's
    time."""
    # Never so of a scene in its project, which has no time.
    due = SceneRow.trashed_until <= (func.now() if now is None else now)
    with store.sessions() as session:
        found = session.execute(select(SceneRow.project_id, SceneRow.number).where(due)).all()
    purged = 0
    for project_id, number in found:
        try:
            files = delete_scene(store, project_id, number, due)
        except SceneNotFoundError:
            continue
        except Exception as error:
            failure = failure_of(error)
            log_event(logger, logging.ERROR, "purging a scene failed", project=project_id, scene=number,
                      error=failure.detail, ref=failure.ref, exc_info=True)
            continue
        purged += 1
        log_event(logger, logging.INFO, "scene purged from the trash", project=project_id, scene=number, files=files)
    return purged


def _not_in_trash() -> SceneNotFoundError:
    return SceneNotFoundError(f"That {names().scene} isn't in the trash")
