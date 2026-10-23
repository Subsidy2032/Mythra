"""Projects and their bible: characters, locations, props, voices and the model each step uses."""

from typing import Annotated

from fastapi import APIRouter, Form, UploadFile
from fastapi.responses import FileResponse

from server.api.deps import CurrentUserDep, Idle, PipelineDep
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
    VoiceChoice,
)
from server.production.models import Character, Location, ModelChoice, Project, Prop

router = APIRouter(tags=["projects"])
PROJECT = "/projects/{project_id}"


@router.get("/project-rules")
def project_rules() -> ProjectRulesOut:
    """Limits, accepted audio formats, model types and track kinds, for a form to check a project against before
    sending it."""
    return ProjectRulesOut.current()


@router.get("/projects")
def list_projects(pipeline: PipelineDep) -> list[ProjectSummary]:
    """Every project, newest first."""
    return [ProjectSummary(**summary._asdict()) for summary in pipeline.store.project_summaries()]


@router.post("/projects", status_code=201)
def create_project(body: ProjectCreate, pipeline: PipelineDep) -> Project:
    models = {model_type: ModelChoice(**choice.model_dump()) for model_type, choice in body.models.items()}
    return pipeline.create_project(
        body.title, body.premise, style=body.style, aspect_ratio=body.aspect_ratio, project_id=body.id, models=models
    )


@router.get(PROJECT)
def get_project(project_id: str, pipeline: PipelineDep) -> Project:
    return pipeline.load_project(project_id)


@router.patch(PROJECT, dependencies=[Idle])
def update_project(project_id: str, body: ProjectUpdate, pipeline: PipelineDep) -> Project:
    return pipeline.update_project(project_id, **body.model_dump())


@router.delete(PROJECT, status_code=204, dependencies=[Idle])
def delete_project(project_id: str, pipeline: PipelineDep) -> None:
    """Permanently delete the project: its bible, scenes, takes, media files and queued jobs."""
    pipeline.delete_project(project_id)


@router.post(PROJECT + "/characters", status_code=201, dependencies=[Idle])
def add_character(project_id: str, body: BibleEntryCreate, pipeline: PipelineDep) -> Character:
    return pipeline.add_character(project_id, body.name, body.description, character_id=body.id)


@router.patch(PROJECT + "/characters/{character_id}", dependencies=[Idle])
def update_character(project_id: str, character_id: str, body: BibleEntryUpdate, pipeline: PipelineDep) -> Character:
    return pipeline.update_character(project_id, character_id, name=body.name, description=body.description)


@router.put(PROJECT + "/characters/{character_id}/voices/{platform}", status_code=204, dependencies=[Idle])
def set_character_voice(
    project_id: str, character_id: str, platform: str, body: VoiceChoice, pipeline: PipelineDep
) -> None:
    pipeline.set_voice(project_id, character_id, platform, body.voice_id)


@router.put(PROJECT + "/narrator/voices/{platform}", status_code=204, dependencies=[Idle])
def set_narrator_voice(project_id: str, platform: str, body: VoiceChoice, pipeline: PipelineDep) -> None:
    pipeline.set_voice(project_id, None, platform, body.voice_id)


# A recording only becomes a voice with the speaker's permission (consent=true), recorded with the user's name.
Consent = Annotated[bool, Form()]


@router.put(PROJECT + "/characters/{character_id}/voice-sample", dependencies=[Idle])
def clone_character_voice(
    project_id: str, character_id: str, file: UploadFile, consent: Consent, pipeline: PipelineDep, user: CurrentUserDep
) -> ClonedVoiceOut:
    """Clone the character's voice from a recording of them (MP3, WAV, M4A, Ogg or FLAC, up to 10 MB), with the
    project's speech model, during the request. The new voice becomes their voice on its platform."""
    consent_by = user.username if consent else None
    cloned = pipeline.clone_voice(project_id, character_id, file.file.read(), consent_by=consent_by)
    return ClonedVoiceOut.of(cloned)


@router.put(PROJECT + "/narrator/voice-sample", dependencies=[Idle])
def clone_narrator_voice(
    project_id: str, file: UploadFile, consent: Consent, pipeline: PipelineDep, user: CurrentUserDep
) -> ClonedVoiceOut:
    """Clone the narrator's voice from a recording, like a character's."""
    consent_by = user.username if consent else None
    cloned = pipeline.clone_voice(project_id, None, file.file.read(), consent_by=consent_by)
    return ClonedVoiceOut.of(cloned)


@router.get(PROJECT + "/characters/{character_id}/voice-sample/file", response_class=FileResponse)
def character_voice_sample(project_id: str, character_id: str, pipeline: PipelineDep) -> FileResponse:
    return FileResponse(pipeline.voice_sample_path(project_id, character_id))


@router.get(PROJECT + "/narrator/voice-sample/file", response_class=FileResponse)
def narrator_voice_sample(project_id: str, pipeline: PipelineDep) -> FileResponse:
    return FileResponse(pipeline.voice_sample_path(project_id, None))


@router.post(PROJECT + "/locations", status_code=201, dependencies=[Idle])
def add_location(project_id: str, body: BibleEntryCreate, pipeline: PipelineDep) -> Location:
    return pipeline.add_location(project_id, body.name, body.description, location_id=body.id)


@router.patch(PROJECT + "/locations/{location_id}", dependencies=[Idle])
def update_location(project_id: str, location_id: str, body: BibleEntryUpdate, pipeline: PipelineDep) -> Location:
    return pipeline.update_location(project_id, location_id, name=body.name, description=body.description)


@router.post(PROJECT + "/props", status_code=201, dependencies=[Idle])
def add_prop(project_id: str, body: PropCreate, pipeline: PipelineDep) -> Prop:
    """A product, prop or logo. A must-match prop's reference image has to be uploaded; it's never generated."""
    return pipeline.add_prop(project_id, body.name, body.description, must_match=body.must_match, prop_id=body.id)


@router.patch(PROJECT + "/props/{prop_id}", dependencies=[Idle])
def update_prop(project_id: str, prop_id: str, body: PropUpdate, pipeline: PipelineDep) -> Prop:
    return pipeline.update_prop(project_id, prop_id, **body.model_dump())


@router.put(PROJECT + "/models/{step}", status_code=204, dependencies=[Idle])
def set_model(project_id: str, step: str, body: ModelChoiceIn, pipeline: PipelineDep) -> None:
    pipeline.set_model(project_id, step, body.platform, body.model_id)
