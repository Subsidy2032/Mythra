"""Data saved for a project: the bible, scenes, scripts, and the takes of every output.

Unknown fields are rejected, so typos in edits are caught. A number has to be
one there is: Infinity, -Infinity and NaN are refused, but for a take's length (see Take).
IDs are restricted to safe characters because they become folder names for
media files, and some of them come from model output.
"""

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from server.constants.ai_platforms import ModelType

MAX_ID_CHARS = 64
Id = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]*$", max_length=MAX_ID_CHARS)]
# As long as projects.aspect_ratio holds: a longer one would fail where the project is saved. A saved project is read
# as this type too, so it takes every ratio one could have been saved with; no ratio a model makes comes near it.
MAX_ASPECT_RATIO_CHARS = 16
AspectRatio = Annotated[str, Field(pattern=r"^[1-9][0-9]*:[1-9][0-9]*$", max_length=MAX_ASPECT_RATIO_CHARS)]
AssetKind = Literal["character", "location", "prop"]
_ASSET_KIND = TypeAdapter(AssetKind)
# "track": one of the project's tracks used as it is, as a scene's music or ambience or as a sound effect.
# "changed": another take of the output, changed by its model as the user described (Pipeline.change_take).
# "cropped": a shot's keyframe cut out of the keyframe of the shot it matches (Shot.crop), without a model.
TakeSource = Literal["generated", "edited", "uploaded", "track", "changed", "cropped"]
# The longest description of a change to a take.
MAX_CHANGE_CHARS = 2000
# Seeds stay within a signed 32-bit integer, which every provider that takes one accepts.
MAX_SEED = 2**31 - 1
Seed = Annotated[int, Field(ge=0, le=MAX_SEED)]
# Documents go into text prompts whole, so they're kept to a size prompts can hold.
MAX_DOCUMENT_CHARS = 20_000
MAX_TOTAL_DOCUMENT_CHARS = 60_000
# A project's rules go into every script prompt and script change whole, so they're short and few.
MAX_RULES = 30
MAX_RULE_CHARS = 1000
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
# The shortest a shot can be trimmed to.
MIN_SHOT_SECONDS = 0.5
# How far a sound's level can be moved from the mix's, in dB.
MIN_GAIN_DB = -40.0
MAX_GAIN_DB = 12.0
Gain = Annotated[float, Field(ge=MIN_GAIN_DB, le=MAX_GAIN_DB)]
# The longest the music or the ambience can take to fade in or out, or a sound effect to fade out; and how long the
# music or ambience takes where it comes in or goes out away from the picture's own start or end, unless it's set.
MAX_BED_FADE_SECONDS = 10.0
BED_FADE_SECONDS = 1.0
# The shortest a sound effect can be trimmed to.
MIN_EFFECT_SECONDS = 0.1
# The longest an end card can be held after a scene's picture.
MAX_END_CARD_SECONDS = 10.0
# The smallest share of the frame an end card's graphic can be fitted into (1 is the whole frame).
MIN_END_CARD_SIZE = 0.1
# Where an end card's graphic sits in the frame: its middle, a corner or the middle of an edge.
CardPosition = Literal[
    "top_left", "top", "top_right", "left", "center", "right", "bottom_left", "bottom", "bottom_right"
]
# A colour as #rrggbb.
Color = Annotated[str, Field(pattern=r"^#[0-9a-f]{6}$")]
# The workflow new projects use unless they choose one (server/workflows/), and projects made before workflows run.
DEFAULT_WORKFLOW = "film"
# How fast a line is spoken: for the script's advice on how long a shot with a line has to be, and to estimate how long
# a line lasts where no voice take says (one the video speaks), with a short pause after it.
WORDS_PER_SECOND = 2.5
LINE_PAUSE_SECONDS = 0.5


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
    # A number has to be one there is. Python reads Infinity, -Infinity and NaN as numbers in JSON (a request's, a
    # text model's reply), and TOML has them too; a number that only has to be at least 0 would take one, and the
    # database's JSON can't hold it, so it failed where it was saved.
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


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
    # What the image shows, in a few words, such as "side view"; a generated one is drawn as this.
    label: str
    # What it shows in full, in place of its entry's description, in its own prompt and those of the shots that choose
    # it (a place seen from its other side, a costume the entry's description contradicts); empty to use the entry's.
    description: str = ""


