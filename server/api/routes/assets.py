"""Reference images of the bible's characters, locations and props, shared by every scene; and, for a project staged
in 3D, each location's set.

An asset has a main image and may have extra ones (a side view, an open box). The routes for one image's takes take
?image= with an extra image's ID; without it they're for the main image. They take ?step=set for a location's set
instead (its status, takes, jobs, changes and settings), which is made from all its images.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Body, Query, UploadFile
from fastapi.responses import FileResponse, Response

from server.api.deps import (
    AssetFree,
    CurrentUserDep,
    Editable,
    ExtraImageFree,
    LocationFree,
    PipelineDep,
    QueueDep,
    SceneNumber,
    UploadRoom,
)
from server.api.schemas import (
    AssetOut,
    ChangeRequest,
    ExtraImageCreate,
    ExtraImageUpdate,
    SeedChoice,
    SetCheckOut,
    TakeChoice,
)
from server.production.dependents import Dependent
from server.production.jobs import Job
from server.production.models import AssetKind, ChangeReferences, ExtraImage, Slot
from server.production.parts import LocationParts
from server.production.pipeline import SET_VIEW_SIZE, SlotStatus
from server.production.staging import Set

router = APIRouter(tags=["assets"])
ASSETS = "/projects/{project_id}/assets"
ASSET = ASSETS + "/{kind}/{asset_id}"
LOCATION_SET = "/projects/{project_id}/locations/{location_id}/set"
REFERENCES = "reference_image"


@router.get(ASSETS)
def list_assets(project_id: str, pipeline: PipelineDep) -> list[SlotStatus]:
    """The status of every reference image: each character's, then each location's and prop's, the main image before
    the extra ones; then, for a project staged in 3D, of each location's set (one that's turned off is skipped)."""
    return pipeline.references(project_id)


@router.post(ASSET + "/images", status_code=201, dependencies=[Editable])
def add_extra_image(
    project_id: str, kind: AssetKind, asset_id: str, body: ExtraImageCreate, pipeline: PipelineDep
) -> ExtraImage:
    """Add a reference image besides the main one, labelled with what it shows and optionally described in full; then
    upload or generate its takes."""
    return pipeline.add_extra_image(
        project_id, kind, asset_id, body.label, description=body.description, image_id=body.id
    )


@router.patch(ASSET + "/images/{image_id}", dependencies=[Editable])
def update_extra_image(
    project_id: str, kind: AssetKind, asset_id: str, image_id: str, body: ExtraImageUpdate, pipeline: PipelineDep
) -> ExtraImage:
    return pipeline.update_extra_image(project_id, kind, asset_id, image_id, body.label, description=body.description)


@router.delete(ASSET + "/images/{image_id}", status_code=204, dependencies=[ExtraImageFree])
def delete_extra_image(project_id: str, kind: AssetKind, asset_id: str, image_id: str, pipeline: PipelineDep) -> None:
    """Delete the extra image with its takes. Scripts whose shots chose it go stale (see /script-uses)."""
    pipeline.delete_extra_image(project_id, kind, asset_id, image_id)


@router.get(ASSET)
def get_asset(
    project_id: str, kind: AssetKind, asset_id: str, pipeline: PipelineDep, image: str | None = None,
    step: str = REFERENCES,
) -> AssetOut:
    return AssetOut(
        status=pipeline.asset_status(project_id, kind, asset_id, image=image, step=step),
        slot=pipeline.asset_slot(project_id, kind, asset_id, image=image, step=step),
    )


@router.post(ASSET + "/jobs", status_code=202)
def generate(
    project_id: str, kind: AssetKind, asset_id: str, queue: QueueDep, user: CurrentUserDep, image: str | None = None,
    step: str = REFERENCES,
) -> Job:
    """Queue a new reference image take, or a location's set (?step=set)."""
    return queue.enqueue_asset(project_id, kind, asset_id, image, user_id=user.id, step=step)


@router.post(ASSET + "/changes", status_code=202)
def change_take(
    project_id: str,
    kind: AssetKind,
    asset_id: str,
    body: ChangeRequest,
    pipeline: PipelineDep,
    queue: QueueDep,
    user: CurrentUserDep,
    image: str | None = None,
    step: str = REFERENCES,
) -> Job:
    """Queue a new take of the reference image, made from one of its takes changed as described, with the bible's
    other reference images as references. A must-match prop's image can be changed too, though its label or logo may
    change with it. A location's set (?step=set) is changed by the text model, with words alone."""
    action = pipeline.asset_change_action(
        project_id, kind, asset_id, body.take, image=image, references=body.references, step=step, change=body.change
    )
    return queue.enqueue_change(
        project_id, action, body.take, body.change, references=body.references, shots=body.shots,
        keep_as_rule=body.keep_as_rule, if_current=body.if_current, user_id=user.id,
    )


@router.get(ASSET + "/change-references")
def change_references(
    project_id: str, kind: AssetKind, asset_id: str, pipeline: PipelineDep, image: str | None = None,
    step: str = REFERENCES,
) -> ChangeReferences:
    """The images a change of one of the reference image's takes can send as references: by take, those it was made
    from, suggested first; and the take in use of each of the bible's other reference images. None for a set."""
    return pipeline.asset_change_references(project_id, kind, asset_id, image=image, step=step)


