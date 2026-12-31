"""Projects and their bible: characters, locations, props, voices, and the model and seed each step uses."""

from typing import Annotated

from fastapi import APIRouter, Form, UploadFile
from fastapi.responses import FileResponse

from server.api.deps import (
    CharacterFree,
    CurrentUserDep,
    Editable,
    LocationFree,
    PipelineDep,
    ProjectRoom,
    PropFree,
    UploadRoom,
)
from server.api.schemas import (
    BibleEntryCreate,
    BibleEntryUpdate,
    ClonedVoiceOut,
    ModelChoiceIn,
    ProjectCreate,
    ProjectRulesOut,
    ProjectSummary,
    ProjectUpdate,
    PropCreate,
    PropUpdate,
    ScriptUseOut,
    SeedChoice,
    ShotReferencesOut,
    ShotReferencesRequest,
    StepModelOut,
    VoiceChoice,
)
from server.constants.ai_platforms import ModelType
from server.deployment.demo import DemoLimitError, guest_id_suffix
from server.production.models import Character, Location, ModelChoice, Project, Prop, Shot
from server.production.uploads import MEDIA_TYPES
from server.production.workflow import workflow_files

router = APIRouter(tags=["projects"])
PROJECT = "/projects/{project_id}"


@router.get("/project-rules")
def project_rules() -> ProjectRulesOut:
    """Limits, accepted audio formats, model types and track kinds, for a form to check a project against before
    sending it, and the steps and the states an output can be in, with the labels a client shows for them."""
    return ProjectRulesOut.current()


@router.get("/projects")
def list_projects(pipeline: PipelineDep, user: CurrentUserDep) -> list[ProjectSummary]:
    """Every project, newest first; for a guest of a demo, the projects they created."""
    files = workflow_files()
    return [
        ProjectSummary(**summary._asdict(), workflow_name=files[summary.workflow].name if summary.workflow in files
                       else summary.workflow)
        for summary in pipeline.store.project_summaries(owner_id=user.id if user.guest else None)
    ]


@router.post("/projects", status_code=201, dependencies=[ProjectRoom])
def create_project(body: ProjectCreate, pipeline: PipelineDep, user: CurrentUserDep) -> Project:
    """A project owned by the user. Its ID, made from the title, gets a number when a project of another title or a
    deleted one has it; a guest's ends with a random suffix instead, so guests' titles never clash. A guest can't give
    an ID of their own: the refusal of one that's taken would tell them of someone else's project, so any is refused,
    before it's looked up."""
    if user.guest and body.id is not None:
        raise DemoLimitError('A project\'s ID is made from its title in this demo. Leave out the "id".')
    models = {model_type: ModelChoice(**choice.model_dump()) for model_type, choice in body.models.items()}
    return pipeline.create_project(
        body.title,
        body.premise,
        style=body.style,
        aspect_ratio=body.aspect_ratio,
        loudness=body.loudness,
        project_id=body.id,
        models=models,
        seeds=body.seeds,
        workflow=body.workflow,
        workflow_choices=body.workflow_choices,
        owner_id=user.id,
        new_id_suffix=guest_id_suffix if user.guest else None,
    )


@router.get(PROJECT)
def get_project(project_id: str, pipeline: PipelineDep) -> Project:
    return pipeline.load_project(project_id)


@router.get(PROJECT + "/script-uses")
def script_uses(project_id: str, pipeline: PipelineDep) -> list[ScriptUseOut]:
    """What the scenes' scripts use of the project, each with the scenes whose script uses it: deleting it, or using
    a track as another kind, makes those scripts stale, and those of the scenes in the trash (trashed) once they're
    restored."""
    return [
        ScriptUseOut(kind=use.kind, id=use.id, image=use.image, as_kind=use.as_kind, scenes=used_by.scenes,
                     trashed=used_by.trashed)
        for use, used_by in pipeline.script_uses(project_id)
    ]


@router.post(PROJECT + "/shot-references")
def shot_references(project_id: str, body: ShotReferencesRequest, pipeline: PipelineDep) -> ShotReferencesOut:
    """Which reference images shots would send their keyframe and video, such as those of a script being edited:
    every image of what each shows, most important first, with the steps whose models take it. Nothing is saved."""
    shots = [Shot(visual="", **shot.model_dump()) for shot in body.shots]
    return ShotReferencesOut.of(pipeline.shot_references(project_id, shots))