class NewImage(ExtraImage):
    """An extra image a script asks for of an entry of the bible (by kind and ID), one it brings or one already there,
    for shots that need it seen in a way none of its images shows: a place from its other side, a character from
    behind. It's added to the entry with the script, as new entries are, and its shots choose it by ID."""

    kind: AssetKind
    entry: Id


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


class Graphic(Record):
    """An image of the project's own (a logo, an end card, a packshot) that's drawn over a scene as it is when it's
    put together, never sent to a model, since models garble logos and lettering. A PNG, which keeps transparency."""

    id: Id
    name: str
    media_key: str
    content_hash: str
    width: int = Field(gt=0)
    height: int = Field(gt=0)


class ModelChoice(Record):
    platform: str
    model_id: str


class TakeInput(Record):
    """A take of another output that a model was given: the output by its slot key (see Target.slot_key; a scene's
    outputs without the scene), and the take's number."""

    output: str
    take: int


class BasisTake(TakeInput):
    """A take of another output that a take counts as made from, with its content's hash: a location deleted and added
    again can have its ID, and its set's takes their numbers, and be another place."""

    content_hash: str


class Basis(Record):
    """What a take counts as made from, as its input_hash says, for a step that looks back at it to tell what has
    changed since (Step.LOOKS_BACK): the takes that were in use of the outputs it's made from, and the seed that was
    set for it, if any."""

    takes: list[BasisTake]
    seed: Seed | None = None
    # What of it was made from an earlier take of one of those outputs instead, by its step's names for the pieces of
    # it, each with that take: whoever a staging kept where they were, in the set as it was, when others were placed
    # again, or a prop it was changed by hand with, though the script had taken it out.
    kept: dict[str, BasisTake] = {}


class RemadeOutput(Record):
    """One of a step's outputs that a redo is to make again: its shot, its sound effect for a step that makes one for
    each, and the take in use that the new one is to replace."""

    shot: Id
    effect: Id | None = None
    take: int


class Remake(Record):
    """Which of a step's outputs a redo makes again, when it isn't all of them, as the person who asked was shown them:
    each with its take in use, and the model that was to make the new ones ("platform/id"). An output that isn't as
    they saw it by its turn is left as it is, and none is made with another model (Worker._claim)."""

    model: str
    outputs: list[RemadeOutput] = Field(min_length=1)

    def take_of(self, shot: str | None, effect: str | None) -> int | None:
        """The take of an output that it replaces, or None for an output it doesn't name."""
        return next((each.take for each in self.outputs if (each.shot, each.effect) == (shot, effect)), None)


class OneOutput(Record):
    """One of a step's outputs in a scene: its shot, and its sound effect for a step that makes one for each; its place,
    by its location's ID, for a step that makes one for each place of the scene (its staging), or every place's when
    it's left out; none of them for a step whose output is the scene's own, such as the music."""

    shot: Id | None = None
    effect: Id | None = None
    location: Id | None = None


class Only(Record):
    """Which of a step's outputs a run is for, when it isn't every one that needs work, as the person who asked was
    shown them, and the model that was to make them ("platform/id"), or None when making them was to call none. One
    that needs no work by its turn is left as it is, and none is made with another model (Worker._claim)."""

    model: str | None
    outputs: list[OneOutput] = Field(min_length=1)

    def names(self, shot: str | None, effect: str | None, location: str | None) -> bool:
        """Whether an output of the step is among them."""
        return any((each.shot, each.effect) == (shot, effect) and each.location in (None, location)
                   for each in self.outputs)