@router.get(ASSET + "/dependents")
def dependents(
    project_id: str, kind: AssetKind, asset_id: str, pipeline: PipelineDep, image: str | None = None,
    step: str = REFERENCES, newest: Annotated[int | None, Query(ge=0)] = None,
) -> list[Dependent]:
    """The outputs of every scene made from the reference image (or set), directly or through others, that have a
    take in use: what another take of it puts out of date, each with what it then asks of the user again (asks), or
    null, and the image's other takes that keep it, put in use (kept_by). Each of those is asked of every scene, so
    ?newest= looks only at so many of them, the newest, and as many of those that most of what's in use was made from,
    and kept_by says nothing of the others."""
    return pipeline.asset_dependents(project_id, kind, asset_id, image=image, step=step, newest=newest)


@router.post(ASSET + "/takes", status_code=201, dependencies=[AssetFree, UploadRoom])
def upload_take(
    project_id: str, kind: AssetKind, asset_id: str, file: UploadFile, pipeline: PipelineDep, image: str | None = None
) -> Slot:
    """Save an image you made yourself (PNG, JPEG or WebP, kept as a PNG) as a new, selected take."""
    pipeline.upload_asset(project_id, kind, asset_id, file.file.read(), image=image)
    return pipeline.asset_slot(project_id, kind, asset_id, image=image)


@router.put(ASSET + "/selected", status_code=204, dependencies=[AssetFree])
def select_take(
    project_id: str, kind: AssetKind, asset_id: str, body: TakeChoice, pipeline: PipelineDep, image: str | None = None,
    step: str = REFERENCES,
) -> None:
    pipeline.select_asset_take(project_id, kind, asset_id, body.take, image=image, step=step)


@router.post(ASSET + "/accept", status_code=204, dependencies=[AssetFree])
def accept(
    project_id: str, kind: AssetKind, asset_id: str, pipeline: PipelineDep, image: str | None = None,
    step: str = REFERENCES,
) -> None:
    pipeline.accept_asset(project_id, kind, asset_id, image=image, step=step)


@router.put(ASSET + "/settings", status_code=204, dependencies=[AssetFree])
def set_settings(
    project_id: str, kind: AssetKind, asset_id: str, body: Annotated[dict[str, Any], Body()], pipeline: PipelineDep,
    step: str,
) -> None:
    """Set what the user sets on a bible entry's output, all of it at once, such as whether a location needs a set
    (?step=set, {"needed": false}: its shots are then drawn as without staging)."""
    pipeline.set_asset_settings(project_id, kind, asset_id, body, step=step)


@router.get(LOCATION_SET)
def get_set(project_id: str, location_id: str, pipeline: PipelineDep) -> Set | None:
    """The location's set in use, for a project staged in 3D: a simple 3D model of the place; null while it has none.
    Its status and takes are the asset routes' with ?step=set."""
    return pipeline.set_of(project_id, location_id)


@router.put(LOCATION_SET, status_code=204, dependencies=[LocationFree])
def edit_set(
    project_id: str, location_id: str, body: Set, pipeline: PipelineDep, take: int | None = None
) -> None:
    """Save a set changed by hand as a new take, in use. ?take= is the take it was changed from: with another in use by
    now, nothing is saved (409). Left out, it's saved over whichever is."""
    pipeline.edit_set(project_id, location_id, body, take=take)


@router.post(LOCATION_SET + "/check")
def check_set(
    project_id: str, location_id: str, body: Set, pipeline: PipelineDep, user: CurrentUserDep
) -> SetCheckOut:
    """What saving the set as it's sent (PUT) would do, for a client that has it changed by hand: what it would put out
    of date in every scene, why, about what making that again costs, and which take it would be saved over. Nothing is
    saved, so it can be asked while the location is worked on."""
    return SetCheckOut.of(pipeline.set_check(project_id, location_id, body, user_id=user.id))


@router.get(LOCATION_SET + "/parts")
def set_parts(project_id: str, location_id: str, pipeline: PipelineDep) -> LocationParts:
    """What there is to draw of the location's set in use, for a client that draws it itself: the room, the set's
    shapes and the pictures on its walls, and how it's lit, as a staging's /staging/parts says them. 409 while there's
    no set."""
    return pipeline.set_parts(project_id, location_id)


@router.get(LOCATION_SET + "/view", response_class=Response)
def set_view(
    project_id: str, location_id: str, pipeline: PipelineDep, scene: SceneNumber | None = None,
    image: str | None = None, size: Annotated[int, Query(ge=64, le=SET_VIEW_SIZE)] = SET_VIEW_SIZE,
) -> Response:
    """The set seen from straight above, as a PNG, the back wall at the top; with ?scene=, that scene's staging as
    it starts: its characters in their colours, the extras in grey. With ?image= instead (one of the location's
    reference images by its ID, main for the main one), the empty set from where the set says that image's camera
    stood, in the image's own shape; 404 for one the set has no camera of, 409 while it has no take. size: how long
    the picture's longer side is, in pixels."""
    return Response(pipeline.set_view(project_id, location_id, scene, image=image, size=size), media_type="image/png")


@router.put(ASSET + "/seed", status_code=204, dependencies=[AssetFree])
def set_seed(
    project_id: str, kind: AssetKind, asset_id: str, body: SeedChoice, pipeline: PipelineDep, image: str | None = None,
    step: str = REFERENCES,
) -> None:
    """Pin the seed of the reference image (or set), like a scene output's."""
    pipeline.set_asset_seed(project_id, kind, asset_id, body.seed, image=image, step=step)


@router.get(ASSET + "/file", response_class=FileResponse)
def take_file(
    project_id: str,
    kind: AssetKind,
    asset_id: str,
    pipeline: PipelineDep,
    image: str | None = None,
    take: int | None = None,
) -> FileResponse:
    return FileResponse(pipeline.asset_take_path(project_id, kind, asset_id, image=image, take=take))
