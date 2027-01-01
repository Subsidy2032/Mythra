"""What projects, scenes and outputs have cost and are expected to cost (server/costs/), as the logged-in user works."""

from fastapi import APIRouter

from server.api.deps import CurrentUserDep, PipelineDep, SceneNumber
from server.api.routes.assets import ASSET, REFERENCES
from server.api.routes.scenes import SCENE, SLOT
from server.api.schemas import OutputCostsOut, ProjectCostsOut, SceneCostsOut
from server.production.models import AssetKind

router = APIRouter(tags=["costs"])


@router.get("/projects/{project_id}/costs")
def project_costs(project_id: str, pipeline: PipelineDep, user: CurrentUserDep) -> ProjectCostsOut:
    """What the project, each scene and its reference images have cost, and are expected to cost."""
    return ProjectCostsOut.of(pipeline.project_costs(project_id, user_id=user.id))


@router.get(SCENE + "/costs")
def scene_costs(project_id: str, scene: SceneNumber, pipeline: PipelineDep, user: CurrentUserDep) -> SceneCostsOut:
    """What the scene, each shot and each output have cost, and are expected to cost."""
    return SceneCostsOut.of(pipeline.scene_costs(project_id, scene, user_id=user.id))


@router.get(SLOT + "/costs")
def output_costs(
    project_id: str,
    scene: SceneNumber,
    step: str,
    pipeline: PipelineDep,
    user: CurrentUserDep,
    shot: str | None = None,
    effect: str | None = None,
    location: str | None = None,
) -> OutputCostsOut:
    """What each take of the output cost, and what another take costs."""
    return OutputCostsOut.of(
        pipeline.output_costs(project_id, scene, step, shot, effect=effect, location=location, user_id=user.id)
    )


@router.get(ASSET + "/costs")
def asset_costs(
    project_id: str, kind: AssetKind, asset_id: str, pipeline: PipelineDep, user: CurrentUserDep,
    image: str | None = None, step: str = REFERENCES,
) -> OutputCostsOut:
    """What each take of the reference image (or set) cost, and what another take costs."""
    return OutputCostsOut.of(
        pipeline.asset_costs(project_id, kind, asset_id, image=image, user_id=user.id, step=step)
    )
