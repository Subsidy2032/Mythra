"""Base class for a production step: one model call that turns the project's current state into an output.

A step first builds a Plan: everything it will send to its model. The plan's
hash is stored with the output, so an output becomes stale exactly when
something the step reads has changed, unless the step knows it to make no
difference to the output (Step.fit). Then produce() makes the call.

What a run asks of the model, for estimating its cost before it's made, is its size(): read from the plan by default.

What the user sets on an output for its model (such as where the speaker's face is, for lip sync) is the step's
SETTINGS, kept with the output (Slot.settings) and set through one route for every step; what the user has to do
before it can run is its needs().
"""

import json
import re
from abc import ABC, abstractmethod
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar, Literal, NamedTuple, get_args

import pydantic

from server.clients.payloads import ImageInput, MusicInput, SoundInput, VideoInput
from server.clients.usage import Size
from server.constants.ai_platforms import Model, ModelType
from server.production.models import BasisTake, Record, Shot, Take, TakeSource
from server.production.target import Action, Target

if TYPE_CHECKING:
    from server.production.context import StepContext
    from server.production.steps.tracks import TrackKindInfo
    from server.production.workflow import Workflow

# What a step's outputs are for (see Target): "place" is one of a scene's places, such as the bar it's staged at, and
# "project" the project as a whole, such as the film its scenes make.
Scope = Literal["scene", "place", "shot", "effect", "asset", "project"]
# The kinds of sound in a scene: a shot's spoken line, and the kinds of the project's tracks (TrackKind). A project's
# workflow says which step makes each (server/production/workflow.py).
SoundKind = Literal["line", "effect", "ambience", "music"]
SOUND_KINDS: tuple[SoundKind, ...] = get_args(SoundKind)


class StepError(Exception):
    """A step can't build its request, or its output is unusable. Its words are what the person making the film is
    told; detail, where it has one, is what the log gets in their place (failure_of in server/production/failures.py):
    what a library said of a model's reply, which the words leave out."""

    def __init__(self, message: str, *, detail: str | None = None) -> None:
        super().__init__(message)
        self.detail = detail


# What Step.remade says for all of a take.
WHOLE = "whole"


@dataclass(frozen=True)
class InputFile:
    """A take of another output that a plan sends its model."""

    step: str
    target: Target
    take: Take


@dataclass(frozen=True)
class LeftOut:
    """Another output that a plan could send its model but doesn't, and why."""

    step: str
    target: Target
    reason: str


@dataclass(frozen=True)
class Plan:
    prompt: str = ""
    # JSON-serializable values sent along with the prompt.
    params: dict[str, Any] = field(default_factory=dict)
    # Input media: selected takes of other outputs, compared by their stored content hashes.
    files: dict[str, InputFile] = field(default_factory=dict)
    # What the model can't take, such as reference images past how many it takes; recorded with the take. Not hashed:
    # it follows from what is.
    left_out: list[LeftOut] = field(default_factory=list)
    # Set when there's nothing to generate (for example, a shot without a spoken line).
    skip_reason: str | None = None
    # Hashed in place of the prompt when the prompt contains context that shouldn't make the output stale.
    hash_basis: Any = None
    # The seed the model is given. Planning sets the slot's pinned seed (an input, so it's hashed); a run without one
    # picks a new seed just before producing.
    seed: int | None = None
    # Whether a seed set for the step's model is part of the plan; False for one carried out without the model (a
    # cropped keyframe), so the seed doesn't make its take stale, and none is recorded. A copied track's plan has it
    # all the same, though its run calls no model either (see calls_model).
    seeded: bool = True

    @property
    def calls_model(self) -> bool:
        """Whether a run of the plan calls its step's model: not when there's nothing to make, when it's carried out
        without the model (seeded), or when it copies a project's track in (track_plan). One that says no waits for no
        model and counts toward no limit, and gets no client (StepContext.client)."""
        return self.skip_reason is None and self.seeded and "track" not in self.params


@dataclass(frozen=True)
class StepOutput:
    """A media file (data), or JSON content such as a script."""

    data: bytes | None = None
    content: dict[str, Any] | None = None
    duration_seconds: float | None = None
    source: TakeSource = "generated"
    # In place of the step's EXTENSION, when the file is in another format (such as a WAV track used as music).
    extension: str | None = None
    # The output's own take, by number, that the model made only part of again, the rest being as it was there.
    changed_from: int | None = None