@router.patch(PROJECT, dependencies=[Editable])
def update_project(project_id: str, body: ProjectUpdate, pipeline: PipelineDep) -> Project:
    return pipeline.update_project(project_id, **body.model_dump())


@router.delete(PROJECT, status_code=204)
def delete_project(project_id: str, pipeline: PipelineDep) -> None:
    """Move the project to the trash (GET /trash/projects), where it can be restored until its time is up, and stop its
    jobs. A demo's guest's is deleted for good at once. Refused (409) while anything in it is being made."""
    pipeline.delete_project(project_id)


@router.post(PROJECT + "/characters", status_code=201, dependencies=[Editable])
def add_character(project_id: str, body: BibleEntryCreate, pipeline: PipelineDep) -> Character:
    return pipeline.add_character(project_id, body.name, body.description, character_id=body.id)


@router.patch(PROJECT + "/characters/{character_id}", dependencies=[Editable])
def update_character(project_id: str, character_id: str, body: BibleEntryUpdate, pipeline: PipelineDep) -> Character:
    return pipeline.update_character(project_id, character_id, name=body.name, description=body.description)


@router.put(PROJECT + "/characters/{character_id}/seed", status_code=204, dependencies=[Editable])
def set_character_seed(project_id: str, character_id: str, body: SeedChoice, pipeline: PipelineDep) -> None:
    """Set the seed of the character's reference images, over the project's image seed, or with null, use that."""
    pipeline.set_entry_seed(project_id, "character", character_id, body.seed)


@router.put(PROJECT + "/characters/{character_id}/voices/{platform}", status_code=204, dependencies=[Editable])
def set_character_voice(
    project_id: str, character_id: str, platform: str, body: VoiceChoice, pipeline: PipelineDep
) -> None:
    pipeline.set_voice(project_id, character_id, platform, body.voice_id)


@router.put(PROJECT + "/narrator/voices/{platform}", status_code=204, dependencies=[Editable])
def set_narrator_voice(project_id: str, platform: str, body: VoiceChoice, pipeline: PipelineDep) -> None:
    pipeline.set_voice(project_id, None, platform, body.voice_id)


# A recording only becomes a voice with the speaker's permission (consent=true), recorded with the user's name.
Consent = Annotated[bool, Form()]


@router.put(PROJECT + "/characters/{character_id}/voice-sample", dependencies=[Editable, UploadRoom])
def clone_character_voice(
    project_id: str, character_id: str, file: UploadFile, consent: Consent, pipeline: PipelineDep, user: CurrentUserDep
) -> ClonedVoiceOut:
    """Clone the character's voice from a recording of them (MP3, WAV, M4A, Ogg or FLAC, up to 10 MB), with the
    project's speech model, during the request. The new voice becomes their voice on its platform."""
    consent_by = user.username if consent else None
    cloned = pipeline.clone_voice(project_id, character_id, file.file.read(), consent_by=consent_by)
    return ClonedVoiceOut.of(cloned)


@router.put(PROJECT + "/narrator/voice-sample", dependencies=[Editable, UploadRoom])
def clone_narrator_voice(
    project_id: str, file: UploadFile, consent: Consent, pipeline: PipelineDep, user: CurrentUserDep
) -> ClonedVoiceOut:
    """Clone the narrator's voice from a recording, like a character's."""
    consent_by = user.username if consent else None
    cloned = pipeline.clone_voice(project_id, None, file.file.read(), consent_by=consent_by)
    return ClonedVoiceOut.of(cloned)


@router.get(PROJECT + "/characters/{character_id}/voice-sample/file", response_class=FileResponse)
def character_voice_sample(project_id: str, character_id: str, pipeline: PipelineDep) -> FileResponse:
    path = pipeline.voice_sample_path(project_id, character_id)
    return FileResponse(path, media_type=MEDIA_TYPES.get(path.suffix))


@router.get(PROJECT + "/narrator/voice-sample/file", response_class=FileResponse)
def narrator_voice_sample(project_id: str, pipeline: PipelineDep) -> FileResponse:
    path = pipeline.voice_sample_path(project_id, None)
    return FileResponse(path, media_type=MEDIA_TYPES.get(path.suffix))


