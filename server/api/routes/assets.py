"""Reference images of the bible's characters and locations, shared by every scene."""

from fastapi import APIRouter, UploadFile
from fastapi.responses import FileResponse

from server.api.deps import Idle, PipelineDep, QueueDep
from server.api.schemas import AssetOut, SeedChoice, SlotStatusOut, TakeChoice
from server.production.jobs import Job
from server.production.models import AssetKind, Slot

router = APIRouter(tags=["assets"])
ASSET = "/projects/{project_id}/assets/{kind}/{asset_id}"


@router.get(ASSET)
def get_asset(project_id: str, kind: AssetKind, asset_id: str, pipeline: PipelineDep) -> AssetOut:
    return AssetOut(
        status=SlotStatusOut.of(pipeline.asset_status(project_id, kind, asset_id)),
        slot=pipeline.asset_slot(project_id, kind, asset_id),
    )


@router.post(ASSET + "/jobs", status_code=202)
def generate(project_id: str, kind: AssetKind, asset_id: str, queue: QueueDep) -> Job:
    """Queue a new reference image take."""
    return queue.enqueue_asset(project_id, kind, asset_id)


@router.post(ASSET + "/takes", status_code=201, dependencies=[Idle])
def upload_take(project_id: str, kind: AssetKind, asset_id: str, file: UploadFile, pipeline: PipelineDep) -> Slot:
    pipeline.upload_asset(project_id, kind, asset_id, file.file.read())
    return pipeline.asset_slot(project_id, kind, asset_id)


@router.put(ASSET + "/selected", status_code=204, dependencies=[Idle])
def select_take(project_id: str, kind: AssetKind, asset_id: str, body: TakeChoice, pipeline: PipelineDep) -> None:
    pipeline.select_asset_take(project_id, kind, asset_id, body.take)


@router.post(ASSET + "/accept", status_code=204, dependencies=[Idle])
def accept(project_id: str, kind: AssetKind, asset_id: str, pipeline: PipelineDep) -> None:
    pipeline.accept_asset(project_id, kind, asset_id)


@router.put(ASSET + "/seed", status_code=204, dependencies=[Idle])
def set_seed(project_id: str, kind: AssetKind, asset_id: str, body: SeedChoice, pipeline: PipelineDep) -> None:
    """Pin the seed of the reference image, like a scene output's."""
    pipeline.set_asset_seed(project_id, kind, asset_id, body.seed)


@router.get(ASSET + "/file", response_class=FileResponse)
def take_file(
    project_id: str, kind: AssetKind, asset_id: str, pipeline: PipelineDep, take: int | None = None
) -> FileResponse:
    return FileResponse(pipeline.asset_take_path(project_id, kind, asset_id, take=take))