class Fit(NamedTuple):
    """Whether a take whose inputs have changed since is as good as one made now (kept), and if it isn't, why, for the
    person to read, where the step can tell."""

    kept: bool = False
    reason: str | None = None


class Step(ABC):
    NAME: ClassVar[str]
    # What a client calls the step's output, such as "Sound effects". The API's messages say the step by it too: what
    # an output waits on, and what a job waits for or failed at (step_label).
    LABEL: ClassVar[str]
    # None for steps that build their output from what's already made, without calling a model.
    MODEL_TYPE: ClassVar[ModelType | None]
    SCOPE: ClassVar[Scope]
    EXTENSION: ClassVar[str]
    # Which steps a project runs, and in what order, is its workflow's (server/workflows/). What a step says about
    # its place in one:
    # The kinds of sound it can make; a workflow's [sounds] says which step makes each. One that makes lines is a
    # LineMaker too.
    MAKES: ClassVar[frozenset[SoundKind]] = frozenset()
    # Whether its output is a shot's picture, so any sound it makes is part of the shot's clip; every workflow has one.
    PICTURE: ClassVar[bool] = False
    # Steps that must come before it in every workflow that runs it. One whose output is made from the shots' picture
    # (PICTURE), or from what is, names that step here even if it doesn't wait for it, as the subtitles don't: a scene
    # run without the videos finds what it leaves out by this (from_picture in registry.py).
    REQUIRES: ClassVar[tuple[str, ...]] = ()
    # Whether it sends a shot's reference images to its model.
    SENDS_REFERENCES: ClassVar[bool] = False
    # For a step that makes a still of one of a shot's frames, which: the first (its keyframe) or the last (its end
    # frame).
    FRAME: ClassVar[Literal["first", "last"] | None] = None
    # For the step that makes one kind of the project's tracks, and can use one of them as its output: that kind.
    TRACK: ClassVar["TrackKindInfo | None"] = None
    # Whether a file made elsewhere can be uploaded as a take (the script is edited instead).
    UPLOADABLE: ClassVar[bool] = True
    # Whether the output is part of the finished scene that's handed over (the video and its captions), or of the whole
    # film, so a download is named after the scene alone (the project, for the film's), and its files share a name, as
    # players expect of a video's captions.
    DELIVERABLE: ClassVar[bool] = False
    # Whether producing changes more of the project than the target's output (such as the bible), so a run saves the
    # project and scene whole, and nothing else in the project runs beside it. Other steps save only their output,
    # and runs of them overlap.
    EXCLUSIVE: ClassVar[bool] = False
    # What the user sets on each of its outputs, as the model their settings (Slot.settings) are read and checked with:
    # one route sets them for every step (Pipeline.set_settings), and the client shows a control for each field it
    # knows. None for a step without any. The plan reads them, so changing one makes the output stale.
    SETTINGS: ClassVar[type[Record] | None] = None
    # Whether its takes record what they count as made from (Take.based_on), beyond its hash (Take.input_hash), so the
    # step can tell what of it has changed since (fit).
    LOOKS_BACK: ClassVar[bool] = False
    # What a client shows its output as, when its EXTENSION doesn't say: a set and a staging are JSON, like a script,
    # but are a 3D layout, shown by pictures of it ("layout"). None for what the extension says.
    MEDIA: ClassVar[str | None] = None

    @classmethod
    def track_input(cls, description: str, seconds: float) -> MusicInput | SoundInput:
        """The request that makes a new track of the step's TRACK kind from its description."""
        raise TypeError(f"{cls.NAME} doesn't make tracks")

    @abstractmethod
    def targets(self, ctx: "StepContext") -> list[Target]:
        """What this step produces output for in the context's scene; a step of the project's own outputs ("project"
        scope) has its targets in a context without a scene, and none in a scene's."""

    def check_workflow(self, workflow: "Workflow") -> str | None:
        """What keeps the step from running in a workflow, beyond its REQUIRES (such as lip sync, which needs lines
        made on their own), or None. Checked whenever workflows are loaded."""
        return None

    @property
    def changeable(self) -> bool:
        """Whether a take can be changed by describing the change (Pipeline.change_take): an image, which the step's
        model is given with the user's words. A step that can says how (change_refusal, max_change_references and
        change_request)."""
        return self.MODEL_TYPE is ModelType.IMAGE

    @property
    def croppable(self) -> bool:
        """Whether a take can be cropped into a new take of the same output (Pipeline.crop_take): a still of one of a
        shot's frames, which is at the project's aspect ratio, as the crop is."""
        return self.FRAME is not None

    def change_refusal(self, ctx: "StepContext", model: Model, source: Take) -> str | None:
        """Why the step's model can't change a take of its output, or None when it can: an image model needs to take
        an image, the take it changes."""
        if model.max_reference_images < 1:
            return f"{model} can't take an image to change; choose a model that takes reference images"
        return None

    def max_change_references(self, model: Model) -> int:
        """How many images of other outputs a change can send the model, besides the take it changes, which is the
        first of an image model's reference images."""
        return max(model.max_reference_images - 1, 0)

    def change_request(
        self, ctx: "StepContext", plan: Plan, source: Take, references: "list[tuple[str, Take]]", change: str
    ) -> ImageInput | VideoInput:
        """The request that changes a take as described (change), with images of other outputs as references, each
        with what it shows (such as "Mara, Side view"). plan: the output's request now, for the shape it's made in."""
        return ImageInput(
            prompt=change_prompt(change, "image", [name for name, _ in references]),
            reference_images=(ctx.read_media(source), *(ctx.read_media(take) for _, take in references)),
            aspect_ratio=plan.params.get("aspect_ratio"),
        )

    def can_change(self, ctx: "StepContext", take: Take) -> bool:
        """Whether the step's model can change a take as described."""
        if not self.changeable:
            return False
        return isinstance(self, ChangesContent) or (
            take.media_key is not None and self.change_refusal(ctx, ctx.model(self), take) is None)

    def change_size(self, ctx: "StepContext", target: Target, take: Take) -> Size:
        """How much changing a take as described asks of the step's model (change_request), without the words, which are
        few, and without reference images, to estimate what it costs, for one that can be changed. Its file isn't read:
        it can be large, or gone. Raises StepError when it can't be told."""
        if isinstance(self, ChangesContent):
            return Size(chars=len(self.change_prompt(ctx, target, take.content or {}, "")))
        return Size(chars=len(change_prompt("", "image", [])), images=1)

    def dependencies(self, ctx: "StepContext", target: Target) -> list[tuple[str, Target]]:
        """Slots, as (step name, target), that must be done or skipped before this step can run."""
        return []

    def affected_by(self, ctx: "StepContext", target: Target) -> list[tuple[str, Target]]:
        """Slots whose take in use the target's output is made from or checked against, so another take of them puts
        it out of date or asks something of the user again: its dependencies, and any it reads without waiting for
        them (Pipeline.dependents). A sound effect leaves out the video it's checked against, since another take of it
        seldom does."""
        return self.dependencies(ctx, target)

    def older_plans(self, ctx: "StepContext", target: Target, plan: Plan) -> list[Plan]:
        """The plans that takes made before the step planned as it does now were made from, for the same inputs as
        plan, which is the target's now: a take made from one counts as made from plan, so a change to how the step
        plans doesn't put existing takes out of date. A change that would adds what plan was before it here, saying
        what changed and when, so plan() says only what the step does now. None by default (StepContext.made_from)."""
        return []

    def asks_again(self, ctx: "StepContext", target: Target, changed: Collection[Action]) -> str | None:
        """What the user is asked for again once the outputs in changed (which it's made from, directly or through
        others) have new takes, said for them to read before they ask for one, such as lip sync's speaker when it's
        marked on a keyframe that changes; None for nothing, as for most steps (Pipeline.dependents)."""
        return None

    @abstractmethod
    def plan(self, ctx: "StepContext", target: Target) -> Plan:
        """Build the request for the target, raising StepError if it can't be built."""

    @abstractmethod
    def produce(self, ctx: "StepContext", target: Target, plan: Plan) -> StepOutput:
        """Call the model with the plan and return the output to save as a new take."""

    def size(self, ctx: "StepContext", target: Target) -> Size | None:
        """How much a run for the target asks of the step's model, to estimate what it costs before it's made; None
        when the run calls no model (a step without one, nothing to make, a project track used as it is). Raises
        StepError when it can't be told yet.

        By default it's read from the plan: its prompt, its duration_seconds and the files it sends. A step whose plan
        needs other outputs' takes says how big a run will be without them."""
        if self.MODEL_TYPE is None:
            return None
        return plan_size(ctx.plan(self, target))

    def pictures(self, ctx: "StepContext", shot: Shot) -> bool:
        """For a step that SENDS_REFERENCES: whether it makes a picture of the shot (a shot's end frame only where it
        has one)."""
        return True

    def references(self, ctx: "StepContext", shot: Shot) -> list[Target]:
        """For a step that SENDS_REFERENCES: the reference images it sends its model for the shot, in the order it
        sends them: the bible's (asset targets) and shots' keyframes (shot targets). None for a shot it doesn't
        picture."""
        return []

    def shown_settings(self, ctx: "StepContext", target: Target) -> dict[str, Any]:
        """What the target's status says is set on it: what the user set (Slot.settings), or for one whose step decides
        while they haven't, what that comes to."""
        return ctx.slot(self.NAME, target).settings

    def check_settings(self, ctx: "StepContext", target: Target, settings: Record) -> None:
        """Refuse settings (already read with SETTINGS) that don't fit the target as it is: ValueError for ones that
        can't be set, StepError for ones that can't be set yet."""
        return None

    def needs(self, ctx: "StepContext", target: Target) -> str | None:
        """What the user has to do before the step can run for the target, such as marking the speaker's face; or
        None. Until then, it isn't ready, like an output whose dependencies aren't done, but a take made before stays
        as it is."""
        return None

    def check_take(self, ctx: "StepContext", take: Take) -> str | None:
        """Return a problem with a saved take, or None if it's usable."""
        return None

    def outdated(self, ctx: "StepContext", take: Take) -> str | None:
        """Why a usable take no longer fits the project, though it was made from the inputs it has now (such as a
        script that uses a character since deleted), which makes it stale; or None."""
        return None

    def fit(self, ctx: "StepContext", target: Target, take: Take, plan: Plan) -> Fit:
        """Whether a usable take that wasn't made from the plan, which is the target's now, is still as good as one that
        would be: what it was made from has changed only in ways it doesn't show, or doesn't mind. It's asked only once
        the hashes differ (output_state in server/production/states.py). No by default, and without a reason."""
        return Fit()

    def run_changes(self, ctx: "StepContext", target: Target, take: Take, up_to_date: bool) -> str | None:
        """What a run changes of the take in use, for the person to read before they ask for one, where it isn't simply
        another take: a staging, of which a run makes only what no longer fits, or a set they changed. up_to_date:
        whether the take still is what the step would make, so a run makes another all the same. None by default."""
        return None

    def remade(self, ctx: "StepContext", target: Target, take: Take) -> frozenset[str]:
        """What of a take that's out of date a run makes again, by the step's names for the pieces of it (WHOLE for all
        of it), for a step that makes only what no longer fits: what would have more of it made again can then be told
        of, though it's out of date already (dependents.put_out_by). Nothing by default."""
        return frozenset()

    def kept(self, ctx: "StepContext", take: Take, content: dict[str, Any]) -> dict[str, BasisTake]:
        """What of JSON content made by changing some of a take is as it was there and was made from an earlier take
        than the one in use now (Basis.kept), for a step that LOOKS_BACK. Nothing by default."""
        return {}

    def made_before(self, ctx: "StepContext", take: Take) -> list[Action]:
        """Other outputs that a take which is up to date was made without, as they are now, though it's to fit them
        (such as the set of a script's place), so the user can be told and have it brought in line. None by default."""
        return []

    def unneeded(self, ctx: "StepContext", target: Target) -> str | None:
        """Why the scene does without the target's output as the scene is edited (such as a sound effect the editor
        removed), so it's skipped unless it's already done, and a run doesn't make it; or None."""
        return None

    def unneeded_by(self, ctx: "StepContext", target: Target) -> list[tuple[str, Target]]:
        """Slots whose take in use decides whether the scene does without the target's output (see unneeded), so with
        another take of one it may be needed after all. None by default."""
        return []


