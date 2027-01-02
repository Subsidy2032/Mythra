"""Scenes, their status and script, and the takes of each step's output.

A slot is one step's output for the scene, a shot (?shot=), a sound effect in a shot (?shot=&effect=), or one of the
scene's places, by its location's ID (?location=), for the scene's staging there; without it, the place it's staged at,
where that's one (400 naming them when there are several).
"""

from typing import Annotated, Any
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, Form, Query, UploadFile
from fastapi.responses import FileResponse, Response

from server.api.deps import (
    CurrentUserDep,
    Editable,
    OutputFree,
    PipelineDep,
    QueueDep,
    SceneNumber,
    SceneRoom,
    UploadRoom,
    require_output_free,
)
from server.api.schemas import (
    ChangeRequest,
    CropRequest,
    Direction,
    Edges,
    SceneCreate,
    SceneCreated,
    SceneEdit,
    SceneLengthOut,
    SceneNumberingOut,
    ScenePlace,
    SceneSummaryOut,
    SeedChoice,
    StagingCheckOut,
    StagingIn,
    TakeChoice,
    TargetLength,
)
from server.production.dependents import Dependent
from server.production.editor import Timeline
from server.production.jobs import Job
from server.production.models import ChangeReferences, Cut, SceneState, Script, Slot
from server.production.parts import StagingParts
from server.production.pipeline import SHOT_VIEW_SIZE, CaptionFormat, SlotStatus, TakeFile
from server.production.staging import Staging
from server.production.steps.keyframe_step import FoundCrop
from server.production.steps.lipsync_step import FoundSpeaker
from server.production.target import Action
from server.production.uploads import MAX_SOUND_SECONDS, MEDIA_TYPES, MIN_SOUND_SECONDS

router = APIRouter(tags=["scenes"])
SCENES = "/projects/{project_id}/scenes"
SCENE = SCENES + "/{scene}"
SLOT = SCENE + "/slots/{step}"
# How long an uploaded take lasts, when the form says so rather than leaving it to the file: a length a sound can
# be kept with, up to the longest a file can hold. "nan" and "inf" are no length, and a take saved with one, or with
# 0 or less, failed the scene's next run.
GivenSeconds = Annotated[float | None, Form(ge=MIN_SOUND_SECONDS, le=MAX_SOUND_SECONDS, allow_inf_nan=False)]


@router.get(SCENES)
def list_scenes(project_id: str, pipeline: PipelineDep) -> list[SceneSummaryOut]:
    """Every scene with its script's summary and how many of its outputs are in each state."""
    return [SceneSummaryOut.of(summary) for summary in pipeline.scene_summaries(project_id)]


@router.get("/projects/{project_id}/numbering")
def numbering(project_id: str, pipeline: PipelineDep) -> list[SceneNumberingOut]:
    """Every scene in order, with its shots and their sound effects in its script's order: how people number them, a
    scene by its place among the scenes, a shot by its place in the script and an effect by its place in its shot, each
    from 1. Scene numbers and shot and effect IDs stay as they are, with gaps where things were deleted or rewritten,
    so they aren't shown. It reads only the scripts."""
    return [SceneNumberingOut.of(scene) for scene in pipeline.numbering(project_id)]


@router.post(SCENES, status_code=201, dependencies=[Editable, SceneRoom])
def new_scene(project_id: str, body: SceneCreate, pipeline: PipelineDep) -> SceneCreated:
    """Add a scene at the end of the story, or directly after another of the project's, or first."""
    after = body.after if "after" in body.model_fields_set else "end"
    return SceneCreated(number=pipeline.new_scene(project_id, body.direction, body.target_seconds, after=after))


@router.get(SCENE)
def get_scene(project_id: str, scene: SceneNumber, pipeline: PipelineDep) -> SceneState:
    return pipeline.load_scene(project_id, scene)


