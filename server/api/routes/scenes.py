"""Scenes, their status and script, and the takes of each step's output.

A slot is one step's output for the scene, a shot (?shot=) or a sound effect in a shot (?shot=&effect=).
"""

from typing import Annotated

from fastapi import APIRouter, Form, UploadFile
from fastapi.responses import FileResponse, Response

from server.api.deps import Idle, PipelineDep
from server.api.schemas import (
    ActionOut,
    Direction,
    Edges,
    SceneCreate,
    SceneCreated,
    SceneLengthOut,
    SceneSummaryOut,
    SeedChoice,
    SlotStatusOut,
    TakeChoice,
    TargetLength,
)
from server.production.models import Cut, SceneState, Script, Slot, SpeakerMark
from server.production.pipeline import CaptionFormat

router = APIRouter(tags=["scenes"])
SCENES = "/projects/{project_id}/scenes"
SCENE = SCENES + "/{scene}"
SLOT = SCENE + "/slots/{step}"


@router.get(SCENES)
def list_scenes(project_id: str, pipeline: PipelineDep) -> list[SceneSummaryOut]:
    """Every scene with its script's summary and how many of its outputs are in each state."""
    return [SceneSummaryOut.of(summary) for summary in pipeline.scene_summaries(project_id)]


@router.post(SCENES, status_code=201, dependencies=[Idle])
def new_scene(project_id: str, body: SceneCreate, pipeline: PipelineDep) -> SceneCreated:
    return SceneCreated(number=pipeline.new_scene(project_id, body.direction, body.target_seconds))


@router.get(SCENE)
def get_scene(project_id: str, scene: int, pipeline: PipelineDep) -> SceneState:
    return pipeline.load_scene(project_id, scene)


@router.delete(SCENE, status_code=204, dependencies=[Idle])
def delete_scene(project_id: str, scene: int, pipeline: PipelineDep) -> None:
    """Permanently delete the scene with its takes, media files and queued jobs. Other scenes keep their numbers."""
    pipeline.delete_scene(project_id, scene)


@router.put(SCENE + "/direction", status_code=204, dependencies=[Idle])
def set_direction(project_id: str, scene: int, body: Direction, pipeline: PipelineDep) -> None:
    pipeline.set_direction(project_id, scene, body.direction)


@router.put(SCENE + "/target-length", status_code=204, dependencies=[Idle])
def set_target_length(project_id: str, scene: int, body: TargetLength, pipeline: PipelineDep) -> None:
    pipeline.set_target_seconds(project_id, scene, body.target_seconds)


@router.put(SCENE + "/edges", status_code=204, dependencies=[Idle])
def set_edges(project_id: str, scene: int, body: Edges, pipeline: PipelineDep) -> None:
    """How the scene opens and ends: fading from and to black over its first and last shot, and black held before and
    after it. Only the subtitles and the assembled scene change."""
    pipeline.set_edges(project_id, scene, body.opening, body.ending)


@router.put(SCENE + "/cuts/{shot}", status_code=204, dependencies=[Idle])
def set_cut(project_id: str, scene: int, shot: str, body: Cut, pipeline: PipelineDep) -> None:
    """How a shot begins after the one before it: a cut, a dissolve or a fade through black. Only the subtitles and the
    assembled scene change."""
    pipeline.set_cut(project_id, scene, shot, body)


@router.get(SCENE + "/length")
def scene_length(project_id: str, scene: int, pipeline: PipelineDep) -> SceneLengthOut:
    """How long the scene's shots run as planned, against its target length."""
    return SceneLengthOut.of(pipeline.scene_length(project_id, scene))


@router.get(SCENE + "/status")
def status(project_id: str, scene: int, pipeline: PipelineDep) -> list[SlotStatusOut]:
    return [SlotStatusOut.of(slot_status) for slot_status in pipeline.status(project_id, scene)]


@router.get(SCENE + "/next")
def next_actions(project_id: str, scene: int, pipeline: PipelineDep) -> list[ActionOut]:
    """Every step and target that needs work and can run now."""
    return [ActionOut.of(action) for action in pipeline.next_actions(project_id, scene)]