@router.delete(PROJECT + "/characters/{character_id}", status_code=204, dependencies=[CharacterFree])
def delete_character(project_id: str, character_id: str, pipeline: PipelineDep) -> None:
    """Delete the character with its reference images and voice recording. Scripts that use it go stale (see
    /script-uses)."""
    pipeline.delete_entry(project_id, "character", character_id)


@router.post(PROJECT + "/locations", status_code=201, dependencies=[Editable])
def add_location(project_id: str, body: BibleEntryCreate, pipeline: PipelineDep) -> Location:
    return pipeline.add_location(project_id, body.name, body.description, location_id=body.id)


@router.patch(PROJECT + "/locations/{location_id}", dependencies=[Editable])
def update_location(project_id: str, location_id: str, body: BibleEntryUpdate, pipeline: PipelineDep) -> Location:
    return pipeline.update_location(project_id, location_id, name=body.name, description=body.description)


@router.put(PROJECT + "/locations/{location_id}/seed", status_code=204, dependencies=[Editable])
def set_location_seed(project_id: str, location_id: str, body: SeedChoice, pipeline: PipelineDep) -> None:
    """Set the seed of the location's reference images, like a character's."""
    pipeline.set_entry_seed(project_id, "location", location_id, body.seed)


@router.delete(PROJECT + "/locations/{location_id}", status_code=204, dependencies=[LocationFree])
def delete_location(project_id: str, location_id: str, pipeline: PipelineDep) -> None:
    """Delete the location with its reference images; see delete_entry."""
    pipeline.delete_entry(project_id, "location", location_id)


@router.post(PROJECT + "/props", status_code=201, dependencies=[Editable])
def add_prop(project_id: str, body: PropCreate, pipeline: PipelineDep) -> Prop:
    """A product, prop or logo. A must-match prop's reference image has to be uploaded; it's never generated."""
    return pipeline.add_prop(project_id, body.name, body.description, must_match=body.must_match, prop_id=body.id)


@router.patch(PROJECT + "/props/{prop_id}", dependencies=[Editable])
def update_prop(project_id: str, prop_id: str, body: PropUpdate, pipeline: PipelineDep) -> Prop:
    return pipeline.update_prop(project_id, prop_id, **body.model_dump())


@router.put(PROJECT + "/props/{prop_id}/seed", status_code=204, dependencies=[Editable])
def set_prop_seed(project_id: str, prop_id: str, body: SeedChoice, pipeline: PipelineDep) -> None:
    """Set the seed of the prop's reference images, like a character's; a must-match prop takes none."""
    pipeline.set_entry_seed(project_id, "prop", prop_id, body.seed)


@router.delete(PROJECT + "/props/{prop_id}", status_code=204, dependencies=[PropFree])
def delete_prop(project_id: str, prop_id: str, pipeline: PipelineDep) -> None:
    """Delete the prop with its reference images; see delete_entry."""
    pipeline.delete_entry(project_id, "prop", prop_id)


@router.get(PROJECT + "/models")
def step_models(project_id: str, pipeline: PipelineDep) -> list[StepModelOut]:
    """The model each step of the project's workflow would call if it ran now, in the workflow's order: the one saved
    for it, or without one, its type's default. Each says why the step can't run it here, if it can't, as GET /models
    says it (see Models in docs/api.md). Nothing is run to find out."""
    return [StepModelOut.of(each) for each in pipeline.step_models(project_id)]


@router.put(PROJECT + "/models/{step}", status_code=204, dependencies=[Editable])
def set_model(project_id: str, step: str, body: ModelChoiceIn, pipeline: PipelineDep) -> None:
    pipeline.set_model(project_id, step, body.platform, body.model_id)


@router.put(PROJECT + "/seeds/{model_type}", status_code=204, dependencies=[Editable])
def set_project_seed(project_id: str, model_type: ModelType, body: SeedChoice, pipeline: PipelineDep) -> None:
    """Set the seed of every output made by a model of the type, unless its entry or the output has its own, or with
    null, a new one each run. Outputs that use it go stale."""
    pipeline.set_project_seed(project_id, model_type, body.seed)