@router.delete(SCENE, status_code=204)
def delete_scene(project_id: str, scene: SceneNumber, pipeline: PipelineDep) -> None:
    """Move the scene to the project's trash with its takes and media files, and stop its jobs: 409 while one of its
    outputs, the whole film or a script is being made. It can be restored for a while (trash_days in /project-rules;
    see /projects/{id}/trash/scenes). Other scenes keep their numbers."""
    pipeline.delete_scene(project_id, scene)


@router.put(SCENE + "/place", status_code=204, dependencies=[Editable])
def move_scene(project_id: str, scene: SceneNumber, body: ScenePlace, pipeline: PipelineDep) -> None:
    """Move the scene in the story: directly after another of the project's, or first. It keeps its number,
    and people number the scenes by their places from then on. Only the whole film goes out of date, which is made again
    without a model."""
    pipeline.move_scene(project_id, scene, body.after)


@router.put(SCENE + "/direction", status_code=204, dependencies=[Editable])
def set_direction(project_id: str, scene: SceneNumber, body: Direction, pipeline: PipelineDep) -> None:
    pipeline.set_direction(project_id, scene, body.direction)


@router.put(SCENE + "/target-length", status_code=204, dependencies=[Editable])
def set_target_length(project_id: str, scene: SceneNumber, body: TargetLength, pipeline: PipelineDep) -> None:
    pipeline.set_target_seconds(project_id, scene, body.target_seconds)


@router.put(SCENE + "/edges", status_code=204, dependencies=[Editable])
def set_edges(project_id: str, scene: SceneNumber, body: Edges, pipeline: PipelineDep) -> None:
    """How the scene opens and ends: fading from and to black over its first and last shot, and black held before and
    after it. Only the subtitles and the assembled scene change."""
    pipeline.set_edges(project_id, scene, body.opening, body.ending)


@router.put(SCENE + "/cuts/{shot}", status_code=204, dependencies=[Editable])
def set_cut(project_id: str, scene: SceneNumber, shot: str, body: Cut, pipeline: PipelineDep) -> None:
    """How a shot begins after the one before it: a cut, a dissolve or a fade through black. Only the subtitles and the
    assembled scene change."""
    pipeline.set_cut(project_id, scene, shot, body)


@router.put(SCENE + "/editing", status_code=204, dependencies=[Editable])
def edit_scene(project_id: str, scene: SceneNumber, body: SceneEdit, pipeline: PipelineDep) -> None:
    """How the scene is put together, all of it at once, as its editor saves it: its transitions, where the music and
    ambience play, and for each shot's video take its trims, when its line and sound effects start and their levels.
    Only the subtitles and the assembled scene change, and the lip sync of a lip-synced line that moves. An edit that
    doesn't fit is refused (400) and nothing is saved."""
    pipeline.edit_scene(project_id, scene, body.editing)


@router.get(SCENE + "/timeline")
def scene_timeline(project_id: str, scene: SceneNumber, pipeline: PipelineDep) -> Timeline:
    """The scene along its timeline, for its editor: each shot's place and the takes it plays, its line and effects,
    the music and ambience, and what doesn't fit as it's edited now."""
    return pipeline.timeline(project_id, scene)


@router.get(SCENE + "/length")
def scene_length(project_id: str, scene: SceneNumber, pipeline: PipelineDep) -> SceneLengthOut:
    """How long the scene's shots run as planned, against its target length."""
    return SceneLengthOut.of(pipeline.scene_length(project_id, scene))


@router.get(SCENE + "/status")
def status(project_id: str, scene: SceneNumber, pipeline: PipelineDep) -> list[SlotStatus]:
    return pipeline.status(project_id, scene)


@router.get(SCENE + "/next")
def next_actions(project_id: str, scene: SceneNumber, pipeline: PipelineDep) -> list[Action]:
    """Every step and target that needs work and can run now."""
    return pipeline.next_actions(project_id, scene)


@router.get(SCENE + "/script")
def get_script(project_id: str, scene: SceneNumber, pipeline: PipelineDep) -> Script:
    return pipeline.script(project_id, scene)