class ChangesContent(ABC):
    """A step whose output is JSON content (a set, a staging) that its text model can change as the user describes,
    given the take with the words (Pipeline.change_take). The script, which rewrites chosen shots, has its own way."""

    @abstractmethod
    def change_prompt(self, ctx: "StepContext", target: Target, content: dict[str, Any], change: str) -> str:
        """What the text model is asked: the content as it is, the change, and to give it back whole."""

    @abstractmethod
    def changed_content(self, ctx: "StepContext", target: Target, reply: str) -> dict[str, Any]:
        """The model's reply as the output's new content, raising StepError for one that isn't usable."""

    def max_change_references(self, model: Model) -> int:
        # The text model is given the content and the words, never images.
        return 0


class LineMaker(ABC):
    """A step that can make a shot's spoken line: other steps learn how long it is, and wait for it, through the one
    the project's workflow names (server/production/timing.py), never by its name."""

    @abstractmethod
    def line_seconds(self, ctx: "StepContext", target: Target) -> float | None:
        """How long the shot's line lasts, in seconds, or None for a shot without one, or while it isn't known."""

    def line_dependencies(self, ctx: "StepContext", target: Target) -> list[tuple[str, Target]]:
        """The slots that have to be done or skipped before line_seconds() knows the line's length."""
        return []