@router.get(SCENE + "/script")
def get_script(project_id: str, scene: int, pipeline: PipelineDep) -> Script:
    return pipeline.script(project_id, scene)


@router.put(SCENE + "/script", status_code=204, dependencies=[Idle])
def edit_script(project_id: str, scene: int, body: Script, pipeline: PipelineDep) -> None:
    """Save an edited script as a new take. Shots keep their IDs; shots without one get a new ID."""
    pipeline.edit_script(project_id, scene, body)


@router.get(SLOT)
def get_slot(
    project_id: str, scene: int, step: str, pipeline: PipelineDep, shot: str | None = None, effect: str | None = None
) -> Slot:
    return pipeline.slot(project_id, scene, step, shot=shot, effect=effect)


@router.post(SLOT + "/takes", status_code=201, dependencies=[Idle])
def upload_take(
    project_id: str,
    scene: int,
    step: str,
    file: UploadFile,
    pipeline: PipelineDep,
    duration_seconds: Annotated[float | None, Form()] = None,
    shot: str | None = None,
    effect: str | None = None,
) -> Slot:
    """Save a file you made yourself as a new, selected take. A voice take's duration_seconds is read from the file
    when it isn't given."""
    pipeline.upload(
        project_id, scene, step, file.file.read(), shot=shot, effect=effect, duration_seconds=duration_seconds
    )
    return pipeline.slot(project_id, scene, step, shot=shot, effect=effect)


@router.put(SLOT + "/selected", status_code=204, dependencies=[Idle])
def select_take(
    project_id: str,
    scene: int,
    step: str,
    body: TakeChoice,
    pipeline: PipelineDep,
    shot: str | None = None,
    effect: str | None = None,
) -> None:
    pipeline.select_take(project_id, scene, step, body.take, shot=shot, effect=effect)


@router.post(SLOT + "/accept", status_code=204, dependencies=[Idle])
def accept(
    project_id: str, scene: int, step: str, pipeline: PipelineDep, shot: str | None = None, effect: str | None = None
) -> None:
    """Keep the selected take even though its inputs changed, so it's no longer stale."""
    pipeline.accept(project_id, scene, step, shot=shot, effect=effect)


@router.put(SLOT + "/seed", status_code=204, dependencies=[Idle])
def set_seed(
    project_id: str,
    scene: int,
    step: str,
    body: SeedChoice,
    pipeline: PipelineDep,
    shot: str | None = None,
    effect: str | None = None,
) -> None:
    """Pin the seed every run of the output uses (its model must take one), or with null, pick a new one each run.
    Changing it makes the output stale."""
    pipeline.set_seed(project_id, scene, step, body.seed, shot=shot, effect=effect)


@router.put(SLOT + "/speaker", status_code=204, dependencies=[Idle])
def mark_speaker(project_id: str, scene: int, step: str, shot: str, body: SpeakerMark, pipeline: PipelineDep) -> None:
    """Mark where the speaker's face is on the shot's keyframe, for a step that takes it (lip sync, which can't run
    without it): x and y as fractions of the image's width and height from its top left, on the keyframe take in use
    (keyframe). Moving it makes a take made from another stale."""
    pipeline.mark_speaker(project_id, scene, step, body, shot=shot)


@router.get(SLOT + "/file", response_class=FileResponse)
def take_file(
    project_id: str,
    scene: int,
    step: str,
    pipeline: PipelineDep,
    shot: str | None = None,
    effect: str | None = None,
    take: int | None = None,
    download: bool = False,
    format: CaptionFormat | None = None,
) -> Response:
    """A media take's file, the selected take by default. Script takes have no file; their content is in the slot.
    download=true has the browser save it, named after the project and scene; format=srt converts captions to
    SubRip."""
    file = pipeline.take_file(project_id, scene, step, shot=shot, effect=effect, take=take, format=format)
    if file.path is not None:
        return FileResponse(file.path, filename=file.filename if download else None)
    # The name is made from IDs, so it needs no quoting beyond the quotes.
    headers = {"Content-Disposition": f'attachment; filename="{file.filename}"'} if download else None
    return Response(file.data, media_type=file.media_type, headers=headers)
