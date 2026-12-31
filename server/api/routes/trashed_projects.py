"""The trash for projects: those deleted (DELETE /projects/{id}), each of which can be restored, or deleted for good
before its time is up (see server/production/trash.py)."""

from fastapi import APIRouter

from server.api.deps import CurrentUserDep, PipelineDep
from server.api.schemas import TrashedProjectOut

router = APIRouter(tags=["trash"])
# Its routes are the only ones that reach a project in the trash (ProjectThere in server/api/deps.py).
REACHES_TRASH = True
TRASHED_PROJECTS = "/trash/projects"
TRASHED_PROJECT = TRASHED_PROJECTS + "/{project_id}"


@router.get(TRASHED_PROJECTS)
def trashed_projects(pipeline: PipelineDep, user: CurrentUserDep) -> list[TrashedProjectOut]:
    """The projects in the trash, the last deleted first, each with what was spent on it and when it's deleted for good;
    for a guest of a demo, those they created."""
    trashed = pipeline.trashed_projects(owner_id=user.id if user.guest else None)
    spent = pipeline.ledger.spent_on([project.id for project in trashed])
    return [TrashedProjectOut.of(project, spent[project.id]) for project in trashed]


@router.post(TRASHED_PROJECT + "/restore", status_code=204)
def restore_project(project_id: str, pipeline: PipelineDep) -> None:
    """Take the project out of the trash with all that was made for it. The jobs that were stopped as it was deleted
    stay stopped."""
    pipeline.restore_project(project_id)


@router.delete(TRASHED_PROJECT, status_code=204)
def delete_project_for_good(project_id: str, pipeline: PipelineDep) -> None:
    """Permanently delete the project: its bible, scenes, takes, media files and jobs. One that isn't in the trash is a
    404: a project that's there is never deleted for good."""
    pipeline.delete_project_for_good(project_id)