def json_reply(reply: str, what: str) -> object:
    """A text model's JSON reply (what: what it is, such as "script", for the error), tolerating a surrounding Markdown
    code fence, raising StepError for one that isn't JSON: the person is told that much; the log, where the reading
    stopped, in the reader's words."""
    text = reply.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
        text = text.rsplit("```", 1)[0]
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        said = f"The model's {what} isn't JSON"
        raise StepError(said, detail=f"{said}: {error}") from error


# How many of the problems of a model's reply the person is told, and how many the log is; the rest are counted.
TOLD_PROBLEMS = 2
LOGGED_PROBLEMS = 10
# The longest a name the model wrote is repeated (a field nothing has, a mapping's key), and the longest the words
# about one problem are where they aren't Mythra's (a record's own rule, the library's in the log).
NAME_CHARACTERS = 40
WORDS_CHARACTERS = 200

# What's wrong with a value in a model's reply, by pydantic's name for the kind of problem, in words that follow the
# value's place ("Shot 2's seconds isn't a number"). A limit in them is the rule's, never what the model wrote. A kind
# that isn't here "can't be used", and the log has the library's words for it.
_WRONG = {
    "missing": "is missing",
    "string_type": "isn't text",
    "bool_type": "isn't true or false",
    "bool_parsing": "isn't true or false",
    "list_type": "isn't a list",
    "tuple_type": "isn't a list",
    "dict_type": "isn't a JSON object",
    "model_type": "isn't a JSON object",
    # Infinity and NaN are numbers to JSON as Python reads it, and aren't ones a record takes (see Record).
    "finite_number": "isn't a number",
    "float_type": "isn't a number",
    "float_parsing": "isn't a number",
    "int_type": "isn't a whole number",
    "int_parsing": "isn't a whole number",
    "int_from_float": "isn't a whole number",
    "string_pattern_mismatch": "isn't written as it has to be",
    "string_too_long": "is longer than {max_length} characters",
    "string_too_short": "is too short",
    # A list with too many entries, such as a place given by three numbers where two say it.
    "too_long": "has more than {max_length} entries",
    "greater_than": "has to be more than {gt}",
    "greater_than_equal": "has to be at least {ge}",
    "less_than": "has to be less than {lt}",
    "less_than_equal": "has to be at most {le}",
    "literal_error": "has to be {expected}",
}
_CANT_BE_USED = "can't be used"
# What pydantic ends a problem's place with when it's a mapping's key that can't be one, not what's under the key.
_KEY = "[key]"


