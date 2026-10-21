"""Suggests a value for one field of a project while it's being created or edited.

The request carries the form as it is (a draft), since there may be no project yet. Nothing is saved: the user
decides whether to use the suggestion, so it's made during the API request rather than as a job.

    title, premise, style   suggested by the text model from everything in the draft, documents included
    name, description       of one character, location or prop, also from everything in the draft
    image                   a character's, location's or prop's reference image, drawn from only its name and
                            description and the project's style (and an extra image's label), with the reference
                            image step's prompt (never for a must-match prop, whose images are of the real object)
    voice                   a character's voice (or, without an entry, the narrator's), chosen by the text model
                            from the voices the speech model offers; the suggestion is the voice's ID
    audio                   a track's audio: music made by the music model, or a sound effect or ambience made
                            by the sound model, from the track's name and description, as long as it asks for
    name, description       of one track (music, a sound effect or ambience), also from everything in the draft
"""

import random
from dataclasses import dataclass
from typing import Literal

from pydantic import Field, model_validator

from server.clients.payloads import MusicInput, SoundInput, Voice
from server.constants.ai_platforms import Model, ModelType
from server.production.audio import InvalidAudioError, read_audio
from server.production.context import client_for
from server.production.models import (
    MAX_DOCUMENT_CHARS,
    MAX_SEED,
    AspectRatio,
    AssetKind,
    Id,
    ModelChoice,
    Record,
    Seed,
    TrackKind,
    check_document_sizes,
    required,
)
from server.production.steps.ambience_step import AMBIENCE_PROMPT_ENDING
from server.production.steps.base_step import StepError
from server.production.steps.formats import max_seconds
from server.production.steps.reference_image_step import must_match_message, reference_request

SuggestionField = Literal["title", "premise", "style", "name", "description", "image", "voice", "audio"]
PROJECT_FIELDS = ("title", "premise", "style")
# The step whose chosen model makes each kind of suggestion in an existing project.
TEXT_STEP = "script"
IMAGE_STEP = "reference_image"
# The voices offered are those of this step's model.
VOICE_STEP = "voice"
# The step whose chosen model makes each kind of track.
TRACK_STEPS: dict[TrackKind, str] = {"music": "music", "effect": "sound_effect", "ambience": "ambience"}
# Every text suggestion prompt starts with this; the mock text client looks for it to reply with text, not a script.
PROMPT_OPENING = "You are helping to set up a movie project."
# Heads the list of voices in a voice prompt, one "- <id>: <name>, <description>" per line; the mock text client
# looks for it to reply with one of the IDs.
VOICES_HEADING = "Voices to choose from (ID: name, description):"


class DraftEntry(Record):
    name: str = ""
    description: str = ""


class DraftCharacter(DraftEntry):
    # The ID of the voice chosen so far, if any.
    voice: str = ""


class DraftProp(DraftEntry):
    must_match: bool = False


class EntryRef(Record):
    """A character, location or prop of the draft, by its position, since a new one has no ID yet."""

    kind: AssetKind
    index: int = Field(ge=0)


class DraftTrack(Record):
    name: str = ""
    description: str = ""
    kind: TrackKind = "music"
    # The character, location or prop it belongs to, or None for the whole project.
    owner: EntryRef | None = None
    # How long its generated audio is.
    seconds: float = Field(default=0, ge=0)


class DraftDocument(Record):
    name: str = ""
    text: str = Field(default="", max_length=MAX_DOCUMENT_CHARS)