class ChangeReferences(Record):
    """The images a change of one of an output's takes can send its model as references (Pipeline.change_take): at
    most max of them; by take, the images that take was made from (following a changed take back to the takes it was
    changed from), suggested first; and the take in use of every other image a change can send."""

    max: int
    suggested: dict[int, list[TakeInput]]
    available: list[TakeInput]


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
    # As its column has it, which holds any number: a take uploaded before its length was held to one could be given
    # a length that isn't one (NaN, Infinity), and its scene still has to load. An upload can't give one now
    # (GivenSeconds in server/api/routes/scenes.py).
    duration_seconds: float | None = Field(default=None, allow_inf_nan=True)
    # The seed the model was given, for a generated take of a model that takes one.
    seed: Seed | None = None
    # The model that made it ("platform/id"); None for a take no model made (uploaded, edited, a track, or made by a
    # step without one), and for takes made before it was recorded.
    model: str | None = None
    # The takes of other outputs the model was given, in the order it got them, and what it left out; None for a take
    # made before they were recorded, or not made by running the step.
    inputs: list[TakeInput] | None = None
    left_out: list[LeftOutInput] = []
    # What it counts as made from, for a take of a step that looks back at it (a staging's); None for the others, and
    # for takes made before it was recorded. Not its inputs, which are what the model was given: keeping the take as it
    # is changes this one, as it does input_hash.
    based_on: Basis | None = None
    created_at: datetime | None = None


class Slot(Record):
    """Every take of one output, which take is selected, and the outcome of the last run."""

    takes: list[Take] = []
    selected: int | None = None
    skipped_hash: str | None = None
    # The take that was in use when the output was last skipped, so it's the one in use again once it's needed.
    selected_before_skip: int | None = None
    # Why the last run failed at making it, until a take is made, chosen or kept. What the step's plan refuses isn't
    # recorded: the output's status says it for as long as it holds.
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

    def skip(self, plan_hash: str) -> None:
        """The output isn't needed, as the plan with this hash says: none of its takes is in use."""
        if self.selected is not None:
            self.selected_before_skip = self.selected
        self.skipped_hash, self.selected, self.error = plan_hash, None, None


class Project(Record):
    id: Id
    title: str
    premise: str
    style: str = ""
    aspect_ratio: AspectRatio = "16:9"
    # The loudness its scenes are mixed to, for where they'll play.
    loudness: LoudnessTarget = "web"
    # Its workflow (server/workflows/), and the option it picked for each of the workflow's choices; one it didn't
    # pick uses the choice's default.
    workflow: Id = DEFAULT_WORKFLOW
    workflow_choices: dict[Id, Id] = {}
    narrator_voices: dict[str, str] = {}
    narrator_voice_sample: VoiceSample | None = None
    characters: list[Character] = []
    locations: list[Location] = []
    props: list[Prop] = []
    documents: list[Document] = []
    # What every script must keep to, in the user's words, such as where each person sits at a table: the script step
    # and script changes are told to keep every shot to them (see check_rules). Changing them leaves scripts as they
    # are; a script records the rules it was written with (Script.rules).
    rules: list[str] = []
    tracks: list[Track] = []
    graphics: list[Graphic] = []
    model_choices: dict[str, ModelChoice] = {}
    # The seed every output made by a model of the type uses, unless its entry or the output itself has one; a type
    # without one gets a new seed each run.
    seeds: dict[ModelType, Seed] = {}
    # The outputs that belong to no scene, by slot key: the bible's reference images, and the whole film.
    project_slots: dict[str, Slot] = {}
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

    def graphic(self, graphic_id: str) -> Graphic | None:
        return next((graphic for graphic in self.graphics if graphic.id == graphic_id), None)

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
    # The still picture the shot ends on: a shot with one gets an end frame, drawn from it (with its keyframe, so the
    # two show the same place), and its video ends on it. Empty for a shot whose video ends where it goes.
    last_frame: str = ""
    # Whether its video starts from a keyframe; false only where the workflow makes keyframes optional
    # (ScriptRules.optional_keyframes), for a video made from its description and reference images. A shot without
    # one has no end frame and matches no other shot.
    keyframe: bool = True
    # An earlier shot of the scene, by ID, whose keyframe this shot's keyframe is drawn with, to keep its place, the
    # clothes and the light (a reverse angle in the same room, the same moment from closer).
    match_shot: Id | None = None
    # Whether its keyframe is cropped out of match_shot's keyframe instead of drawn with it: the same moment from
    # nearer and from the same angle, so everything in it stays exactly as that picture has it.
    crop: bool = False
    camera: str = ""
    location: str | None = None
    characters: list[str] = []
    props: list[str] = []
    # Which reference images of the shot's characters, location and props it shows, by entry ID: MAIN_IMAGE or
    # extra image IDs. An entry left out shows its main image.
    images: dict[str, list[Id]] = {}
    line: str = ""
    # How the line is said, in a few words ("whispering, out of breath"), which directs the voice: never said aloud, nor
    # in the captions. Empty leaves it to the model.
    delivery: str = ""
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
    # Left out by scripts of workflows without music.
    music: MusicCue = MusicCue(needed=False)
    ambience: AmbienceCue = AmbienceCue()
    shots: list[Shot]
    new_characters: list[Character] = []
    new_locations: list[Location] = []
    new_props: list[Prop] = []
    new_images: list[NewImage] = []
    # The project's rules it was written with, or changed with for every shot (see Project.rules), so a rule added or
    # reworded since can be applied to it. Set by the server: an edit by hand keeps those of the take it was made from.
    rules: list[str] = []
    # What it was told is where in each location's set, in words (describe_set), by location, so a set made or changed
    # since can be told from the one it was written with: as told when it was written, or when every shot at the place
    # was last changed. Set by the server, as rules are. None for a script from before this was recorded (2026-12-31),
    # which can't say.
    sets: dict[Id, list[str]] | None = None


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