def invalid_reply(
    what: str,
    error: pydantic.ValidationError,
    entries: Mapping[str, str] | None = None,
    within: Sequence[int | str] = (),
) -> StepError:
    """The StepError for a text model's reply that is JSON but not a valid `what` ("script", "set").

    The person is told where its first problems are and what's wrong with each, as its step's other messages would
    say it, and how many more there are: "The model's script isn't valid: summary is missing; Shot 2's seconds isn't a
    number; and 3 more problems". entries says what an entry of each list is called ({"shots": "Shot"}); another
    list's goes by the list's name ("characters 2"). within is where the value that was read sits in the reply, for
    one read a part at a time (a changed script's shot).

    The log gets the library's words for each of the first problems, by its place as the reply has it ("shots.1.seconds:
    Input should be a valid number"). Neither repeats a value the model wrote, which can be as long as its reply: only
    a name it gave (a field nothing has, a mapping's key), cut short, and what a record's own rule names in its words
    (a sign, by the name the record holds it to)."""
    found = error.errors(include_url=False, include_input=False)
    told = [
        _told((*within, *problem["loc"]), problem["type"], problem["msg"], problem.get("ctx", {}), entries or {})
        for problem in found[:TOLD_PROBLEMS]
    ]
    if len(found) > TOLD_PROBLEMS:
        more = len(found) - TOLD_PROBLEMS
        told.append(f"and {more} more problem{'' if more == 1 else 's'}")
    logged = [_logged((*within, *problem["loc"]), problem["msg"]) for problem in found[:LOGGED_PROBLEMS]]
    if len(found) > LOGGED_PROBLEMS:
        logged.append(f"and {len(found) - LOGGED_PROBLEMS} more")
    said = f"The model's {what} isn't valid: "
    return StepError(said + "; ".join(told), detail=said + "; ".join(logged))


