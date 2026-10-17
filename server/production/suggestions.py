"""Suggests a value for one field of a project while it's being created or edited.

The request carries the form as it is (a draft), since there may be no project yet. Nothing is saved: the user
decides whether to use the suggestion, so it's made during the API request rather than as a job.

    title, premise, style   suggested by the text model from everything in the draft, documents included
    name, description       of one character, location or prop, also from everything in the draft
    image                   a character's, location's or prop's reference image, drawn from only its name and
                            description and the project's style, with the reference image step's prompt
                            (never for a must-match prop, whose image has to be of the real object)
"""

from dataclasses import dataclass
from typing import Literal

from pydantic import Field, model_validator

from server.constants.ai_platforms import Model
from server.production.context import client_for
from server.production.models import (
    MAX_DOCUMENT_CHARS,
    AspectRatio,
    AssetKind,
    Id,
    Record,
    check_document_sizes,
)
from server.production.steps.base_step import StepError
from server.production.steps.reference_image_step import must_match_message, reference_request

SuggestionField = Literal["title", "premise", "style", "name", "description", "image"]
PROJECT_FIELDS = ("title", "premise", "style")
# The step whose chosen model makes each kind of suggestion in an existing project.
TEXT_STEP = "script"
IMAGE_STEP = "reference_image"
# Every text suggestion prompt starts with this; the mock text client looks for it to reply with text, not a script.
PROMPT_OPENING = "You are helping to set up a movie project."


class DraftEntry(Record):
    name: str = ""
    description: str = ""


class DraftProp(DraftEntry):
    must_match: bool = False


class DraftDocument(Record):
    name: str = ""
    text: str = Field(default="", max_length=MAX_DOCUMENT_CHARS)


class ProjectDraft(Record):
    """A project's fields as filled in so far; characters and locations are in the form's order."""

    title: str = ""
    premise: str = ""
    style: str = ""
    aspect_ratio: AspectRatio = "16:9"
    characters: list[DraftEntry] = []
    locations: list[DraftEntry] = []
    props: list[DraftProp] = []
    documents: list[DraftDocument] = []

    @model_validator(mode="after")
    def _check_documents(self) -> "ProjectDraft":
        check_document_sizes([document.text for document in self.documents])
        return self

    def entries(self, kind: AssetKind) -> list[DraftEntry]:
        return {"character": self.characters, "location": self.locations, "prop": self.props}[kind]


class EntryRef(Record):
    """A character, location or prop of the draft, by its position, since a new one has no ID yet."""

    kind: AssetKind
    index: int = Field(ge=0)


class SuggestionRequest(Record):
    field: SuggestionField
    draft: ProjectDraft
    # The character, location or prop whose name, description or image is suggested.
    entry: EntryRef | None = None
    # An existing project's chosen models are used; without one, the catalog's default models.
    project_id: Id | None = None

    @model_validator(mode="after")
    def _check_entry(self) -> "SuggestionRequest":
        if self.field in PROJECT_FIELDS:
            if self.entry is not None:
                raise ValueError(f"{self.field} belongs to the project, so it takes no entry")
        elif self.entry is None:
            raise ValueError(f"{self.field} belongs to a character, location or prop, so it needs an entry")
        elif self.entry.index >= len(self.draft.entries(self.entry.kind)):
            raise ValueError(f"The draft has no {self.entry.kind} {self.entry.index}")
        return self

    def target(self) -> DraftEntry:
        return self.draft.entries(self.entry.kind)[self.entry.index]


@dataclass(frozen=True)
class Suggestion:
    """Text for a text field, or the image model's file for an image."""

    field: SuggestionField
    text: str | None = None
    image: bytes | None = None


def suggest(request: SuggestionRequest, model: Model) -> Suggestion:
    """Ask the model (a text model, or an image model for images) for a suggestion."""
    client = client_for(model)
    if request.field == "image":
        entry, draft = request.target(), request.draft
        if isinstance(entry, DraftProp) and entry.must_match:
            raise ValueError(must_match_message(entry.name.strip() or "it"))
        if not entry.name.strip() and not entry.description.strip():
            raise ValueError(f"Give the {request.entry.kind} a name or description before suggesting an image")
        image = reference_request(
            model, request.entry.kind, entry.name, entry.description, draft.style, draft.aspect_ratio
        )
        return Suggestion(request.field, image=client.generate(image))
    return Suggestion(request.field, text=parse_text(client.generate(text_prompt(request))))


def parse_text(reply: str) -> str:
    """The suggested value, without a Markdown code fence or quotes around it."""
    text = reply.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.rsplit("```", 1)[0].strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    if not text:
        raise StepError("The model's suggestion is empty")
    return text


_PROJECT_ASKS = {
    "title": "a title for the movie: short and memorable",
    "premise": "the premise: what the story is about, in a few sentences",
    "style": "the visual style every shot is drawn in (look, camera, light and color), in a sentence or two",
}
_ENTRY_ASKS = {
    ("character", "name"): "a name for the marked character",
    ("character", "description"): (
        "a description of the marked character: their look (age, build, face, hair, clothing), concrete enough "
        "to draw them the same way in every shot, and their personality, in a few sentences"
    ),
    ("location", "name"): "a name for the marked location",
    ("location", "description"): (
        "a description of the marked location: what the place looks like (setting, era, light, notable "
        "details), concrete enough to draw it the same way in every shot, in a few sentences"
    ),
    ("prop", "name"): "a name for the marked prop",
    ("prop", "description"): (
        "a description of the marked prop: what the object looks like (shape, size, materials, colours, "
        "markings), concrete enough to draw it the same way in every shot, in a sentence or two"
    ),
}
_EMPTY = "(not filled in yet)"


def text_prompt(request: SuggestionRequest) -> str:
    draft = request.draft
    if request.field in PROJECT_FIELDS:
        ask, current = _PROJECT_ASKS[request.field], getattr(draft, request.field)
    else:
        ask, current = _ENTRY_ASKS[(request.entry.kind, request.field)], getattr(request.target(), request.field)
    if current.strip():
        instruction = f"It currently reads: {current.strip()}\nSuggest a better version that keeps what it's going for."
    else:
        instruction = "It's empty, so suggest one that fits."
    if request.field == "name":
        instruction += f" Make it clearly different from the other {request.entry.kind}s' names."
    documents = "".join(
        f"\nProject document \"{document.name.strip()}\" (follow it):\n{document.text.strip()}\n"
        for document in draft.documents
        if document.text.strip()
    )
    return f"""{PROMPT_OPENING} Suggest {ask}.

The project so far:
Title: {draft.title.strip() or _EMPTY}
Premise: {draft.premise.strip() or _EMPTY}
Visual style: {draft.style.strip() or _EMPTY}
Aspect ratio: {draft.aspect_ratio}
{documents}
Characters:
{_entries(request, "character")}

Locations:
{_entries(request, "location")}

Props (products, objects and logos):
{_entries(request, "prop")}

{instruction}
Keep it consistent with everything above. Reply with only the {request.field}, without quotes, labels or comments."""


def _entries(request: SuggestionRequest, kind: AssetKind) -> str:
    lines = []
    for index, entry in enumerate(request.draft.entries(kind)):
        marked = request.entry is not None and (request.entry.kind, request.entry.index) == (kind, index)
        line = f"{index + 1}. {entry.name.strip() or _EMPTY}: {entry.description.strip() or _EMPTY}"
        if isinstance(entry, DraftProp) and entry.must_match:
            line += " (a real object that must match exactly)"
        lines.append(line + ("   <- the one to fill in" if marked else ""))
    return "\n".join(lines) or "None yet."