class EffectEdit(Record):
    """What's changed about one of a shot's sound effects when the scene is put together: when it starts, time cut off
    the start and the end of its sound (it still starts when it's set to, further into its file), how long it takes to
    fade out, for one whose end would otherwise stop short, and its level; or that it's removed, left out of the scene
    and its captions while it stays in the script."""

    # In seconds from the start of the shot's clip; None for when the script plans it.
    start_seconds: float | None = Field(default=None, ge=0)
    trim_start_seconds: float = Field(default=0, ge=0)
    trim_end_seconds: float = Field(default=0, ge=0)
    fade_out_seconds: float = Field(default=0, ge=0, le=MAX_BED_FADE_SECONDS)
    # In dB over the level effects are mixed at.
    gain_db: Gain = 0
    # Left out of the assembled scene and its captions, which then don't wait for its sound; what else is set is kept,
    # for when it's put back.
    removed: bool = False


class Heard(Record):
    """When a sound the clip was made with is heard in it: from start_seconds into the clip, for seconds. The script
    plans when it is, but a video model doesn't always say a line, or make an effect, exactly then; this marks where
    the clip has it, so its caption (and the music's drop under a line) is there."""

    start_seconds: float = Field(ge=0)
    seconds: float = Field(gt=0)

    @property
    def end_seconds(self) -> float:
        return self.start_seconds + self.seconds


class ShotEdit(Record):
    """What's changed about a shot, as one of its video takes plays it, when the scene is put together: time cut off
    the start and the end of the clip (its line and effects stay where they are against its picture), when its line
    starts and how loud it is, and its sound effects. The script plans when the line and the effects start; a take's
    edit moves them against that take's picture. Where the workflow makes them with the picture, they can't be moved,
    but where the take's clip has them is marked instead (line_heard, effects_heard), and an effect the clip doesn't
    have after all, or that shouldn't be captioned, is removed (effects_removed)."""

    trim_start_seconds: float = Field(default=0, ge=0)
    trim_end_seconds: float = Field(default=0, ge=0)
    # In seconds from the start of the clip; None for when the script plans it.
    line_start_seconds: float | None = Field(default=None, ge=0)
    # In dB over the level lines are mixed at.
    line_gain_db: Gain = 0
    # The level of the clip's own sound, in dB over the mix's: what the workflow makes with the picture.
    sound_gain_db: Gain = 0
    # By effect ID; effects without one play as the script plans them, and IDs not in the shot are ignored.
    effects: dict[Id, EffectEdit] = {}
    # Where the clip says the line, and has each sound effect (by effect ID), for those the workflow makes with the
    # picture: None, or an effect left out, for where the script plans it (a line for as long as its words take to say).
    # Kept, unused, while they're made on their own, as edits of those are while they're made with the picture.
    line_heard: Heard | None = None
    effects_heard: dict[Id, Heard] = {}
    # Sound effects the workflow makes with the picture that are left out of the captions, by ID: the clip doesn't have
    # them, or they shouldn't be captioned. They stay in the clip's sound if it has them, and in the script. Kept,
    # unused, while effects are made on their own, whose removal is their edit's (EffectEdit.removed).
    effects_removed: list[Id] = []


