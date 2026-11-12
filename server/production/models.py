"""Data saved for a project: the bible, scenes, scripts, and the takes of every output.

Unknown fields are rejected, so typos in edits are caught. IDs are restricted
to safe characters because they become folder names for media files, and some
of them come from model output.
"""

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from server.constants.ai_platforms import ModelType

Id = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]*$", max_length=64)]
AspectRatio = Annotated[str, Field(pattern=r"^[1-9][0-9]*:[1-9][0-9]*$")]
AssetKind = Literal["character", "location", "prop"]
_ASSET_KIND = TypeAdapter(AssetKind)
# "track": one of the project's tracks used as it is, as a scene's music or ambience or as a sound effect.
# "changed": another take of the output, changed by its model as the user described (Pipeline.change_take).
TakeSource = Literal["generated", "edited", "uploaded", "track", "changed"]
# The longest description of a change to a take.
MAX_CHANGE_CHARS = 2000
# Seeds stay within a signed 32-bit integer, which every provider that takes one accepts.
MAX_SEED = 2**31 - 1
Seed = Annotated[int, Field(ge=0, le=MAX_SEED)]
# Documents go into text prompts whole, so they're kept to a size prompts can hold.
MAX_DOCUMENT_CHARS = 20_000
MAX_TOTAL_DOCUMENT_CHARS = 60_000
LineKind = Literal["narration", "dialogue"]
# What a project's track is for: a scene's music, a sound effect in a shot, or a scene's background ambience.
TrackKind = Literal["music", "effect", "ambience"]
# The loudness standard a project's scenes are mixed to (see STANDARDS in server/production/loudness.py).
LoudnessTarget = Literal["web", "ebu_r128", "atsc_a85"]
_LOUDNESS_TARGET = TypeAdapter(LoudnessTarget)
# The longest a transition between shots, or a fade at a scene's start or end, can be; and the longest black held before
# or after a scene.
MAX_TRANSITION_SECONDS = 3.0
MAX_BLACK_SECONDS = 5.0
# How a shot follows the one before it: a straight cut, a dissolve that overlaps the two, or a fade out to black and in.
CutKind = Literal["cut", "dissolve", "fade_black"]


def required[T](value: T | None, message: str) -> T:
    """A value that's optional in general but always set where it's read, raising ValueError(message) if it isn't."""
    if value is None:
        raise ValueError(message)
    return value


def asset_kind(value: str) -> AssetKind:
    """A string read back from a slot key or a row as an AssetKind, raising ValueError for any other string."""
    return _ASSET_KIND.validate_python(value)


def loudness_target(value: str) -> LoudnessTarget:
    """A string read back from a row as a LoudnessTarget, raising ValueError for any other string."""
    return _LOUDNESS_TARGET.validate_python(value)


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid")


class VoiceSample(Record):
    """A recording of a speaker that their voice was cloned from, kept with them so it can be cloned again."""

    media_key: str
    content_hash: str
    duration_seconds: float
    # The user who confirmed they have the speaker's permission to clone their voice, and when.
    consent_by: str
    consent_at: datetime


# How shots refer to an entry's main image, the one every entry has.
MAIN_IMAGE = "main"


class ExtraImage(Record):
    """A reference image of an entry besides its main one, such as a side view or an open box."""

    id: Id
    # What the image shows; a generated one is drawn as this.
    label: str


class Character(Record):
    id: Id
    name: str
    description: str
    # Voice IDs are platform-specific, so they're stored per platform name.
    voices: dict[str, str] = {}
    voice_sample: VoiceSample | None = None
    extra_images: list[ExtraImage] = []
    # The seed of every reference image of the entry, over the project's image seed; an image's own pinned seed wins.
    seed: Seed | None = None

    def extra_image(self, image_id: str) -> ExtraImage | None:
        return _extra_image(self, image_id)


class Location(Record):
    id: Id
    name: str
    description: str
    extra_images: list[ExtraImage] = []
    # The seed of every reference image of the entry, over the project's image seed; an image's own pinned seed wins.
    seed: Seed | None = None

    def extra_image(self, image_id: str) -> ExtraImage | None:
        return _extra_image(self, image_id)


class Prop(Record):
    """An object shown in shots: a product, a prop or a logo."""

    id: Id
    name: str
    description: str
    # A real object (such as the product of a commercial) that must look exactly like its uploaded reference images.
    must_match: bool = False
    extra_images: list[ExtraImage] = []
    # The seed of every reference image of the entry, over the project's image seed; an image's own pinned seed wins.
    seed: Seed | None = None

    def extra_image(self, image_id: str) -> ExtraImage | None:
        return _extra_image(self, image_id)


def _extra_image(entry: "Character | Location | Prop", image_id: str) -> ExtraImage | None:
    return next((image for image in entry.extra_images if image.id == image_id), None)


