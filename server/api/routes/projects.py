"""Projects and their bible: characters, locations, props, voices and the model each step uses."""

from fastapi import APIRouter

from server.api.deps import Idle, PipelineDep
from server.api.schemas import (
    BibleEntryCreate,
    BibleEntryUpdate,
    ModelChoiceIn,
    ProjectCreate,
    ProjectSummary,
    ProjectUpdate,
    PropCreate,
    PropUpdate,
    VoiceChoice,
)
from server.production.models import Character, Location, Project, Prop

router = APIRouter(tags=["projects"])
PROJECT = "/projects/{project_id}"


@router.get("/projects")
def list_projects(pipeline: PipelineDep) -> list[ProjectSummary]:
    return [ProjectSummary(id=id_, title=title) for id_, title in pipeline.store.project_summaries()]


@router.post("/projects", status_code=201)
def create_project(body: ProjectCreate, pipeline: PipelineDep) -> Project:
    return pipeline.create_project(
        body.title, body.premise, style=body.style, aspect_ratio=body.aspect_ratio, project_id=body.id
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