class BedEdit(Record):
    """Where the scene's music, or its ambience, plays under it, and how loud."""

    # When it comes in and goes out, in seconds from the scene's start; None for with the picture.
    start_seconds: float | None = Field(default=None, ge=0)
    end_seconds: float | None = Field(default=None, gt=0)
    # How far into its file it starts playing: skips an intro, or slides the sound under the picture.
    offset_seconds: float = Field(default=0, ge=0)
    # None for the picture's own fade where it comes in or goes out with the picture, and BED_FADE_SECONDS elsewhere.
    fade_in_seconds: float | None = Field(default=None, ge=0, le=MAX_BED_FADE_SECONDS)
    fade_out_seconds: float | None = Field(default=None, ge=0, le=MAX_BED_FADE_SECONDS)
    # In dB over the level it's mixed at.
    gain_db: Gain = 0


class EndCard(Record):
    """One of the project's graphics shown at the end of a scene: coming in over_seconds before its picture ends (over
    its last shot), and held after_seconds after it, over the background colour (adding to the scene's length). The
    last shot's fade out goes to the background colour when the card is held after it. Black held after the scene
    comes after the card."""

    graphic: Id
    over_seconds: float = Field(default=0, ge=0)
    after_seconds: float = Field(default=3.0, ge=0, le=MAX_END_CARD_SECONDS)
    # The graphic fades in over the first, and the graphic and its background fade to black over the last.
    fade_in_seconds: float = Field(default=0.5, ge=0, le=MAX_TRANSITION_SECONDS)
    fade_out_seconds: float = Field(default=0, ge=0, le=MAX_TRANSITION_SECONDS)
    # The share of the frame the graphic is fitted into, keeping its shape: 1 fits the whole frame.
    size: float = Field(default=1.0, ge=MIN_END_CARD_SIZE, le=1)
    # Off the middle, it keeps a margin from the frame's edges (see CARD_MARGIN in assembly.py).
    position: CardPosition = "center"
    background: Color = "#000000"

    @property
    def seconds(self) -> float:
        return self.over_seconds + self.after_seconds


class Editing(Record):
    """How a scene's shots are put together: choices made after the script, which only change the assembled scene and
    its captions' timing, never what a model makes."""

    opening: Edge = Edge()
    # A scene ends on a fade to black unless it's changed.
    ending: Edge = Edge(fade_seconds=1.0)
    # By the ID of the shot each leads into; shots without one are cut to, and IDs no longer in the script are ignored.
    cuts: dict[Id, Cut] = {}
    # What's changed about each shot belongs to the video take it was made on, so another take plays as the script
    # plans it and the edit comes back with its take. By shot ID, then by the number of the video take (for a
    # lip-synced shot, the one its lip sync was made from, so making lip sync again keeps the edit). Shots no longer in
    # the script, and takes not in use, are ignored.
    shots: dict[Id, dict[int, ShotEdit]] = {}
    music: BedEdit = BedEdit()
    ambience: BedEdit = BedEdit()
    # None for a scene that ends without one.
    end_card: EndCard | None = None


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


def check_rules(rules: list[str]) -> list[str]:
    """A project's rules as they're kept: each without the space around it. Raises ValueError for an empty one, one
    given twice, one too long, or too many."""
    checked = [rule.strip() for rule in rules]
    if any(not rule for rule in checked):
        raise ValueError("A rule can't be empty")
    if len(checked) > MAX_RULES:
        raise ValueError(f"A project can have at most {MAX_RULES} rules")
    long = next((place for place, rule in enumerate(checked, start=1) if len(rule) > MAX_RULE_CHARS), None)
    if long is not None:
        raise ValueError(f"Rule {long} is longer than {MAX_RULE_CHARS} characters")
    twice = next((rule for place, rule in enumerate(checked) if rule in checked[:place]), None)
    if twice is not None:
        raise ValueError(f"The rule {twice!r} is given twice")
    return checked


def check_document_sizes(texts: list[str]) -> None:
    """Raise ValueError if documents together are too long for prompts (each one is checked by Document)."""
    total = sum(len(text) for text in texts)
    if total > MAX_TOTAL_DOCUMENT_CHARS:
        raise ValueError(
            f"The documents add up to {total} characters; together they can have {MAX_TOTAL_DOCUMENT_CHARS}"
        )