@router.put(SCENE + "/script", status_code=204, dependencies=[Editable])
def edit_script(project_id: str, scene: SceneNumber, body: Script, pipeline: PipelineDep) -> None:
    """Save an edited script as a new take. Shots keep their IDs; shots without one get a new ID."""
    pipeline.edit_script(project_id, scene, body)


@router.get(SCENE + "/staging")
def get_staging(
    project_id: str, scene: SceneNumber, pipeline: PipelineDep, location: str | None = None
) -> Staging | None:
    """The scene's staging in use at one of its places (?location=; without it, the one it's staged at), for a project
    staged in 3D: where its people are in the place's set, and each staged shot's camera; null while it has none. Its
    takes are the staging slot's (/slots/staging)."""
    return pipeline.staging_of(project_id, scene, location)


def require_staging_free(project_id: str, scene: SceneNumber, body: StagingIn, queue: QueueDep) -> None:
    """Also refuse an edit of a scene's staging at the body's location while that one is being generated."""
    require_output_free(project_id, scene, "staging", queue, location=body.location)


@router.put(SCENE + "/staging", status_code=204, dependencies=[Depends(require_staging_free)])
def edit_staging(
    project_id: str, scene: SceneNumber, body: StagingIn, pipeline: PipelineDep, take: int | None = None
) -> None:
    """Save a staging changed by hand as a new take, in use, at the place it's of (its location). One that doesn't fit
    the scene (a character it doesn't place, someone outside the room, a staged shot without a camera) is refused with
    what's wrong, and so is one of a place the scene isn't staged at. ?take= is the take it was changed from: with
    another in use there by now, nothing is saved (409). Left out, it's saved over whichever is."""
    pipeline.edit_staging(project_id, scene, body, take=take)


@router.get(SCENE + "/staging/parts")
def staging_parts(
    project_id: str, scene: SceneNumber, pipeline: PipelineDep, location: str | None = None
) -> StagingParts:
    """What there is to draw of the scene's staging in use at one of its places (see GET .../staging), for a client that
    draws it itself: the room, the set's shapes, placed props and pictures on its walls, everyone who's in each staged
    shot, and how it's lit. 409 while there's no staging, or no set."""
    return pipeline.staging_parts(project_id, scene, location)


@router.post(SCENE + "/staging/check")
def check_staging(project_id: str, scene: SceneNumber, body: StagingIn, pipeline: PipelineDep) -> StagingCheckOut:
    """What saving the staging as it's sent (PUT) would do, for a client that has it changed by hand: what's wrong with
    it, what it would put out of date, and which take of its place's it would be saved over. Nothing is saved, so it
    can be asked while the scene is worked on."""
    problems, out_of_date, take = pipeline.staging_check(project_id, scene, body)
    return StagingCheckOut(problems=problems, out_of_date=out_of_date, take=take)


@router.get(SCENE + "/shots/{shot}/view", response_class=Response)
def shot_view(
    project_id: str, scene: SceneNumber, shot: str, pipeline: PipelineDep,
    size: Annotated[int | None, Query(ge=64, le=SHOT_VIEW_SIZE)] = None,
) -> Response:
    """A staged shot's view as a PNG: its location's set from its camera, its characters as plain figures in their
    colours where the staging places them, and the extras in grey. For checking the staging before paying for
    anything drawn from it. size: how long the picture's longer side is, in pixels; as large as a plate is drawn from
    without it."""
    return Response(pipeline.shot_view(project_id, scene, shot, size=size), media_type="image/png")


@router.get(SLOT)
def get_slot(
    project_id: str,
    scene: SceneNumber,
    step: str,
    pipeline: PipelineDep,
    shot: str | None = None,
    effect: str | None = None,
    location: str | None = None,
) -> Slot:
    return pipeline.slot(project_id, scene, step, shot=shot, effect=effect, location=location)


