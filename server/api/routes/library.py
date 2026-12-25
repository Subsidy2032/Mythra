"""A project's documents (a brief, brand guidelines), its rules, its own tracks (music, sound effects and ambience)
and its graphics (logos and end cards)."""

from typing import Annotated

from fastapi import APIRouter, Form, UploadFile
from fastapi.responses import FileResponse

from server.api.deps import Editable, PipelineDep, UploadRoom
from server.api.schemas import DocumentCreate, DocumentUpdate, GraphicUpdate, RulesUpdate, TrackUpdate
from server.production.models import AssetKind, Document, Graphic, Id, Owner, Track, TrackKind
from server.production.pipeline import Keep
from server.production.uploads import MEDIA_TYPES

router = APIRouter(tags=["documents, tracks and graphics"])
PROJECT = "/projects/{project_id}"


@router.put(PROJECT + "/rules", dependencies=[Editable])
def set_rules(project_id: str, body: RulesUpdate, pipeline: PipelineDep) -> list[str]:
    """Replace the project's rules, which every script written or changed from now on keeps to; scripts already
    written stay as they are. Returns them as kept, each without the space around it."""
    return pipeline.set_rules(project_id, body.rules)


@router.post(PROJECT + "/documents", status_code=201, dependencies=[Editable])
def add_document(project_id: str, body: DocumentCreate, pipeline: PipelineDep) -> Document:
    """Text the script step and suggestions follow (plain text or Markdown); changing it makes scripts stale."""
    return pipeline.add_document(project_id, body.name, body.text, document_id=body.id)


@router.patch(PROJECT + "/documents/{document_id}", dependencies=[Editable])
def update_document(project_id: str, document_id: str, body: DocumentUpdate, pipeline: PipelineDep) -> Document:
    return pipeline.update_document(project_id, document_id, **body.model_dump())


@router.delete(PROJECT + "/documents/{document_id}", status_code=204, dependencies=[Editable])
def delete_document(project_id: str, document_id: str, pipeline: PipelineDep) -> None:
    pipeline.delete_document(project_id, document_id)


@router.post(PROJECT + "/tracks", status_code=201, dependencies=[Editable, UploadRoom])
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


@router.patch(PROJECT + "/tracks/{track_id}", dependencies=[Editable])
def update_track(project_id: str, track_id: str, body: TrackUpdate, pipeline: PipelineDep) -> Track:
    """Rename or describe a track, change its kind, or what it belongs to. Scenes whose script uses it as another
    kind go stale until the script is redone."""
    owner = body.owner if "owner" in body.model_fields_set else Keep.KEEP
    return pipeline.update_track(
        project_id, track_id, name=body.name, description=body.description, kind=body.kind, owner=owner
    )


@router.put(PROJECT + "/tracks/{track_id}/file", dependencies=[Editable, UploadRoom])
def replace_track_file(project_id: str, track_id: str, file: UploadFile, pipeline: PipelineDep) -> Track:
    """Give the track other audio, keeping its ID; scenes that copied the old audio go stale."""
    return pipeline.replace_track_file(project_id, track_id, file.file.read())


@router.delete(PROJECT + "/tracks/{track_id}", status_code=204, dependencies=[Editable])
def delete_track(project_id: str, track_id: str, pipeline: PipelineDep) -> None:
    """Delete the track and its file. Scenes that already use it as music keep their copy."""
    pipeline.delete_track(project_id, track_id)


@router.get(PROJECT + "/tracks/{track_id}/file", response_class=FileResponse)
def track_file(project_id: str, track_id: str, pipeline: PipelineDep) -> FileResponse:
    path = pipeline.track_path(project_id, track_id)
    return FileResponse(path, media_type=MEDIA_TYPES.get(path.suffix))


@router.post(PROJECT + "/graphics", status_code=201, dependencies=[Editable, UploadRoom])
def add_graphic(
    project_id: str,
    name: Annotated[str, Form(min_length=1)],
    file: UploadFile,
    pipeline: PipelineDep,
) -> Graphic:
    """An image of the project's own (PNG, JPEG or WebP, up to 10 MB, kept as a PNG) that scenes' end cards show: a
    logo, with transparency, or a whole card. Its ID is made from its name."""
    return pipeline.add_graphic(project_id, name, file.file.read())


@router.patch(PROJECT + "/graphics/{graphic_id}", dependencies=[Editable])
def rename_graphic(project_id: str, graphic_id: str, body: GraphicUpdate, pipeline: PipelineDep) -> Graphic:
    return pipeline.rename_graphic(project_id, graphic_id, body.name)


@router.put(PROJECT + "/graphics/{graphic_id}/file", dependencies=[Editable, UploadRoom])
def replace_graphic_file(project_id: str, graphic_id: str, file: UploadFile, pipeline: PipelineDep) -> Graphic:
    """Give the graphic another image, keeping its ID; scenes whose end card shows it go stale."""
    return pipeline.replace_graphic_file(project_id, graphic_id, file.file.read())


@router.delete(PROJECT + "/graphics/{graphic_id}", status_code=204, dependencies=[Editable])
def delete_graphic(project_id: str, graphic_id: str, pipeline: PipelineDep) -> None:
    """Delete the graphic and its file. Scenes whose end card shows it can't be put together until it's changed."""
    pipeline.delete_graphic(project_id, graphic_id)


@router.get(PROJECT + "/graphics/{graphic_id}/file", response_class=FileResponse)
def graphic_file(project_id: str, graphic_id: str, pipeline: PipelineDep) -> FileResponse:
    return FileResponse(pipeline.graphic_path(project_id, graphic_id), media_type="image/png")