def _told(
    loc: Sequence[int | str], kind: str, words: str, limits: Mapping[str, Any], entries: Mapping[str, str]
) -> str:
    """One problem of a model's reply as the person is told it: where it is, and what's wrong."""
    if kind == "extra_forbidden" and loc:
        # Its place ends in the name the model gave the field.
        name = _cut(str(loc[-1]), NAME_CHARACTERS)
        return f"{_place(loc[:-1], entries) or 'it'} has a field it doesn't take, {name!r}"
    if len(loc) > 1 and loc[-1] == _KEY:
        # The key is the place, as the person sees it.
        loc = loc[:-1]
    place = _place(loc, entries)
    if kind == "value_error":
        # A rule of the record's own, which says what's wrong in its own words (a sign cut from outside its image).
        rule = _cut(words.removeprefix("Value error, "), WORDS_CHARACTERS)
        return f"{place}: {rule}" if place else rule
    # A limit that's a whole number is written as one, whichever way the rule has it ("more than 0", not "0.0").
    whole = {name: int(limit) if isinstance(limit, float) and limit.is_integer() else limit
             for name, limit in limits.items()}
    try:
        wrong = _WRONG.get(kind, _CANT_BE_USED).format(**whole)
    except (LookupError, TypeError, ValueError):
        wrong = _CANT_BE_USED
    return f"{place or 'it'} {wrong}"


def _logged(loc: Sequence[int | str], words: str) -> str:
    """One problem of a model's reply as the log has it: its place as the reply has it, and the library's words."""
    where = ".".join(_cut(str(part), NAME_CHARACTERS) for part in loc)
    return f"{where}: {_cut(words, WORDS_CHARACTERS)}" if where else _cut(words, WORDS_CHARACTERS)


def _place(loc: Sequence[int | str], entries: Mapping[str, str]) -> str:
    """Where a problem is, as people say it: a list's entry by its number from 1, as shots are numbered ("Shot 2",
    "characters 1"), what's its own after "'s", and a name inside a name after a dot ("music.needed", as the script's
    own messages write it). Empty for the reply as a whole."""
    said, after_entry = "", False
    for at, part in enumerate(loc):
        if isinstance(part, int):
            before = loc[at - 1] if at else None
            name = f"{entries.get(before) or _name(before)} {part + 1}" if isinstance(before, str) else str(part + 1)
        elif at + 1 < len(loc) and isinstance(loc[at + 1], int):
            # A list's name, said with the number after it.
            continue
        else:
            name = _name(part)
        said += ("'s " if after_entry else "." if said else "") + name
        after_entry = isinstance(part, int)
    return said


def _name(name: str) -> str:
    """A name on the way to a problem: as it is when it's plain letters, digits, _ and -, as a record's fields and IDs
    are; anything else is the model's, and is quoted, cut short, with what doesn't print written out."""
    plain = len(name) <= NAME_CHARACTERS and re.fullmatch(r"[A-Za-z0-9_-]+", name)
    return name if plain else repr(_cut(name, NAME_CHARACTERS))


def _cut(text: str, longest: int) -> str:
    """Text whole when it has at most longest characters, or else its first longest and then how many more it had
    ("[468 more]")."""
    return text if len(text) <= longest else f"{text[:longest]}[{len(text) - longest} more]"


def plan_size(plan: Plan) -> Size | None:
    """How much a plan asks of its model: None when it calls none."""
    if not plan.calls_model:
        return None
    return Size(chars=len(plan.prompt), seconds=plan.params.get("duration_seconds", 0), images=len(plan.files))


def change_prompt(change: str, media: Literal["image", "video"], references: list[str]) -> str:
    """What a model is asked to change a take: the change as described, what each reference image shows, and to keep
    the rest, since without a mask it makes the whole take again. An image model gets the image it changes as its
    first image, so the references are numbered after it; a video model gets the clip and the images."""
    parts = [change]
    if references:
        first = 2 if media == "image" else 1
        shown = ", ".join(f"image {number} is {name}" for number, name in enumerate(references, first))
        lead = "The first image is the one to change. The others are" if media == "image" else "The images are"
        parts.append(f"{lead} references for the change: {shown}.")
    parts.append(f"Keep everything else in the {media} as it is.")
    return "\n\n".join(parts)