@router.post(SLOT + "/takes", status_code=201, dependencies=[OutputFree, UploadRoom])
def upload_take(
    project_id: str,
    scene: SceneNumber,
    step: str,
    file: UploadFile,
    pipeline: PipelineDep,
    duration_seconds: GivenSeconds = None,
    shot: str | None = None,
    effect: str | None = None,
) -> Slot:
    """Save a file you made yourself as a new, selected take, once it's read as what the step makes (400 when it
    isn't, see upload_extensions in GET /project-rules). A sound's duration_seconds is read from the file when it isn't
    given; one that's given is a length a sound can have (422 otherwise, see GivenSeconds)."""
    pipeline.upload(
        project_id, scene, step, file.file.read(), shot=shot, effect=effect, duration_seconds=duration_seconds
    )
    return pipeline.slot(project_id, scene, step, shot=shot, effect=effect)


@router.post(SLOT + "/crops", status_code=201, dependencies=[OutputFree, UploadRoom])
def crop_take(
    project_id: str, scene: SceneNumber, step: str, body: CropRequest, pipeline: PipelineDep, shot: str | None = None
) -> Slot:
    """Cut one of a shot's keyframe or end frame takes where the crop is drawn, as a new take in use, without a
    model."""
    pipeline.crop_take(project_id, scene, step, body.take, body.crop, shot=shot)
    return pipeline.slot(project_id, scene, step, shot=shot)


@router.post(SLOT + "/changes", status_code=202)
def change_take(
    project_id: str,
    scene: SceneNumber,
    step: str,
    body: ChangeRequest,
    pipeline: PipelineDep,
    queue: QueueDep,
    user: CurrentUserDep,
    shot: str | None = None,
    effect: str | None = None,
    location: str | None = None,
) -> Job:
    """Queue a new take of an image or video output, made from one of its takes changed as described, with takes of
    other images as references; or of the script, the shots chosen rewritten by the text model. It's in use once
    made."""
    action = pipeline.change_action(
        project_id, scene, step, body.take, shot=shot, effect=effect, location=location, references=body.references,
        change=body.change, shots=body.shots, keep_as_rule=body.keep_as_rule, if_current=body.if_current,
    )
    return queue.enqueue_change(
        project_id, action, body.take, body.change, references=body.references, shots=body.shots,
        keep_as_rule=body.keep_as_rule, if_current=body.if_current, user_id=user.id,
    )


@router.get(SLOT + "/change-references")
def change_references(
    project_id: str,
    scene: SceneNumber,
    step: str,
    pipeline: PipelineDep,
    shot: str | None = None,
    effect: str | None = None,
    location: str | None = None,
) -> ChangeReferences:
    """The images a change of one of the output's takes can send as references: by take, those it was made from,
    suggested first; and the take in use of each of the bible's reference images and the scene's keyframes and end
    frames."""
    return pipeline.change_references(project_id, scene, step, shot=shot, effect=effect, location=location)


@router.get(SLOT + "/dependents")
def dependents(
    project_id: str,
    scene: SceneNumber,
    step: str,
    pipeline: PipelineDep,
    shot: str | None = None,
    effect: str | None = None,
    location: str | None = None,
) -> list[Dependent]:
    """The scene's outputs made from this one, directly or through others, that have a take in use: what another take
    of it puts out of date, each with what it then asks of the user again (asks), or null, and the output's other
    takes that keep it, put in use (kept_by)."""
    return pipeline.dependents(project_id, scene, step, shot=shot, effect=effect, location=location)


@router.get(SCENE + "/slots/lipsync/speaker")
def found_speaker(project_id: str, scene: SceneNumber, shot: str, pipeline: PipelineDep) -> FoundSpeaker:
    """Where lip sync finds a dialogue shot's speaker on the picture they'd be marked on (its keyframe in use, or its
    video's first frame), by their reference images, as it does in each frame of the video when they aren't marked."""
    return pipeline.found_speaker(project_id, scene, shot)


