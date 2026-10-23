"""A project's documents (a brief, brand guidelines) and its own tracks: music, sound effects and ambience."""

from typing import Annotated

from fastapi import APIRouter, Form, UploadFile
from fastapi.responses import FileResponse

from server.api.deps import Idle, PipelineDep
from server.api.schemas import DocumentCreate, DocumentUpdate, TrackUpdate
from server.production.models import AssetKind, Document, Id, Owner, Track, TrackKind
from server.production.pipeline import Keep

router = APIRouter(tags=["documents and tracks"])
PROJECT = "/projects/{project_id}"


@router.post(PROJECT + "/documents", status_code=201, dependencies=[Idle])
def add_document(project_id: str, body: DocumentCreate, pipeline: PipelineDep) -> Document:
    """Text the script step and suggestions follow (plain text or Markdown); changing it makes scripts stale."""
    return pipeline.add_document(project_id, body.name, body.text, document_id=body.id)


@router.patch(PROJECT + "/documents/{document_id}", dependencies=[Idle])
def update_document(project_id: str, document_id: str, body: DocumentUpdate, pipeline: PipelineDep) -> Document:
    return pipeline.update_document(project_id, document_id, **body.model_dump())


@router.delete(PROJECT + "/documents/{document_id}", status_code=204, dependencies=[Idle])
def delete_document(project_id: str, document_id: str, pipeline: PipelineDep) -> None:
    pipeline.delete_document(project_id, document_id)


@router.post(PROJECT + "/tracks", status_code=201, dependencies=[Idle])
def add_track(
    project_id: str,
    name: Annotated[str, Form()],
    file: UploadFile,
    pipeline: PipelineDep,
    description: Annotated[str, Form()] = "",
    kind: Annotated[TrackKind, Form()] = "music",
    owner_kind: Annotated[AssetKind | None, Form()] = None,
    owner_id: Annotated[Id | None, Form()] = None,
) -> Track:
    """Audio of the project's own (MP3, WAV, M4A, Ogg or FLAC, up to 30 MB) that scenes reuse: music, a sound effect
    or ambience. It can belong to a character, location or prop (owner_kind and owner_id), or to the whole project."""
    if (owner_kind is None) != (owner_id is None):
        raise ValueError("Give both owner_kind and owner_id, or neither")
    owner = None if owner_kind is None or owner_id is None else Owner(kind=owner_kind, id=owner_id)
    return pipeline.add_track(project_id, name, file.file.read(), description=description, kind=kind, owner=owner)


@router.patch(PROJECT + "/tracks/{track_id}", dependencies=[Idle])
def update_track(project_id: str, track_id: str, body: TrackUpdate, pipeline: PipelineDep) -> Track:
    """Rename or describe a track, change its kind, or what it belongs to. Scenes whose script uses it as another
    kind go stale until the script is redone."""
    owner = body.owner if "owner" in body.model_fields_set else Keep.KEEP
    return pipeline.update_track(
        project_id, track_id, name=body.name, description=body.description, kind=body.kind, owner=owner
    )


@router.put(PROJECT + "/tracks/{track_id}/file", dependencies=[Idle])
def replace_track_file(project_id: str, track_id: str, file: UploadFile, pipeline: PipelineDep) -> Track:
    """Give the track other audio, keeping its ID; scenes that copied the old audio go stale."""
    return pipeline.replace_track_file(project_id, track_id, file.file.read())


@router.delete(PROJECT + "/tracks/{track_id}", status_code=204, dependencies=[Idle])
def delete_track(project_id: str, track_id: str, pipeline: PipelineDep) -> None:
    """Delete the track and its file. Scenes that already use it as music keep their copy."""
    pipeline.delete_track(project_id, track_id)


@router.get(PROJECT + "/tracks/{track_id}/file", response_class=FileResponse)
def track_file(project_id: str, track_id: str, pipeline: PipelineDep) -> FileResponse:
    return FileResponse(pipeline.track_path(project_id, track_id))