class Document(Record):
    """Text the writing follows, such as a brief or brand guidelines (plain text or Markdown)."""

    id: Id
    name: str
    text: str = Field(max_length=MAX_DOCUMENT_CHARS)


class Owner(Record):
    """The character, location or prop a track belongs to, such as a creature's growl or a place's ambience."""

    kind: AssetKind
    id: Id


class Track(Record):
    """Audio of the project's own, uploaded or generated, that scenes reuse: music (a brand's jingle, a theme), a
    sound effect (a signature whisper) or ambience (a place's room tone)."""

    id: Id
    name: str
    description: str = ""
    kind: TrackKind = "music"
    # None for a track of the whole project.
    owner: Owner | None = None
    media_key: str
    content_hash: str
    duration_seconds: float


class ModelChoice(Record):
    platform: str
    model_id: str


class TakeInput(Record):
    """A take of another output that a model was given: the output by its slot key (see Target.slot_key; a scene's
    outputs without the scene), and the take's number."""

    output: str
    take: int


class LeftOutInput(Record):
    """An output a model could have been given but wasn't, by its slot key, and why: such as a reference image past
    how many the model takes."""

    output: str
    reason: str


class Take(Record):
    """One version of an output: a media file on disk (media_key), or JSON content such as a script."""

    number: int
    media_key: str | None = None
    content: dict[str, Any] | None = None
    # SHA-256 of the file or content, so inputs can be compared without reading them again.
    content_hash: str
    input_hash: str
    prompt: str = ""
    source: TakeSource = "generated"
    duration_seconds: float | None = None
    # The seed the model was given, for a generated take of a model that takes one.
    seed: Seed | None = None
    # The model that made it ("platform/id"); None for a take no model made (uploaded, edited, a track, or made by a
    # step without one), and for takes made before it was recorded.
    model: str | None = None
    # The takes of other outputs the model was given, in the order it got them, and what it left out; None for a take
    # made before they were recorded, or not made by running the step.
    inputs: list[TakeInput] | None = None
    left_out: list[LeftOutInput] = []
    created_at: datetime | None = None


class Slot(Record):
    """Every take of one output, which take is selected, and the outcome of the last run."""

    takes: list[Take] = []
    selected: int | None = None
    skipped_hash: str | None = None
    error: str | None = None
    # A seed every run uses, so a result can be made again; without one, each run picks a new seed.
    seed: Seed | None = None
    # What the user set on the output for its model, by its step's SETTINGS (such as lip sync's speaker); empty
    # until something is set, and for steps without settings.
    settings: dict[str, Any] = {}

    def take(self, number: int) -> Take:
        for take in self.takes:
            if take.number == number:
                return take
        raise LookupError(f"No take {number}")

    def selected_take(self) -> Take | None:
        return None if self.selected is None else self.take(self.selected)


class Project(Record):
    id: Id
    title: str
    premise: str
    style: str = ""
    aspect_ratio: AspectRatio = "16:9"
    # The loudness its scenes are mixed to, for where they'll play.
    loudness: LoudnessTarget = "web"
    narrator_voices: dict[str, str] = {}
    narrator_voice_sample: VoiceSample | None = None
    characters: list[Character] = []
    locations: list[Location] = []
    props: list[Prop] = []
    documents: list[Document] = []
    tracks: list[Track] = []
    model_choices: dict[str, ModelChoice] = {}
    # The seed every output made by a model of the type uses, unless its entry or the output itself has one; a type
    # without one gets a new seed each run.
    seeds: dict[ModelType, Seed] = {}
    asset_slots: dict[str, Slot] = {}
    # Incremented on every save; a save from an outdated copy is rejected.
    version: int = 0

    def character(self, character_id: str) -> Character | None:
        return next((c for c in self.characters if c.id == character_id), None)

    def location(self, location_id: str) -> Location | None:
        return next((loc for loc in self.locations if loc.id == location_id), None)

    def prop(self, prop_id: str) -> Prop | None:
        return next((prop for prop in self.props if prop.id == prop_id), None)

    def document(self, document_id: str) -> Document | None:
        return next((document for document in self.documents if document.id == document_id), None)

    def track(self, track_id: str) -> Track | None:
        return next((track for track in self.tracks if track.id == track_id), None)

    def asset(self, kind: str, asset_id: str) -> Character | Location | Prop | None:
        """A character, location or prop of the bible by its asset kind, or None (also for an unknown kind)."""
        find = {"character": self.character, "location": self.location, "prop": self.prop}.get(kind)
        return None if find is None else find(asset_id)

    def entries(self, kind: AssetKind) -> list[Character] | list[Location] | list[Prop]:
        """The bible's characters, locations or props."""
        return {"character": self.characters, "location": self.locations, "prop": self.props}[kind]