class ProjectDraft(Record):
    """A project's fields as filled in so far; characters and locations are in the form's order."""

    title: str = ""
    premise: str = ""
    style: str = ""
    aspect_ratio: AspectRatio = "16:9"
    characters: list[DraftCharacter] = []
    locations: list[DraftEntry] = []
    props: list[DraftProp] = []
    tracks: list[DraftTrack] = []
    documents: list[DraftDocument] = []
    narrator_voice: str = ""

    @model_validator(mode="after")
    def _check_documents(self) -> "ProjectDraft":
        check_document_sizes([document.text for document in self.documents])
        for number, track in enumerate(self.tracks, 1):
            if track.owner is not None and track.owner.index >= len(self.entries(track.owner.kind)):
                raise ValueError(f"Track {number} belongs to {track.owner.kind} {track.owner.index}, which isn't there")
        return self

    def entries(self, kind: AssetKind) -> list[DraftEntry]:
        return {"character": self.characters, "location": self.locations, "prop": self.props}[kind]


class SuggestionRequest(Record):
    field: SuggestionField
    draft: ProjectDraft
    # The character, location or prop whose name, description or image is suggested, or the character whose voice
    # is (the narrator's without one).
    entry: EntryRef | None = None
    # An existing project's chosen models are used; without one, the models chosen in the draft, by type, or the
    # catalog's default models.
    project_id: Id | None = None
    models: dict[ModelType, ModelChoice] = {}
    # For a model that takes one (supports_seed): the same seed and form make the same suggestion. Without it, such a
    # model gets a new seed, returned with the suggestion.
    seed: Seed | None = None
    # For an image: what an extra image shows (its label); empty for the entry's main image.
    image_label: str = ""
    # The track, by its position in the draft, whose audio, name or description is suggested.
    track: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _check_entry(self) -> "SuggestionRequest":
        if self.project_id is not None and self.models:
            raise ValueError("A project's suggestions use its own models, so models are only for drafts")
        if self.image_label and self.field != "image":
            raise ValueError("image_label is only for images")
        if self.track is not None:
            if self.field not in ("audio", "name", "description"):
                raise ValueError(f"A track has no {self.field}")
            if self.entry is not None:
                raise ValueError("Suggest for a track or for an entry, not both")
            if self.track >= len(self.draft.tracks):
                raise ValueError(f"The draft has no track {self.track}")
        elif self.field == "audio":
            raise ValueError("audio belongs to a track, so it needs a track")
        elif self.field in PROJECT_FIELDS:
            if self.entry is not None:
                raise ValueError(f"{self.field} belongs to the project, so it takes no entry")
        elif self.entry is None:
            # Without an entry, a voice is the narrator's.
            if self.field != "voice":
                raise ValueError(f"{self.field} belongs to a character, location or prop, so it needs an entry")
        elif self.field == "voice" and self.entry.kind != "character":
            raise ValueError(f"Only characters and the narrator have voices, not a {self.entry.kind}")
        elif self.entry.index >= len(self.draft.entries(self.entry.kind)):
            raise ValueError(f"The draft has no {self.entry.kind} {self.entry.index}")
        return self

    # The validator checked that the field has the entry or track it needs, and that it's in the draft.

    def target_ref(self) -> EntryRef:
        return required(self.entry, f"{self.field} needs an entry")

    def target(self) -> DraftEntry:
        ref = self.target_ref()
        return self.draft.entries(ref.kind)[ref.index]

    def target_character(self) -> DraftCharacter:
        """The character whose voice is suggested."""
        return self.draft.characters[self.target_ref().index]

    def target_track(self) -> DraftTrack:
        return self.draft.tracks[required(self.track, f"{self.field} needs a track")]


@dataclass(frozen=True)
class Suggestion:
    """Text for a text field (a voice's ID for a voice, with the voice), or the model's file for an image or audio."""

    field: SuggestionField
    text: str | None = None
    image: bytes | None = None
    voice: Voice | None = None
    audio: bytes | None = None
    # The audio's format, as the extension its file is saved with (such as ".mp3"), and its length, as read from it.
    audio_extension: str | None = None
    audio_seconds: float | None = None
    # The seed the model was given, if it takes one.
    seed: int | None = None


