"""A project's trash: the scenes deleted from it (DELETE /projects/{id}/scenes/{n}), each of which can be restored, or
deleted for good before its time is up (see server/production/trash.py)."""

from fastapi import APIRouter

from server.api.deps import Editable, PipelineDep, SceneNumber, SceneRoom
from server.production.trash import TrashedScene

router = APIRouter(tags=["trash"])
TRASHED_SCENES = "/projects/{project_id}/trash/scenes"
TRASHED_SCENE = TRASHED_SCENES + "/{scene}"


@router.get(TRASHED_SCENES)
def trashed_scenes(project_id: str, pipeline: PipelineDep) -> list[TrashedScene]:
    """The scenes in the project's trash, the last deleted first, each with when it's deleted for good."""
    return pipeline.trashed_scenes(project_id)


@router.post(TRASHED_SCENE + "/restore", status_code=204, dependencies=[Editable, SceneRoom])
def restore_scene(project_id: str, scene: SceneNumber, pipeline: PipelineDep) -> None:
    """Put the scene back in the project with all that was made for it, where it was among the others. The jobs that
    were stopped as it was deleted stay stopped."""
    pipeline.restore_scene(project_id, scene)


@router.delete(TRASHED_SCENE, status_code=204, dependencies=[Editable])
def delete_scene_for_good(project_id: str, scene: SceneNumber, pipeline: PipelineDep) -> None:
    """Permanently delete the scene with its takes, media files and jobs. One that isn't in the trash is a 404: a scene
    in its project is never deleted for good."""
    pipeline.delete_scene_for_good(project_id, scene)