class MusicCue(Record):
    needed: bool
    description: str = ""
    # One of the project's music tracks to use instead of generated music.
    track: str | None = None
    # One of the project's music tracks that generated music is a variation on, such as a recurring theme.
    variation_of: str | None = None
    # What the captions call it, in a few words. The description is written for the music model, not for viewers.
    caption: str = ""


class AmbienceCue(Record):
    """The scene's continuous background sound (rain, traffic, wind), under all its shots."""

    needed: bool = False
    description: str = ""
    # One of the project's ambience tracks to use instead of generated ambience.
    track: str | None = None
    # What the captions call it, in a few words; without it they don't mention it.
    caption: str = ""


class SoundEffect(Record):
    """A sound event in a shot, such as a door slam, timed from the start of the shot."""

    # Assigned by the pipeline when missing, and never reused within a scene.
    id: Id | None = None
    description: str
    start_seconds: float = Field(ge=0)
    duration_seconds: float = Field(gt=0)
    # One of the project's effect tracks to play instead of a generated effect; it lasts as long as the track.
    track: str | None = None

    @property
    def assigned_id(self) -> Id:
        """The ID, which every effect of a saved script has (prepare_script assigns them)."""
        return required(self.id, f"The sound effect {self.description!r} has no ID yet")


class Shot(Record):
    # Assigned by the pipeline when missing, and never reused within a scene.
    id: Id | None = None
    # What happens in the shot, which its video acts out.
    visual: str
    # The still picture the shot opens on, which its keyframe pictures instead of visual (a picture of a whole sequence
    # shows whichever moment the image model picks); empty pictures visual.
    first_frame: str = ""
    camera: str = ""
    location: str | None = None
    characters: list[str] = []
    props: list[str] = []
    # Which reference images of the shot's characters, location and props it shows, by entry ID: MAIN_IMAGE or
    # extra image IDs. An entry left out shows its main image.
    images: dict[str, list[Id]] = {}
    line: str = ""
    # When the line starts, in seconds from the start of the shot, for action before it (she lowers the bottle, then
    # speaks). The shot's clip is long enough for this and the line.
    line_start_seconds: float = Field(default=0, ge=0)
    # A character ID, or None for the narrator.
    speaker: str | None = None
    line_kind: LineKind = "narration"
    sounds: list[SoundEffect] = []
    # How long the script plans the shot to run. Its clip is the shortest the video model makes that fits this and the
    # voice line; without it, the line alone decides.
    seconds: float | None = Field(default=None, gt=0)

    @property
    def assigned_id(self) -> Id:
        """The ID, which every shot of a saved script has (prepare_script assigns them)."""
        return required(self.id, f"The shot {self.visual!r} has no ID yet")


class Script(Record):
    summary: str
    music: MusicCue
    ambience: AmbienceCue = AmbienceCue()
    shots: list[Shot]
    new_characters: list[Character] = []
    new_locations: list[Location] = []
    new_props: list[Prop] = []


class Cut(Record):
    """How a shot begins after the one before it. A dissolve overlaps the two shots by seconds, so the scene gets
    shorter; a fade through black fades the one out and the next in over seconds, half each, and keeps the length."""

    kind: CutKind = "cut"
    seconds: float = Field(default=0.5, gt=0, le=MAX_TRANSITION_SECONDS)


class Edge(Record):
    """How a scene opens or ends: fading from or to black over its first or last shot (keeping its length), and black
    held before or after it (adding to its length)."""

    fade_seconds: float = Field(default=0, ge=0, le=MAX_TRANSITION_SECONDS)
    black_seconds: float = Field(default=0, ge=0, le=MAX_BLACK_SECONDS)


class Editing(Record):
    """How a scene's shots are put together: choices made after the script, which only change the assembled scene and
    its captions' timing, never what a model makes."""

    opening: Edge = Edge()
    # A scene ends on a fade to black unless it's changed.
    ending: Edge = Edge(fade_seconds=1.0)
    # By the ID of the shot each leads into; shots without one are cut to, and IDs no longer in the script are ignored.
    cuts: dict[Id, Cut] = {}


class SceneState(Record):
    number: int
    direction: str | None = None
    # About how long the scene should run, which the script plans its shots to; None leaves it to the story.
    target_seconds: int | None = Field(default=None, gt=0)
    editing: Editing = Editing()
    next_shot_number: int = 1
    next_effect_number: int = 1
    slots: dict[str, Slot] = {}
    version: int = 0


def check_document_sizes(texts: list[str]) -> None:
    """Raise ValueError if documents together are too long for prompts (each one is checked by Document)."""
    total = sum(len(text) for text in texts)
    if total > MAX_TOTAL_DOCUMENT_CHARS:
        raise ValueError(
            f"The documents add up to {total} characters; together they can have {MAX_TOTAL_DOCUMENT_CHARS}"
        )