def suggest(request: SuggestionRequest, model: Model, voices: list[Voice] | None = None) -> Suggestion:
    """Ask the model (a text model; an image model for images; a music or sound model for audio) for a suggestion; a
    voice is one of voices."""
    if request.seed is not None and not model.supports_seed:
        raise ValueError(f"{model} doesn't take a seed")
    seed = None
    if model.supports_seed:
        seed = random.randint(0, MAX_SEED) if request.seed is None else request.seed
    client = client_for(model, seed)
    if request.field == "voice":
        if not voices:
            raise ValueError("The speech model offers no voices to choose from")
        reply = parse_text(client.generate(text_prompt(request, voices)))
        voice = offered_voice(reply, voices)
        return Suggestion(request.field, text=voice.id, voice=voice, seed=seed)
    if request.field == "image":
        entry, kind, draft = request.target(), request.target_ref().kind, request.draft
        if isinstance(entry, DraftProp) and entry.must_match:
            raise ValueError(must_match_message(entry.name.strip() or "it"))
        if not entry.name.strip() and not entry.description.strip():
            raise ValueError(f"Give the {kind} a name or description before suggesting an image")
        image = reference_request(
            model, kind, entry.name, entry.description, draft.style, draft.aspect_ratio,
            label=request.image_label.strip(),
        )
        return Suggestion(request.field, image=client.generate(image), seed=seed)
    if request.field == "audio":
        track = request.target_track()
        audio = client.generate(track_request(model, track.kind, track.name, track.description, track.seconds))
        try:
            extension, seconds = read_audio(audio)
        except InvalidAudioError as error:
            raise StepError(f"The model's audio can't be used: {error}") from error
        return Suggestion(request.field, audio=audio, audio_extension=extension, audio_seconds=seconds, seed=seed)
    return Suggestion(request.field, text=parse_text(client.generate(text_prompt(request))), seed=seed)


def track_request(
    model: Model, kind: TrackKind, name: str, description: str, seconds: float
) -> MusicInput | SoundInput:
    """The request for a track's audio: music for the music model, or a sound effect or ambience (made to loop) for
    the sound model."""
    subject = ". ".join(part.strip() for part in (name, description) if part.strip())
    if not subject:
        raise ValueError("Give the track a name or description before generating its audio")
    if seconds <= 0:
        raise ValueError("Give the track a length before generating its audio")
    longest = max_seconds(model)
    if seconds > longest:
        raise ValueError(f"The track is {seconds:g}s but {model} makes at most {longest}s")
    if kind == "music":
        return MusicInput(prompt=subject, duration_seconds=seconds)
    if kind == "ambience":
        return SoundInput(prompt=f"{subject}. {AMBIENCE_PROMPT_ENDING}", duration_seconds=seconds, loop=True)
    return SoundInput(prompt=subject, duration_seconds=seconds)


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


def offered_voice(reply: str, voices: list[Voice]) -> Voice:
    """The voice the model chose by its ID, which it may have written in another case, or by its name."""
    for voice in voices:
        if reply == voice.id:
            return voice
    for voice in voices:
        if reply.casefold() in (voice.id.casefold(), voice.name.casefold()):
            return voice
    raise StepError(f"The model chose a voice that isn't offered: {reply}")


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
_TRACK_ASKS = {
    ("music", "name"): "a name for the marked music track",
    ("music", "description"): (
        "a description of the marked music track: genre, instruments, tempo and mood, concrete enough for a music "
        "model to compose it, in a sentence or two"
    ),
    ("effect", "name"): "a name for the marked sound effect",
    ("effect", "description"): (
        "a description of the marked sound effect: what makes the sound and how it sounds (texture, pitch, how it "
        "starts and fades), concrete enough for a sound model to make it, in a sentence"
    ),
    ("ambience", "name"): "a name for the marked ambience",
    ("ambience", "description"): (
        "a description of the marked ambience: the continuous background sound of a place (its sources, how near "
        "or far, how busy), concrete enough for a sound model to make it, in a sentence"
    ),
}
_TRACK_KINDS = {"music": "music", "effect": "sound effect", "ambience": "ambience"}
_VOICE_ASKS = {
    "character": (
        "a voice for the marked character: one that fits who they are (age, sex, personality, where they're from) "
        "and the tone of the story"
    ),
    "narrator": "a voice for the narrator, who speaks the narration lines: one that fits the tone of the story",
}
_EMPTY = "(not filled in yet)"
_MARK = "   <- the one to fill in"