@router.get(SCENE + "/slots/keyframe/crop")
def found_crop(project_id: str, scene: SceneNumber, shot: str, pipeline: PipelineDep) -> FoundCrop:
    """Where a cropped shot's keyframe is placed on the keyframe it's cropped from (the matched shot's, in use) around
    the shot's characters, found by their reference images, as a run places it when the user hasn't drawn it. 400 for
    a shot that isn't cropped."""
    return pipeline.found_crop(project_id, scene, shot)


@router.put(SLOT + "/selected", status_code=204, dependencies=[OutputFree])
def select_take(
    project_id: str,
    scene: SceneNumber,
    step: str,
    body: TakeChoice,
    pipeline: PipelineDep,
    shot: str | None = None,
    effect: str | None = None,
    location: str | None = None,
) -> None:
    pipeline.select_take(project_id, scene, step, body.take, shot=shot, effect=effect, location=location)


@router.post(SLOT + "/accept", status_code=204, dependencies=[OutputFree])
def accept(
    project_id: str,
    scene: SceneNumber,
    step: str,
    pipeline: PipelineDep,
    shot: str | None = None,
    effect: str | None = None,
    location: str | None = None,
) -> None:
    """Keep the selected take even though its inputs changed, so it's no longer stale."""
    pipeline.accept(project_id, scene, step, shot=shot, effect=effect, location=location)


@router.put(SLOT + "/seed", status_code=204, dependencies=[OutputFree])
def set_seed(
    project_id: str,
    scene: SceneNumber,
    step: str,
    body: SeedChoice,
    pipeline: PipelineDep,
    shot: str | None = None,
    effect: str | None = None,
    location: str | None = None,
) -> None:
    """Pin the seed every run of the output uses (its model must take one), or with null, pick a new one each run.
    Changing it makes the output stale."""
    pipeline.set_seed(project_id, scene, step, body.seed, shot=shot, effect=effect, location=location)


@router.put(SLOT + "/settings", status_code=204, dependencies=[OutputFree])
def set_settings(
    project_id: str,
    scene: SceneNumber,
    step: str,
    body: Annotated[dict[str, Any], Body()],
    pipeline: PipelineDep,
    shot: str | None = None,
    effect: str | None = None,
    location: str | None = None,
) -> None:
    """Set what the user sets on the output for its model, all of it at once (the step's `settings` in
    GET /project-rules), such as lip sync's speaker. A change makes a take made from others stale."""
    pipeline.set_settings(project_id, scene, step, body, shot=shot, effect=effect, location=location)


@router.get(SLOT + "/file", response_class=FileResponse)
def take_file(
    project_id: str,
    scene: SceneNumber,
    step: str,
    pipeline: PipelineDep,
    shot: str | None = None,
    effect: str | None = None,
    take: int | None = None,
    download: bool = False,
    format: CaptionFormat | None = None,
) -> Response:
    """A media take's file, the selected take by default. Script takes have no file; their content is in the slot.
    download=true has the browser save it, named after the project (its title where its ID can't say it) and scene;
    format=srt converts captions to SubRip."""
    file = pipeline.take_file(project_id, scene, step, shot=shot, effect=effect, take=take, format=format)
    return take_response(file, download)


def take_response(file: TakeFile, download: bool) -> Response:
    """A take's file as it's sent: download has the browser save it under its name."""
    headers = {"Content-Disposition": saved_as(file)} if download else None
    if file.path is not None:
        return FileResponse(file.path, media_type=MEDIA_TYPES.get(file.path.suffix), headers=headers)
    return Response(file.data, media_type=file.media_type, headers=headers)


def saved_as(file: TakeFile) -> str:
    """What Content-Disposition says to have a browser save a take's file under its name (RFC 6266). A name made of
    IDs needs no quoting beyond the quotes. One that starts with the project's title goes percent-encoded as
    filename*, since a header can't hold its letters, after the name in IDs for a client that reads only filename."""
    plain = f'attachment; filename="{file.plain_filename}"'
    if file.filename == file.plain_filename:
        return plain
    return f"{plain}; filename*=utf-8''{quote(file.filename, safe='')}"