def text_prompt(request: SuggestionRequest, voices: list[Voice] | None = None) -> str:
    """The prompt for a text field, or for a voice (chosen from voices)."""
    draft = request.draft
    if request.field in PROJECT_FIELDS:
        ask, current = _PROJECT_ASKS[request.field], getattr(draft, request.field)
    elif request.field == "voice":
        narrator = request.entry is None
        ask = _VOICE_ASKS["narrator" if narrator else "character"]
        current = draft.narrator_voice if narrator else request.target_character().voice
    elif request.track is not None:
        track = request.target_track()
        ask, current = _TRACK_ASKS[(track.kind, request.field)], getattr(track, request.field)
    else:
        ask = _ENTRY_ASKS[(request.target_ref().kind, request.field)]
        current = getattr(request.target(), request.field)
    if request.field == "voice":
        if current.strip():
            instruction = (
                f"It currently has the voice {current.strip()}. Suggest the one that fits best, even if it's that one."
            )
        else:
            instruction = "It has no voice yet, so suggest one that fits."
        instruction += " Make it clearly different from the voices the other speakers have."
    elif current.strip():
        instruction = f"It currently reads: {current.strip()}\nSuggest a better version that keeps what it's going for."
    else:
        instruction = "It's empty, so suggest one that fits."
    if request.field == "name":
        others = "tracks" if request.track is not None else f"{request.target_ref().kind}s"
        instruction += f" Make it clearly different from the other {others}' names."
    reply = "the voice's ID" if request.field == "voice" else f"the {request.field}"
    voice_list = ""
    if request.field == "voice":
        offered = "\n".join(
            f"- {voice.id}: {voice.name}" + (f", {voice.description.strip()}" if voice.description.strip() else "")
            for voice in voices or []
        )
        narrator = draft.narrator_voice.strip() or _EMPTY
        marked = _MARK if request.entry is None else ""
        voice_list = f"\n\nNarrator's voice: {narrator}{marked}\n\n{VOICES_HEADING}\n{offered}"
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

Music and sounds:
{_tracks(request)}{voice_list}

{instruction}
Keep it consistent with everything above. Reply with only {reply}, without quotes, labels or comments."""


def _entries(request: SuggestionRequest, kind: AssetKind) -> str:
    lines = []
    for index, entry in enumerate(request.draft.entries(kind)):
        marked = request.entry is not None and (request.entry.kind, request.entry.index) == (kind, index)
        line = f"{index + 1}. {entry.name.strip() or _EMPTY}: {entry.description.strip() or _EMPTY}"
        if isinstance(entry, DraftProp) and entry.must_match:
            line += " (a real object that must match exactly)"
        # Voices are only of interest when choosing one, so that speakers don't sound alike.
        if request.field == "voice" and isinstance(entry, DraftCharacter) and entry.voice.strip():
            line += f" (voice: {entry.voice.strip()})"
        lines.append(line + (_MARK if marked else ""))
    return "\n".join(lines) or "None yet."


def _tracks(request: SuggestionRequest) -> str:
    lines = []
    for index, track in enumerate(request.draft.tracks):
        line = f"{index + 1}. {_TRACK_KINDS[track.kind]}, {track.name.strip() or _EMPTY}: "
        line += track.description.strip() or _EMPTY
        if track.owner is not None:
            owner = request.draft.entries(track.owner.kind)[track.owner.index]
            line += f" (belongs to {track.owner.kind} {track.owner.index + 1}, {owner.name.strip() or _EMPTY})"
        lines.append(line + (_MARK if request.track == index else ""))
    return "\n".join(lines) or "None yet."
