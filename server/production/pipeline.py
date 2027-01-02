"""Produces scenes step by step, so the user can stop, edit, redo or pick takes at any point.

Every output is a slot of takes. A slot's state is worked out from what's on disk each time:

    pending  nothing generated yet
    done     the selected take was made from the current inputs
    skipped  there was nothing to generate for the current inputs
    failed   the last run failed at making it, or the selected take is unusable
    stale    the inputs changed since the selected take (or skip) was made

What the step's plan refuses (a sound effect that starts after its clip ends) isn't a failure: it's pending, or stale
with a take, saying why for as long as that holds, whether or not a run was tried meanwhile. A scene run leaves it, and
what's made from it, out, makes the rest, and then fails naming it.

A step can run for a target once all of its dependencies are done or skipped.
"""

import functools
import inspect
import logging
import random
import time
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any, Literal

import pydantic

from server.catalog import Catalog, ModelNotFoundError
from server.clients.base_client import BaseClient, MissingApiKeyError
from server.clients.errors import ProviderError
from server.clients.logged_client import Call
from server.clients.payloads import AudioOutput, SpeechInput, TextInput, Voice
from server.clients.rate_limits import asking_briefly
from server.clients.voices import VoiceCloning, Voices
from server.constants.ai_platforms import Model, ModelType
from server.costs.estimates import Estimator, OutputCosts, ProjectCosts, SceneCosts
from server.costs.ledger import ChargeKind, Ledger
from server.costs.prices import PriceSource
from server.deployment.keys import ApiKeyStore
from server.deployment.settings import DeploymentSettings
from server.logs import log_context, log_event
from server.production import changes, costs, crops, dependents, layers, trash
from server.production.captions import read_webvtt, render_srt
from server.production.context import ModelUse, OtherModelError, SeedSource, StepContext, client_for
from server.production.dependents import Dependent
from server.production.download_names import download_name
from server.production.drawn_views import DrawnViews
from server.production.editor import Timeline, edit_problems, timeline
from server.production.failures import Failure, failure_of
from server.production.graphics import read_graphic
from server.production.ids import new_id, new_project_id
from server.production.models import (
    DEFAULT_WORKFLOW,
    MAIN_IMAGE,
    MAX_SEED,
    AssetKind,
    ChangeReferences,
    Character,
    Cut,
    Document,
    Edge,
    Editing,
    ExtraImage,
    Graphic,
    LeftOutInput,
    Location,
    LoudnessTarget,
    ModelChoice,
    Owner,
    Project,
    Prop,
    SceneState,
    Script,
    Shot,
    Slot,
    Take,
    TakeInput,
    Track,
    TrackKind,
    VoiceSample,
    check_document_sizes,
    check_rules,
)
from server.production.names import Names, in_words, names, with_names
from server.production.outputs import output_key
from server.production.parts import LocationParts, StagingParts, of_location, of_staging
from server.production.staging import Set, Staging
from server.production.states import NEEDS_WORK, SATISFIED, STATE_WORDS, SlotState, output_state
from server.production.steps.assembly_step import AssemblyStep
from server.production.steps.base_step import ChangesContent, InputFile, Plan, Step, StepError
from server.production.steps.keyframe_step import FoundCrop, KeyframeStep, find_crop
from server.production.steps.lipsync_step import FoundSpeaker, LipSyncStep, find_speaker
from server.production.steps.plate_step import VIEW_WIDTH, view_size
from server.production.steps.reference_image_step import (
    must_match,
    must_match_message,
    picture_steps,
    shot_references,
)
from server.production.steps.registry import all_steps, step_label
from server.production.steps.restaging import passed_over
from server.production.steps.script_step import (
    ScriptStep,
    ScriptUse,
    changed_script,
    check_script_change,
    fits_set,
    kept_rules,
    prepare_script,
    script_change_prompt,
    script_uses,
    sets_in_words,
    told_sets,
    writes,
)
from server.production.steps.staged import (
    PLATE,
    SET,
    STAGING,
    StagingSettings,
    is_staged,
    no_staging,
    read_set,
    read_staging,
    set_take,
    set_target,
    shots_at,
    sign_files,
    sign_pictures,
    stageable,
    staged_locations,
    stages,
    staging_take,
    why_shot_unstaged,
    why_unstaged,
)
from server.production.steps.staging_step import StagingStep
from server.production.steps.tracks import track_steps
from server.production.store import ConcurrentEditError, ProjectNotFoundError, ProjectStore, SceneNotFoundError
from server.production.suggestions import (
    IMAGE_STEP,
    TEXT_STEP,
    Suggestion,
    SuggestionRequest,
    suggest,
)
from server.production.target import Action, Target, asset_target, bible_image_targets
from server.production.timing import scene_timeline
from server.production.trash import TrashedProject, TrashedScene
from server.production.uploads import read_sound, read_upload
from server.production.workflow import Workflow, WorkflowError, WorkflowFile, workflow_file, workflow_files

logger = logging.getLogger(__name__)

MAX_TRACK_BYTES = 30 * 1024 * 1024
MAX_VOICE_SAMPLE_BYTES = 10 * 1024 * 1024
# What a voice says when it's played before being chosen (voice_sample).
VOICE_SAMPLE_LINE = "Hello. This is how I sound when I read a line of your story."

# One of every step, by name. Which of them a project runs, in what order, is its workflow's (StepContext.workflow).
STEPS_BY_NAME = all_steps()
# The step of the bible's reference images, which every workflow makes; the asset methods' step unless they're given
# another (a location's set).
REFERENCES = "reference_image"
# The size, in pixels, of a set seen from above.
SET_VIEW_SIZE = 1024
# The longest side a staged shot's view can be asked for, in pixels: what its plate is drawn from.
SHOT_VIEW_SIZE = VIEW_WIDTH

class Keep(Enum):
    """For an argument that can also be set to None: leave the value as it is."""

    KEEP = "keep"


class OutputError(Exception):
    """An error that can be told in parts where it's about one output: the output and why, apart from the message,
    which names both ("Voice failed for scene 1, Shot 2: …"). They're for whoever names the output in their own words,
    as a job's failure does (Job.failure). Both are None for an error whose message is all there is to it."""

    def __init__(self, message: str, *, output: Action | None = None, reason: str | None = None) -> None:
        super().__init__(message)
        self.output = output
        self.reason = reason


class StepNotReadyError(OutputError):
    """A step's dependencies aren't done yet, or its inputs aren't available."""


class StepPutOffError(Exception):
    """A step's model was refused for a rate limit before it made anything, and whoever ran the step will start it
    again: nothing was saved, so its output is as it was."""


class StepFailedError(OutputError):
    """A step ran and failed. What went wrong making the output is also saved on its slot; what its plan refused before
    that isn't, since the output's status says it for as long as it holds."""


@dataclass(frozen=True)
class OtherModel:
    """The model that made an output's take in use, and the one a run would call now, when they differ, each as
    "platform/id"."""

    made_by: str
    now: str


@dataclass(frozen=True)
class SlotStatus:
    step: str
    target: Target
    state: SlotState
    ready: bool
    takes: int
    selected: int | None
    # What keeps it from being made now, or else why its last run failed, why its take is out of date or unusable, or
    # why it isn't needed.
    message: str | None = None
    # The seed the next run uses and where it comes from (StepContext.seed); None for a new one each run.
    seed: int | None = None
    seed_from: SeedSource | None = None
    # What the user has to do before it can run (Step.needs), such as marking the speaker's face; it isn't ready
    # until then.
    needs: str | None = None
    # Why its step refuses to make it as things are, once nothing else holds it back: a sound effect that starts after
    # its clip ends, say. It's what the step's own plan says, before any model is called, never a provider's refusal of
    # what it was asked, which is a failure. A job makes it only if that stops holding (see Readiness.refused).
    refusal: str | None = None
    # What's set on it for its model (Step.shown_settings): what the user set, such as lip sync's speaker, or turning it
    # off; and of a staging, whether the scene is staged at its place, whoever decided it.
    settings: dict[str, Any] = field(default_factory=dict)
    # While it needs work: what a scene run doesn't make that it waits for, directly or through what it's made from.
    # That's reference images that aren't done (made by their own jobs, see scene_work), outputs that need the user
    # first (needs), and outputs their step refuses to make (refusal). A scene run stops before an output with any, or
    # with needs or a refusal of its own.
    waits_for: list[Action] = field(default_factory=list)
    # While it's done: the outputs that need work and that it's made from, directly or through others that don't. Making
    # one of them may put it out of date, and a scene run then makes it again, and pays for it again. While it's skipped
    # because an edit of a video take removed it: the same for that video (and its lip sync), whose next take has no
    # edits, so the run may make it after all.
    remade_after: list[Action] = field(default_factory=list)
    # While it's done: which model made its take in use, when a run would call another now. Choosing another model
    # leaves a take done unless that model would get another request, so only this says so. None for a take the person
    # had a hand in, which another would lose (see _remakeable).
    other_model: OtherModel | None = None
    # What it's made from now (Step.affected_by), each by its output key (see outputs.py), such as
    # "keyframe/shot_02": another take of one may put it out of date, and what's made from it, and so on.
    made_from: list[str] = field(default_factory=list)
    # While it's done: the outputs its take in use was made without, as they are now, though it's to fit them
    # (Step.made_before): the sets of the places a script's scene is staged at that it was written before.
    made_before: list[Action] = field(default_factory=list)
    # While it's failed: whether that was only another take of it, so the one in use is still what its step would make,
    # and keeping it as it is loses nothing.
    failed_again: bool = False
    # What a run changes of its take in use, for the person to read before they ask for one, whatever its state, where
    # that isn't simply another take (Step.run_changes): what of a scene's staging it stages again, and that it goes
    # over what they changed in it, or in a location's set. None for the rest.
    run_changes: str | None = None


@dataclass(frozen=True)
class Refused:
    """An output that a run is to make and that its step refuses to make as things are (SlotStatus.refusal)."""

    action: Action
    # What people call its target (StepContext.describe).
    name: str
    reason: str

    def error(self, mid_sentence: bool = False) -> StepFailedError:
        """What a run that leaves it out ends with, in the words of one that tried it. mid_sentence: whether the words
        follow others in their sentence, as _step_failed has it."""
        message = _step_failed(self.action.step, self.name, self.reason, mid_sentence=mid_sentence)
        return StepFailedError(message, output=self.action, reason=self.reason)


@dataclass(frozen=True)
class SceneWork:
    """What's left of a scene for a run of it (see Pipeline.scene_work), each in step order."""

    # What it can make now.
    actions: list[Action]
    # What it can't, unless something it makes, or an edit, changes that.
    refused: list[Refused]


@dataclass(frozen=True)
class ScriptInUse:
    """A scene's script take in use: where it stands, and the project's rules it was written with (Script.rules), so a
    page can say which it was written before and change that take to keep to them."""

    take: int
    state: SlotState
    rules: list[str]


@dataclass(frozen=True)
class SceneSummary:
    number: int
    direction: str | None
    # The script's summary, or None while the scene has no usable script.
    summary: str | None
    shots: int
    # The first shot with a keyframe, to show the scene by.
    cover_shot: str | None
    # How many of the scene's outputs are in each state (only the states some are in).
    states: dict[SlotState, int]
    # Its script in use, or None while the scene has no usable script.
    script: ScriptInUse | None
    # What keeps its assembled video in use from being up to date: the steps, in order, with outputs that need work and
    # that it's made from, directly or through others that don't, and its own step while it has to be put together
    # again. An output that only failed at another take isn't among them, since the one in use is what its step would
    # make. Empty while it's up to date; None while none is in use. The whole film joins the video in use either way, so
    # this is how a page tells that the film shows the scene as it was.
    video_behind: list[str] | None
    # Whether bringing that video up to date can cost something: whether anything in the scene that needs work, or that
    # may have to be made again because of it, is made by a model that isn't free, or at a price that isn't known, or
    # with the script to be written again, whether any step's model isn't free (costs.can_cost). False while it's behind
    # nothing.
    update_can_cost: bool


@dataclass(frozen=True)
class UsedBy:
    """The scenes whose scripts use something of the project (Pipeline.script_uses), by number, in the order of the
    story: those in the project, and those in its trash, whose scripts it puts out of date as well, once they're
    restored."""

    scenes: list[int] = field(default_factory=list)
    trashed: list[int] = field(default_factory=list)


@dataclass(frozen=True)
class ShotNumbering:
    """A shot's ID and its sound effects' IDs, in the script's order."""

    id: str
    effects: list[str]


@dataclass(frozen=True)
class SceneNumbering:
    """A scene's number and its shots, in the script's order (none without a usable script). In a list of the project's
    scenes in order, it's how people number them: a scene by its place among them, a shot by its place in the script,
    and a sound effect by its place in its shot, each from 1. Scene numbers and shot and effect IDs are never reused, so
    what was made stays with what it was made for, and they keep gaps where things were deleted or written again."""

    number: int
    shots: list[ShotNumbering]


@dataclass(frozen=True)
class Blockers:
    """What decides whether an output can run (Pipeline._blockers), for its status, runs and workers alike: its direct
    dependencies, each with its state (one that isn't done or skipped holds it back), and what the user has to do
    first (Step.needs). True while something holds it back."""

    dependencies: dict[Action, SlotState]
    needs: str | None = None
    # What people call a target, for saying why it waits (StepContext.describe).
    name: Callable[[Target], str] = field(default=Target.describe, compare=False, repr=False)

    @property
    def waiting_on(self) -> list[Action]:
        """The dependencies that aren't done or skipped."""
        return [action for action, state in self.dependencies.items() if state not in SATISFIED]

    def __bool__(self) -> bool:
        return bool(self.waiting_on) or self.needs is not None

    def describe(self, target: Target) -> str:
        """Why the target can't run, such as "scene 1, Shot 2 waits on video for scene 1, Shot 2 (not made yet)"."""
        name = self.name(target)
        return self._told(f"{name} waits on", f"{name}: ")

    @property
    def reason(self) -> str:
        """The same where the target is named already: "Waits on video for scene 1, Shot 2 (not made yet)", or what the
        user has to do first."""
        return self._told("Waits on")

    def _told(self, waits: str, needs: str = "") -> str:
        """What holds it back, with the words before what it waits on, and before what the user has to do. Each output
        it waits on is said as the pages say it: by its step's label (step_label) and its state's words (STATE_WORDS),
        as in "reference images for character Hero (out of date)"."""
        reasons = []
        if self.waiting_on:
            waiting = ", ".join(
                f"{step_label(dep.step)} for {self.name(dep.target)} ({STATE_WORDS[self.dependencies[dep]]})"
                for dep in self.waiting_on
            )
            reasons.append(f"{waits} {waiting}")
        if self.needs is not None:
            reasons.append(f"{needs}{self.needs}")
        return "; ".join(reasons)


@dataclass(frozen=True)
class NotReady:
    """An output that a job is to make and that can't run as things are: what it's made from isn't done, or the user
    has something to do first (see Blockers)."""

    action: Action
    # Why, where the output is named already (Blockers.reason), and naming it (Blockers.describe). Said as it's found,
    # since a worker looks at other projects before it tells them, and each has its own names for things.
    reason: str
    described: str

    @classmethod
    def found(cls, action: Action, blockers: Blockers) -> "NotReady":
        """What holds the action back, in the words of the project being looked at."""
        return cls(action, blockers.reason, blockers.describe(action.target))

    def error(self, mid_sentence: bool = False) -> StepNotReadyError:
        """What a job that leaves it out ends with, in the words of a run that tried it. mid_sentence: whether the
        words follow others in their sentence, as _cant_run has it."""
        message = _cant_run(self.action.step, self.described, mid_sentence=mid_sentence)
        return StepNotReadyError(message, output=self.action, reason=self.reason)


@dataclass(frozen=True)
class Readiness:
    """Where an action stands, for a worker deciding whether to start it (Pipeline.readiness)."""

    state: SlotState
    blockers: Blockers
    # The model a run of it calls, or None when it calls none: its step has none, or its plan does without
    # (Plan.calls_model).
    model: Model | None
    # Whether its step is EXCLUSIVE.
    exclusive: bool
    # Set when its step refuses to make it as things are, once nothing else holds it back (as SlotStatus.refusal is).
    refused: Refused | None
    # The number of its take in use, when another model's can take its place without losing what the person did (see
    # _remakeable), or None: a redo that names its outputs makes only those (Job.remake).
    remakeable: int | None
    # Whether its scene still has a place for it (_placed): a run that names its outputs makes only those (Job.only).
    placed: bool


@dataclass(frozen=True)
class SetCheck:
    """What saving a location's set changed by hand would do (see Pipeline.set_check)."""

    # What it would put out of date that isn't already, or have more of made again, in every scene, in the order of the
    # story.
    out_of_date: list[Dependent]
    # What one take of each costs together, as far as it's known, and how many of them cost more than that, or can.
    cost: Decimal
    unknown: int
    # The set's take in use, by number, or None while it has none.
    take: int | None


@dataclass(frozen=True)
class SceneLength:
    """How long a scene runs as planned (see Pipeline.scene_length), in seconds."""

    seconds: float
    target_seconds: int | None
    # Each shot's clip length, by shot ID, in the script's order.
    shots: dict[str, float]


# Formats a captions take can be converted to when it's read.
CaptionFormat = Literal["srt"]


@dataclass(frozen=True)
class TakeFile:
    """A media take's file to send (see Pipeline.take_file): the file as it is (path), or converted (data)."""

    # The name to save it under, which starts with the project's title where its ID can't say it (download_name).
    filename: str
    # The same name starting with the project's ID, made of IDs alone, for a client that reads only plain names.
    plain_filename: str
    path: Path | None = None
    data: bytes | None = None
    media_type: str | None = None


@dataclass(frozen=True)
class ShotReferences:
    """Which reference images shots send their pictures' models (see Pipeline.shot_references)."""

    # Each step that sends reference images, with how many its model takes.
    limits: list[tuple[Step, int]]
    # For each shot, every reference image of what it shows, most important first, then the keyframes its stills are
    # drawn with, with the steps that send each.
    shots: list[list[tuple[Target, list[str]]]]
    # For each shot, the steps of limits that picture it (a shot's end frame only where it has one).
    pictured_by: list[list[str]]


@dataclass(frozen=True)
class ClonedVoice:
    """A voice made from a recording, now the speaker's voice on platform."""

    platform: str
    voice: Voice
    sample: VoiceSample


# Kinds of reason a model can't run now: retired; no client lists it (its client dropped it, or none is registered for
# it); its platform isn't run here (a public demo's); its client's libraries, or the service it runs the model on
# (Ollama, or the model in it), aren't on this server; its platform's API key isn't set or can't be read. The first
# two keep a model from being chosen (Pipeline.unavailable), but not a step of a project that has it from calling it:
# of them, only a model that no client can run at all keeps a step from running (no client is registered for its
# platform and type, or the one there is can't run it any more; Pipeline.cant_run, which never says retired).
type UnavailableKind = Literal["retired", "no_client", "not_run", "not_installed", "api_key"]


@dataclass(frozen=True)
class Unavailable:
    """Why a model can't run now: kind, for a client to choose its few words by; reason, in words for the person."""

    kind: UnavailableKind
    reason: str


@dataclass(frozen=True)
class StepModel:
    """The model a step of a project would call if it ran now (see Pipeline.step_models), and why it can't run here;
    None when it can."""

    step: Step
    model: Model
    cant_run: Unavailable | None


# Called before each target a run starts (on_start) or after each it finishes (on_done); raising from on_done stops
# the run before the next target.
OnAction = Callable[[Action], None]


def _logged(method):
    """Run a public method with its project and scene in the logging context."""
    signature = inspect.signature(method)

    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        arguments = signature.bind(self, *args, **kwargs).arguments
        with log_context(project=arguments.get("project_id"), scene=arguments.get("scene")):
            return method(self, *args, **kwargs)

    return wrapper


def _info(message: str, **fields) -> None:
    log_event(logger, logging.INFO, message, stacklevel=2, **fields)


class Pipeline:
    def __init__(
        self,
        store: ProjectStore | None = None,
        *,
        prices: PriceSource | None = None,
        ledger: Ledger | None = None,
        keys: ApiKeyStore | None = None,
        settings: DeploymentSettings | None = None,
    ) -> None:
        self.store = store or ProjectStore.from_settings()
        # The prices and limits this deployment set on the settings page, over the tracked files' (an invalid file
        # stops the process from starting).
        self.settings = settings or DeploymentSettings(self.store.sessions)
        # What model calls cost, and the record of every call (server/costs/).
        self.prices: PriceSource = prices or self.settings
        self.ledger = ledger or Ledger(self.store.sessions, self.prices)
        # Providers' API keys, as set on the settings page. Clients get theirs once the process gives the store to
        # BaseClient.use_key_source (the API and the worker do when they start).
        self.keys = keys or ApiKeyStore(self.store.sessions)
        self._views = DrawnViews()

    # Projects and the bible

    def create_project(
        self,
        title: str,
        premise: str,
        *,
        style: str = "",
        aspect_ratio: str = "16:9",
        loudness: LoudnessTarget = "web",
        project_id: str | None = None,
        models: dict[ModelType, ModelChoice] | None = None,
        seeds: dict[ModelType, int] | None = None,
        workflow: str = DEFAULT_WORKFLOW,
        workflow_choices: dict[str, str] | None = None,
        owner_id: int | None = None,
        new_id_suffix: Callable[[], str] | None = None,
    ) -> Project:
        """Create a project, owned by owner_id (the user who creates it, if one does). Every step of a type in models
        uses the model chosen for it; the others, the catalog's default model of their type. A chosen model must be
        runnable (see set_model).

        It runs the workflow, with the options picked in workflow_choices and the defaults of its other choices (see
        set_workflow).

        Every output made by a model of a type in seeds uses its seed (see set_project_seed); without seeds, each type
        gets one at random, so a project's outputs are repeatable from the start.

        Without project_id, its ID is made from the title, with a number when a project of another title has it; one of
        the same title refuses this one. With new_id_suffix, which makes a random suffix each time, it ends with one
        instead (a guest's projects do, so guests' titles never clash; see new_project_id). A project_id that's given
        is used as it is, without a suffix, and refused when a project has it, or had it until it was deleted, which is
        why the API takes none from a guest.
        """
        given = project_id
        if project_id is None:
            project_id = new_project_id(title, self.store.project_title, new_id_suffix)
        elif (title_there := self.store.project_title(project_id)) is not None:
            if title_there:
                raise ValueError(f"Project '{project_id}' already exists")
            raise ValueError(f"Project '{project_id}' was deleted, and a deleted project's ID isn't given again")
        if seeds is None:
            seeds = {model_type: _new_seed() for model_type in ModelType}
        for seed in seeds.values():
            _check_seed(seed)
        picked = _picked(workflow, workflow_choices or {})
        catalog = self.store.load_catalog()
        chosen = {
            model_type: _choosable(*_type_model(catalog, model_type, choice), self.keys)
            for model_type, choice in (models or {}).items()
        }
        defaults = {
            step.NAME: chosen.get(step.MODEL_TYPE) or catalog.default_model(step.MODEL_TYPE)
            for step in STEPS_BY_NAME.values()
            if step.MODEL_TYPE
        }
        project = Project(
            id=project_id,
            title=title,
            premise=premise,
            style=style,
            aspect_ratio=aspect_ratio,
            loudness=loudness,
            workflow=workflow,
            workflow_choices=picked,
            model_choices={
                step_name: ModelChoice(platform=model.platform, model_id=model.id)
                for step_name, model in defaults.items()
            },
            seeds=seeds,
        )
        try:
            self.store.save_project(project, owner_id=owner_id)
        except ConcurrentEditError:
            if given is not None:
                raise
            # Another project took the ID since it was chosen: it's chosen again beside that one.
            project.id = new_project_id(title, self.store.project_title, new_id_suffix)
            self.store.save_project(project, owner_id=owner_id)
        _info("project created", project=project.id)
        return project

    @_logged
    def load_project(self, project_id: str) -> Project:
        return self.store.load_project(project_id)

    @_logged
    def update_project(
        self,
        project_id: str,
        *,
        title: str | None = None,
        premise: str | None = None,
        style: str | None = None,
        aspect_ratio: str | None = None,
        loudness: LoudnessTarget | None = None,
    ) -> Project:
        project = self.store.load_project(project_id)
        changes = {
            "title": title, "premise": premise, "style": style, "aspect_ratio": aspect_ratio, "loudness": loudness,
        }
        updated = Project.model_validate(
            {**project.model_dump(), **{field: value for field, value in changes.items() if value is not None}}
        )
        self.store.save_project(updated)
        _info("project updated")
        return updated

    @_logged
    def set_workflow(self, project_id: str, workflow: str, choices: dict[str, str] | None = None) -> Project:
        """Change the project's workflow, or the options it picked: choices for the workflow's choices, the defaults
        for the others. Nothing is deleted: the takes of steps it no longer runs are kept, and back in use if it runs
        them again, and outputs whose requests change (such as a video that now makes the sound effects) go stale.
        Raises ValueError for a workflow or an option that doesn't exist."""
        project = self.store.load_project(project_id)
        project.workflow_choices = _picked(workflow, choices or {})
        project.workflow = workflow
        self._keep_finished(project)
        self.store.save_project(project)
        _info("workflow set", workflow=workflow, choices=project.workflow_choices)
        return project

    @_logged
    def workflow(self, project_id: str) -> Workflow:
        """The workflow the project runs, with the options it picked."""
        return self._context(project_id).workflow

    def workflows(self) -> list[WorkflowFile]:
        """Every workflow a project can run, the default first."""
        return list(workflow_files().values())

    @_logged
    def delete_project(self, project_id: str) -> None:
        """Move a project to the trash (server/production/trash.py), where it stays for TRASH_DAYS with everything made
        for it, and stop its jobs. A demo's guest's is deleted for good at once, whoever deletes it. Raises
        ProjectBusyError while something is made in it."""
        kept = trash.put_project(self.store, project_id)
        _info("project put in the trash")
        if not kept:
            self.delete_project_for_good(project_id)

    def trashed_projects(self, owner_id: int | None = None) -> list[TrashedProject]:
        """The projects in the trash, or with owner_id, those that user created, the last deleted first."""
        return trash.projects(self.store, owner_id)

    @_logged
    def restore_project(self, project_id: str) -> None:
        """Take a project out of the trash, with all that was made for it. Nothing is run."""
        trash.restore_project(self.store, project_id)
        _info("project restored")

    @_logged
    def delete_project_for_good(self, project_id: str) -> None:
        """Permanently delete a project in the trash: its bible, scenes, takes and media files."""
        files = trash.delete_project(self.store, project_id)
        _info("project deleted", files=files)

    @_logged
    def add_character(
        self, project_id: str, name: str, description: str, *, character_id: str | None = None
    ) -> Character:
        project = self.store.load_project(project_id)
        character_id = character_id or new_id(name, "character", _names_by_id(project.characters))
        character = Character(id=character_id, name=name, description=description)
        if project.character(character.id):
            raise ValueError(f"Character {character.id!r} already exists")
        project.characters.append(character)
        self.store.save_project(project)
        _info("character added", character=character.id)
        return character

    @_logged
    def add_location(
        self, project_id: str, name: str, description: str, *, location_id: str | None = None
    ) -> Location:
        project = self.store.load_project(project_id)
        location_id = location_id or new_id(name, "location", _names_by_id(project.locations))
        location = Location(id=location_id, name=name, description=description)
        if project.location(location.id):
            raise ValueError(f"Location {location.id!r} already exists")
        project.locations.append(location)
        self.store.save_project(project)
        _info("location added", location=location.id)
        return location

    @_logged
    def add_prop(
        self, project_id: str, name: str, description: str, *, must_match: bool = False, prop_id: str | None = None
    ) -> Prop:
        """Add a product, prop or logo. A must-match prop needs an uploaded reference image; none is generated."""
        project = self.store.load_project(project_id)
        prop_id = prop_id or new_id(name, "prop", _names_by_id(project.props))
        prop = Prop(id=prop_id, name=name, description=description, must_match=must_match)
        if project.prop(prop.id):
            raise ValueError(f"Prop {prop.id!r} already exists")
        project.props.append(prop)
        self.store.save_project(project)
        _info("prop added", prop=prop.id, must_match=must_match)
        return prop

    @_logged
    def update_character(
        self, project_id: str, character_id: str, *, name: str | None = None, description: str | None = None
    ) -> Character:
        project = self.store.load_project(project_id)
        character = _require(project.character(character_id), f"No character {character_id!r}")
        if name is not None:
            character.name = name
        if description is not None:
            character.description = description
        self.store.save_project(project)
        _info("character updated", character=character.id)
        return character

    @_logged
    def update_location(
        self, project_id: str, location_id: str, *, name: str | None = None, description: str | None = None
    ) -> Location:
        project = self.store.load_project(project_id)
        location = _require(project.location(location_id), f"No location {location_id!r}")
        if name is not None:
            location.name = name
        if description is not None:
            location.description = description
        self.store.save_project(project)
        _info("location updated", location=location.id)
        return location

    @_logged
    def update_prop(
        self,
        project_id: str,
        prop_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        must_match: bool | None = None,
    ) -> Prop:
        project = self.store.load_project(project_id)
        prop = _require(project.prop(prop_id), f"No prop {prop_id!r}")
        if name is not None:
            prop.name = name
        if description is not None:
            prop.description = description
        if must_match is not None:
            prop.must_match = must_match
        self.store.save_project(project)
        _info("prop updated", prop=prop.id)
        return prop

    @_logged
    def set_entry_seed(self, project_id: str, kind: AssetKind, entry_id: str, seed: int | None) -> None:
        """Set the seed of every reference image of a character, location or prop, over the project's image seed (an
        image's own pinned seed still wins), or with None, go back to the project's. Generated images go stale."""
        project = self.store.load_project(project_id)
        entry = _require(project.asset(kind, entry_id), f"No {kind} {entry_id!r}")
        if seed is not None:
            if must_match(entry):
                raise ValueError(must_match_message(entry.name))
            _check_seed(seed)
        entry.seed = seed
        self.store.save_project(project)
        _info("entry seed set" if seed is not None else "entry seed unset", kind=kind, entry=entry_id, seed=seed)

    @_logged
    def add_extra_image(
        self, project_id: str, kind: AssetKind, asset_id: str, label: str, *, description: str = "",
        image_id: str | None = None,
    ) -> ExtraImage:
        """Add a reference image of an entry besides its main one, such as a side view; its takes come next, made
        with the label (and the description, which stands in for the entry's) or uploaded. Scripts can then choose it
        for the shots it fits."""
        project = self.store.load_project(project_id)
        entry = _require(project.asset(kind, asset_id), f"No {kind} {asset_id!r}")
        if not label.strip():
            raise ValueError("An image needs a label saying what it shows")
        taken = {MAIN_IMAGE: MAIN_IMAGE, **{image.id: image.label for image in entry.extra_images}}
        image_id = image_id or new_id(label, "image", taken)
        image = ExtraImage(id=image_id, label=label.strip(), description=description.strip())
        if image.id == MAIN_IMAGE or entry.extra_image(image.id) is not None:
            raise ValueError(f"{entry.name} already has an image {image.id!r}")
        entry.extra_images.append(image)
        self.store.save_project(project)
        _info("image added", asset=f"{kind} {asset_id}", image=image.id)
        return image

    @_logged
    def update_extra_image(
        self, project_id: str, kind: AssetKind, asset_id: str, image_id: str, label: str | None = None, *,
        description: str | None = None,
    ) -> ExtraImage:
        """Change what an extra image shows, its label or its description (None leaves one as it is). A generated
        one goes stale, and with a new description, so do the pictures of the shots that chose it."""
        project = self.store.load_project(project_id)
        entry = _require(project.asset(kind, asset_id), f"No {kind} {asset_id!r}")
        image = _require(entry.extra_image(image_id), f"{entry.name} has no image {image_id!r}")
        if label is not None:
            if not label.strip():
                raise ValueError("An image needs a label saying what it shows")
            image.label = label.strip()
        if description is not None:
            image.description = description.strip()
        self.store.save_project(project)
        _info("image updated", asset=f"{kind} {asset_id}", image=image_id)
        return image

    @_logged
    def delete_entry(self, project_id: str, kind: AssetKind, entry_id: str) -> None:
        """Delete a character, location or prop with its reference images (their takes and files) and, for a
        character, the recording its voice was cloned from. Its tracks become the whole project's.

        Scripts that use it go stale (see ScriptStep.outdated), like those that use a deleted track, and say so;
        script_uses lists them beforehand.
        """
        project = self.store.load_project(project_id)
        entry = _require(project.asset(kind, entry_id), f"No {kind} {entry_id!r}")
        entries = project.entries(kind)
        del entries[[other.id for other in entries].index(entry_id)]
        for track in project.tracks:
            if track.owner is not None and (track.owner.kind, track.owner.id) == (kind, entry_id):
                track.owner = None
        _drop_asset_slots(project, kind, entry_id)
        self.store.save_project(project)
        if isinstance(entry, Character) and entry.voice_sample is not None:
            self.store.delete_media_file(entry.voice_sample.media_key)
        _info("entry deleted", asset=f"{kind} {entry_id}")

    @_logged
    def delete_extra_image(self, project_id: str, kind: AssetKind, asset_id: str, image_id: str) -> None:
        """Delete one of an entry's extra images with its takes and files. Scripts whose shots chose it go stale."""
        project = self.store.load_project(project_id)
        entry = _require(project.asset(kind, asset_id), f"No {kind} {asset_id!r}")
        entry.extra_images.remove(_require(entry.extra_image(image_id), f"{entry.name} has no image {image_id!r}"))
        _drop_asset_slots(project, kind, asset_id, image_id)
        self.store.save_project(project)
        _info("image deleted", asset=f"{kind} {asset_id}", image=image_id)

    # Documents and music tracks

    @_logged
    def add_document(self, project_id: str, name: str, text: str, *, document_id: str | None = None) -> Document:
        """Add text the script step and suggestions follow, such as a brief or brand guidelines."""
        project = self.store.load_project(project_id)
        document_id = document_id or new_id(name, "document", _names_by_id(project.documents))
        document = Document(id=document_id, name=name, text=text)
        if project.document(document.id):
            raise ValueError(f"Document {document.id!r} already exists")
        project.documents.append(document)
        check_document_sizes([d.text for d in project.documents])
        self.store.save_project(project)
        _info("document added", document=document.id, chars=len(text))
        return document

    @_logged
    def update_document(
        self, project_id: str, document_id: str, *, name: str | None = None, text: str | None = None
    ) -> Document:
        project = self.store.load_project(project_id)
        document = _require(project.document(document_id), f"No document {document_id!r}")
        changes = {"name": name, "text": text}
        updated = Document.model_validate(
            {**document.model_dump(), **{field: value for field, value in changes.items() if value is not None}}
        )
        project.documents[project.documents.index(document)] = updated
        check_document_sizes([d.text for d in project.documents])
        self.store.save_project(project)
        _info("document updated", document=document_id)
        return updated

    @_logged
    def set_rules(self, project_id: str, rules: list[str]) -> list[str]:
        """Replace the project's rules, which every script written or changed from now on keeps to. Scripts written
        before stay as they are (see Project.rules)."""
        project = self.store.load_project(project_id)
        project.rules = check_rules(rules)
        self.store.save_project(project)
        _info("rules set", rules=len(project.rules))
        return project.rules

    @_logged
    def delete_document(self, project_id: str, document_id: str) -> None:
        project = self.store.load_project(project_id)
        project.documents.remove(_require(project.document(document_id), f"No document {document_id!r}"))
        self.store.save_project(project)
        _info("document deleted", document=document_id)

    @_logged
    def add_track(
        self,
        project_id: str,
        name: str,
        data: bytes,
        *,
        description: str = "",
        kind: TrackKind = "music",
        owner: Owner | None = None,
        track_id: str | None = None,
    ) -> Track:
        """Add audio of the project's own (MP3, WAV, M4A, Ogg or FLAC) that scenes reuse: music, a sound effect or
        ambience, of the whole project or belonging to one of its characters, locations or props."""
        if len(data) > MAX_TRACK_BYTES:
            raise ValueError(f"A track can be at most {MAX_TRACK_BYTES // 1024 // 1024} MB")
        extension, seconds = read_sound(data)
        project = self.store.load_project(project_id)
        _check_owner(project, owner)
        track_id = track_id or new_id(name, "track", _names_by_id(project.tracks))
        if project.track(track_id):
            raise ValueError(f"Track {track_id!r} already exists")
        key, digest = self.store.write_track_file(project_id, track_id, data, extension)
        track = Track(id=track_id, name=name, description=description, kind=kind, owner=owner, media_key=key,
                      content_hash=digest, duration_seconds=seconds)
        project.tracks.append(track)
        try:
            self.store.save_project(project)
        except Exception:
            self.store.delete_media_file(key)
            raise
        _info("track added", track=track.id, kind=kind, seconds=seconds)
        return track

    @_logged
    def update_track(
        self,
        project_id: str,
        track_id: str,
        *,
        name: str | None = None,
        description: str | None = None,
        kind: TrackKind | None = None,
        owner: Owner | Literal[Keep.KEEP] | None = Keep.KEEP,
    ) -> Track:
        """Rename or describe a track, change its kind, or what it belongs to (None for the whole project). Scripts
        that use it as another kind go stale."""
        project = self.store.load_project(project_id)
        track = _require(project.track(track_id), f"No track {track_id!r}")
        if name is not None:
            track.name = name
        if description is not None:
            track.description = description
        if kind is not None:
            track.kind = kind
        if owner is not Keep.KEEP:
            _check_owner(project, owner)
            track.owner = owner
        self.store.save_project(project)
        _info("track updated", track=track_id)
        return track

    @_logged
    def replace_track_file(self, project_id: str, track_id: str, data: bytes) -> Track:
        """Give a track other audio, keeping its ID, which scripts refer to. Scenes that copied the old audio in go
        stale, since their plans hold the file's hash, and so does music made as a variation on it by a model that
        hears the track."""
        if len(data) > MAX_TRACK_BYTES:
            raise ValueError(f"A track can be at most {MAX_TRACK_BYTES // 1024 // 1024} MB")
        extension, seconds = read_sound(data)
        project = self.store.load_project(project_id)
        track = _require(project.track(track_id), f"No track {track_id!r}")
        old_key = track.media_key
        key, digest = self.store.write_track_file(project_id, track_id, data, extension)
        track.media_key, track.content_hash, track.duration_seconds = key, digest, seconds
        try:
            self.store.save_project(project)
        except Exception:
            if key != old_key:
                self.store.delete_media_file(key)
            raise
        if key != old_key:
            self.store.delete_media_file(old_key)
        _info("track replaced", track=track_id, seconds=seconds)
        return track

    @_logged
    def delete_track(self, project_id: str, track_id: str) -> None:
        """Delete a track and its file. Scenes whose music is a copy of it keep that copy."""
        project = self.store.load_project(project_id)
        track = _require(project.track(track_id), f"No track {track_id!r}")
        project.tracks.remove(track)
        self.store.save_project(project)
        self.store.delete_media_file(track.media_key)
        _info("track deleted", track=track_id)

    @_logged
    def track_path(self, project_id: str, track_id: str) -> Path:
        project = self.store.load_project(project_id)
        return self.store.media.path(_require(project.track(track_id), f"No track {track_id!r}").media_key)

    # Graphics

    @_logged
    def add_graphic(self, project_id: str, name: str, data: bytes, *, graphic_id: str | None = None) -> Graphic:
        """Add an image of the project's own (PNG, JPEG or WebP, kept as a PNG) that scenes' end cards show: a logo
        or a card, with transparency where it's a PNG with any."""
        png, width, height = read_graphic(data)
        project = self.store.load_project(project_id)
        graphic_id = graphic_id or new_id(name, "graphic", _names_by_id(project.graphics))
        if project.graphic(graphic_id):
            raise ValueError(f"Graphic {graphic_id!r} already exists")
        key, digest = self.store.write_graphic_file(project_id, graphic_id, png)
        graphic = Graphic(id=graphic_id, name=name, media_key=key, content_hash=digest, width=width, height=height)
        project.graphics.append(graphic)
        try:
            self.store.save_project(project)
        except Exception:
            self.store.delete_media_file(key)
            raise
        _info("graphic added", graphic=graphic.id, width=width, height=height)
        return graphic

    @_logged
    def rename_graphic(self, project_id: str, graphic_id: str, name: str) -> Graphic:
        project = self.store.load_project(project_id)
        graphic = _require(project.graphic(graphic_id), f"No graphic {graphic_id!r}")
        graphic.name = name
        self.store.save_project(project)
        _info("graphic renamed", graphic=graphic_id)
        return graphic

    @_logged
    def replace_graphic_file(self, project_id: str, graphic_id: str, data: bytes) -> Graphic:
        """Give a graphic another image, keeping its ID, which end cards refer to. Scenes that show it go stale,
        since their plans hold the file's hash."""
        png, width, height = read_graphic(data)
        project = self.store.load_project(project_id)
        graphic = _require(project.graphic(graphic_id), f"No graphic {graphic_id!r}")
        old_key = graphic.media_key
        key, digest = self.store.write_graphic_file(project_id, graphic_id, png)
        graphic.media_key, graphic.content_hash, graphic.width, graphic.height = key, digest, width, height
        try:
            self.store.save_project(project)
        except Exception:
            if key != old_key:
                self.store.delete_media_file(key)
            raise
        if key != old_key:
            self.store.delete_media_file(old_key)
        _info("graphic replaced", graphic=graphic_id, width=width, height=height)
        return graphic

    @_logged
    def delete_graphic(self, project_id: str, graphic_id: str) -> None:
        """Delete a graphic and its file. Scenes whose end card shows it can't be put together until it's changed."""
        project = self.store.load_project(project_id)
        graphic = _require(project.graphic(graphic_id), f"No graphic {graphic_id!r}")
        project.graphics.remove(graphic)
        self.store.save_project(project)
        self.store.delete_media_file(graphic.media_key)
        _info("graphic deleted", graphic=graphic_id)

    @_logged
    def graphic_path(self, project_id: str, graphic_id: str) -> Path:
        project = self.store.load_project(project_id)
        return self.store.media.path(_require(project.graphic(graphic_id), f"No graphic {graphic_id!r}").media_key)

    @_logged
    def set_voice(self, project_id: str, character_id: str | None, platform: str, voice_id: str) -> None:
        """Set a character's voice on a speech platform; character_id=None sets the narrator's voice."""
        project = self.store.load_project(project_id)
        if character_id is None:
            project.narrator_voices[platform] = voice_id
        else:
            _require(project.character(character_id), f"No character {character_id!r}").voices[platform] = voice_id
        self.store.save_project(project)
        _info("voice set", character=character_id or "narrator", platform=platform, voice=voice_id)

    @_logged
    def clone_voice(
        self, project_id: str, character_id: str | None, recording: bytes, *, consent_by: str | None
    ) -> ClonedVoice:
        """Make a character's (or, with None, the narrator's) voice from a recording of the speaker.

        The project's speech model clones it during the call, and the new voice becomes the speaker's voice on its
        platform. The recording is kept with the speaker, replacing an earlier one. consent_by is the user who
        confirmed they have the speaker's permission; without it, nothing is cloned.
        """
        if not consent_by:
            raise ValueError("Confirm that you have the speaker's permission to clone their voice")
        if len(recording) > MAX_VOICE_SAMPLE_BYTES:
            raise ValueError(f"A voice recording can be at most {MAX_VOICE_SAMPLE_BYTES // 1024 // 1024} MB")
        extension, seconds = read_sound(recording)
        ctx = self._context(project_id)
        project = ctx.project
        character = None
        if character_id is not None:
            character = _require(project.character(character_id), f"No character {character_id!r}")
        model = ctx.model(_speaking_step(ctx.workflow))
        client = BaseClient.get_client_class(model.platform, model.type)(model)
        if not model.supports_voice_cloning or not isinstance(client, VoiceCloning):
            raise ValueError(f"{model} can't clone voices; choose one of its voices instead")

        started = time.perf_counter()
        voice = client.clone_voice(f"{project.title}: {character.name if character else 'Narrator'}", recording)
        _info("voice cloned", character=character_id or "narrator", model=str(model), voice=voice.id,
              seconds=_since(started))
        key, digest = self.store.write_voice_sample_file(project_id, character_id, recording, extension)
        sample = VoiceSample(media_key=key, content_hash=digest, duration_seconds=seconds, consent_by=consent_by,
                             consent_at=datetime.now(UTC))
        if character is None:
            replaced, project.narrator_voice_sample = project.narrator_voice_sample, sample
            project.narrator_voices[model.platform] = voice.id
        else:
            replaced, character.voice_sample = character.voice_sample, sample
            character.voices[model.platform] = voice.id
        try:
            self.store.save_project(project)
        except Exception:
            # The provider keeps the new voice; it's only unused.
            self.store.delete_media_file(key)
            raise
        if replaced is not None and replaced.media_key != key:
            self.store.delete_media_file(replaced.media_key)
        return ClonedVoice(platform=model.platform, voice=voice, sample=sample)

    def voice_sample_path(self, project_id: str, character_id: str | None) -> Path:
        """The recording a character's (or, with None, the narrator's) voice was cloned from."""
        project = self.store.load_project(project_id)
        if character_id is None:
            sample = _require(project.narrator_voice_sample, "The narrator's voice wasn't cloned from a recording")
        else:
            character = _require(project.character(character_id), f"No character {character_id!r}")
            sample = _require(character.voice_sample, f"{character.name}'s voice wasn't cloned from a recording")
        return self.store.media.path(sample.media_key)

    @_logged
    def set_model(self, project_id: str, step_name: str, platform_name: str, model_id: str) -> None:
        """Choose the model a step uses. It must be in the catalog, of the step's type, not retired, and runnable."""
        step = _step(step_name)
        if step.MODEL_TYPE is None:
            raise ValueError(f"{step_name} doesn't use a model")
        model = _choosable(
            self.store.load_catalog().model(platform_name, model_id), step.MODEL_TYPE, step_name, self.keys
        )
        project = self.store.load_project(project_id)
        project.model_choices[step_name] = ModelChoice(platform=platform_name, model_id=model_id)
        self.store.save_project(project)
        _info("model chosen", step=step_name, model=str(model))

    @_logged
    def set_project_seed(self, project_id: str, model_type: ModelType, seed: int | None) -> None:
        """Set the seed every output made by a model of the type uses, unless its entry or the output itself has one,
        or with None, let each run pick a new one. It's kept while the type's model takes no seed, for when one that
        does is chosen. Outputs that use it go stale."""
        if seed is not None:
            _check_seed(seed)
        project = self.store.load_project(project_id)
        if seed is None:
            project.seeds.pop(model_type, None)
        else:
            project.seeds[model_type] = seed
        self.store.save_project(project)
        _info("project seed set" if seed is not None else "project seed unset", model_type=model_type.value,
              seed=seed)

    def suggest(self, request: SuggestionRequest, *, user_id: int | None = None) -> Suggestion:
        """Suggest a value for one field of a project being created or edited (see suggestions.py); saves nothing but
        the record of its model calls, for user_id. The suggestion says what they cost.

        An existing project's suggestions use the models its script, reference image, voice, music and sound steps
        use.
        """
        with log_context(project=request.project_id):
            step_name = TEXT_STEP
            if request.field == "image":
                step_name = IMAGE_STEP
            elif request.field == "audio":
                step_name = track_steps()[request.target_track().kind].NAME
            model = self._suggestion_model(request, step_name)
            # A voice is chosen from the voices of the model that will speak the lines.
            voices = []
            if request.field == "voice":
                speaking = _speaking_step(self._suggestion_workflow(request))
                voices = _voices(self._suggestion_model(request, speaking.NAME))
            calls: list[Call] = []
            try:
                # The person waits for it on the page, which gives up long before a job would.
                with asking_briefly():
                    suggestion = suggest(request, model, voices, on_call=calls.append)
            finally:
                priced = costs.record(self.ledger, calls, user_id=user_id, project_id=request.project_id,
                                      kind="suggestion")
            suggestion = replace(suggestion, cost=costs.total(priced))
            entry = request.entry
            # The model call itself is logged with its model and time.
            _info("suggestion made", field=request.field, entry=entry and f"{entry.kind} {entry.index}",
                  track=request.track)
            return suggestion

    def _suggestion_workflow(self, request: SuggestionRequest) -> Workflow:
        """The project's workflow, or without a project, the draft's."""
        if request.project_id is not None:
            return self._context(request.project_id).workflow
        return workflow_file(request.workflow).resolve(request.workflow_choices)

    def _suggestion_model(self, request: SuggestionRequest, step_name: str) -> Model:
        """The project's model for a step, or without a project, the draft's model of its type or the default one."""
        step = _step(step_name)
        if request.project_id is not None:
            return self._context(request.project_id).model(step)
        if step.MODEL_TYPE is None:
            raise ValueError(f"{step.NAME} doesn't use a model")
        catalog = self.store.load_catalog()
        choice = request.models.get(step.MODEL_TYPE)
        if choice is None:
            return catalog.default_model(step.MODEL_TYPE)
        return _usable(*_type_model(catalog, step.MODEL_TYPE, choice), self.keys)

    def available_models(self, model_type: ModelType | None = None) -> list[Model]:
        """Catalog models that can be chosen: not retired, and with a client that lists them."""
        return [
            model
            for model in self.store.load_catalog().models(model_type=model_type)
            if BaseClient.has_client(model)
        ]

    def unavailable(self, model: Model, keys: Mapping[str, bool] | None = None) -> Unavailable | None:
        """Why a model can't be chosen and run now; None when it can. That it's retired or that no client lists it
        comes first, then what keeps a step from running it (cant_run). keys: the API keys' status
        (ApiKeyStore.status()), read once for a list of models."""
        if model.retired:
            return Unavailable("retired", f"{model} is retired")
        if (reason := _no_client(model)) is not None:
            return Unavailable("no_client", reason)
        return self.cant_run(model, keys)

    def cant_run(self, model: Model, keys: Mapping[str, bool] | None = None) -> Unavailable | None:
        """Why a step that has the model can't run it now; None when it can. A retired model, or one its client doesn't
        list any more, still runs for a project that uses it, so neither is a reason here: only that no client can run
        it at all (_client_gone), which comes first. Then a demo's reason, then what isn't installed (the client's
        libraries, or the service it runs the model on), then the API key's. keys: as unavailable takes them."""
        if (reason := _client_gone(model)) is not None:
            return Unavailable("no_client", reason)
        if (reason := BaseClient.not_run(model.platform)) is not None:
            return Unavailable("not_run", reason)
        if (reason := _not_installed(model)) is not None:
            return Unavailable("not_installed", reason)
        if (reason := _key_problem(model.platform, self.keys, keys)) is not None:
            return Unavailable("api_key", reason)
        return None

    @_logged
    def step_models(self, project_id: str) -> list[StepModel]:
        """The model each step of the project's workflow would call if it ran now, in the workflow's order, with why
        it can't run here, if it can't (cant_run): the model saved for the step, or without one, its type's default,
        as a run takes it (StepContext.model). Steps that use no model aren't listed, nor one whose type has no
        default to take. No model is called to find out, and no provider asked; only Ollama, which models it has, as
        listing the models does (LocalTextClient.service_missing)."""
        ctx = self._context(project_id)
        keys = self.keys.status()
        # Several steps use one model (the image model draws reference images and keyframes), which is asked once.
        reasons: dict[str, Unavailable | None] = {}
        listed = []
        for step in ctx.workflow.steps:
            if step.MODEL_TYPE is None:
                continue
            try:
                model = ctx.model(step)
            except ModelNotFoundError:
                # The database keeps a model while a project has it, so this is a type without a default.
                continue
            if str(model) not in reasons:
                reasons[str(model)] = self.cant_run(model, keys)
            listed.append(StepModel(step, model, reasons[str(model)]))
        return listed

    def default_models(self) -> dict[ModelType, Model]:
        """The model new projects take for each type that has a default."""
        return self.store.load_catalog().defaults()

    def set_default_model(self, model_type: ModelType, platform: str, model_id: str) -> Model:
        """Make a model the one new projects take for its type. Existing projects keep their own choices."""
        model = self.store.load_catalog().model(platform, model_id)
        _choosable(model, model_type, f"The default {model_type.value} model", self.keys)
        self.store.set_default_model(platform, model_id)
        return self.store.load_catalog().model(platform, model_id)

    def voices(self, platform: str, model_id: str) -> list[Voice]:
        """The voices a speech model, or a video model that takes voices, offers, for characters and the narrator to
        choose from."""
        return _voices(self.store.load_catalog().model(platform, model_id))

    def voice_sample(
        self, platform: str, model_id: str, voice_id: str, *, user_id: int | None = None
    ) -> AudioOutput:
        """VOICE_SAMPLE_LINE spoken in one of a speech model's voices, to hear it before choosing it; saves nothing but
        the record of the call, for user_id.

        It runs the model, so for a voice with a recording from its provider (sample_url), play that instead.
        """
        model = _usable(
            self.store.load_catalog().model(platform, model_id), ModelType.SPEECH, "A voice sample", self.keys
        )
        if voice_id not in {voice.id for voice in _voices(model)}:
            raise LookupError(f"{model} has no voice {voice_id!r}")
        calls: list[Call] = []
        try:
            return client_for(model, on_call=calls.append).generate(SpeechInput(VOICE_SAMPLE_LINE, voice_id))
        finally:
            costs.record(self.ledger, calls, user_id=user_id, project_id=None, kind="voice_sample")

    def models_without_clients(self) -> list[Model]:
        """Catalog models (not retired) that can't be chosen because no client lists them: a type's default its client
        dropped, which the catalog sync keeps, or one whose client is gone."""
        return [model for model in self.store.load_catalog().models() if not BaseClient.has_client(model)]

    # Scenes

    @_logged
    def scenes(self, project_id: str) -> list[int]:
        return self.store.scene_numbers(project_id)

    @_logged
    def scene_summaries(self, project_id: str) -> list[SceneSummary]:
        """Every scene with its script's summary and how far along its outputs are, in scene order.

        This builds every scene's status, so it reads as much as calling status() for each.
        """
        summaries = []
        for ctx in self._scene_contexts(self.store.load_project(project_id)):
            number = ctx.current_scene.number
            try:
                script: Script | None = ctx.script()
            except StepError:
                script = None
            shots = script.shots if script else []
            statuses = self._statuses(ctx)
            states = Counter[SlotState](status.state for status in statuses)
            written = next((status for status in statuses if status.step == ScriptStep.NAME), None)
            in_use = None
            if script is not None and written is not None and written.selected is not None:
                in_use = ScriptInUse(written.selected, written.state, script.rules)
            keyframes = ctx.workflow.step("keyframe").targets(ctx) if ctx.workflow.uses("keyframe") else []
            cover = next((target.shot for target in keyframes if ctx.selected_take("keyframe", target)), None)
            video_behind = _video_behind(ctx, statuses)
            summaries.append(
                SceneSummary(
                    number=number,
                    direction=ctx.current_scene.direction,
                    summary=script.summary if script else None,
                    shots=len(shots),
                    cover_shot=cover,
                    states=dict(states),
                    script=in_use,
                    video_behind=video_behind,
                    update_can_cost=bool(video_behind) and costs.can_cost(self.ledger, ctx, [
                        Action(status.step, status.target) for status in statuses
                        if status.state in NEEDS_WORK or status.remade_after
                    ]),
                )
            )
        return summaries

    @_logged
    def numbering(self, project_id: str) -> list[SceneNumbering]:
        """Every scene with its shots and their sound effects, in order: how people number them (see SceneNumbering).
        It reads only the scripts, so it's cheap enough to ask for with every page."""
        if not self.store.project_exists(project_id):
            raise ProjectNotFoundError(f"No project {project_id!r}")
        numbering = []
        for number, content in self.store.selected_contents(project_id, ScriptStep.NAME).items():
            try:
                shots = Script.model_validate(content).shots if content is not None else []
            except pydantic.ValidationError:
                shots = []
            numbering.append(SceneNumbering(number, [
                ShotNumbering(shot.assigned_id, [effect.assigned_id for effect in shot.sounds]) for shot in shots
            ]))
        return numbering

    @_logged
    def load_scene(self, project_id: str, scene: int) -> SceneState:
        return self.store.load_scene(project_id, scene)

    @_logged
    def new_scene(
        self,
        project_id: str,
        direction: str | None = None,
        target_seconds: int | None = None,
        *,
        after: int | Literal["end"] | None = "end",
    ) -> int:
        """Add a scene to the story: directly after another, with None before the first, or at the end. Returns its
        number. As when a scene is moved, nothing goes out of date but the whole film."""
        self._context(project_id)
        number = self.store.next_scene_number(project_id)
        scene = SceneState(number=number, direction=direction, target_seconds=target_seconds)
        self.store.save_scene(project_id, scene, after=after)
        _info("scene created", scene=number)
        return number

    @_logged
    def delete_scene(self, project_id: str, scene: int) -> None:
        """Move a scene to the project's trash (server/production/trash.py), where it stays for TRASH_DAYS with its
        takes and media files, and stop its jobs. Raises ProjectBusyError while something is made in it.

        Other scenes keep their numbers, and the bible (characters, locations, reference images) is kept.
        """
        trash.put_scene(self.store, project_id, scene)
        _info("scene put in the trash")

    @_logged
    def move_scene(self, project_id: str, scene: int, after: int | None) -> None:
        """Move a scene in the story: directly after another, or with None, before the first. Nothing made in any scene
        goes out of date, since the scenes before one are only context for its script (ScriptStep.plan): the scripts
        written from now on go by the new order. The whole film goes out of date, and is made again without a model."""
        self._context(project_id)
        self.store.move_scene(project_id, scene, after)
        _info("scene moved", after=after)

    @_logged
    def trashed_scenes(self, project_id: str) -> list[TrashedScene]:
        """The scenes in the project's trash, the last deleted first."""
        self._context(project_id)
        return trash.scenes(self.store, project_id)

    @_logged
    def restore_scene(self, project_id: str, scene: int) -> None:
        """Put a scene in the trash back in the project, with all that was made for it. Nothing is run."""
        self._context(project_id)
        trash.restore_scene(self.store, project_id, scene)
        _info("scene restored")

    @_logged
    def delete_scene_for_good(self, project_id: str, scene: int) -> None:
        """Permanently delete a scene in the trash with its takes and media files."""
        self._context(project_id)
        files = trash.delete_scene(self.store, project_id, scene)
        _info("scene deleted", files=files)

    def purge_trash(self, now: datetime | None = None) -> int:
        """Permanently delete the projects, and the scenes of every project, whose time in the trash is up; returns how
        many. now: when it is, instead of the database's time."""
        return trash.purge(self.store, now)

    @_logged
    def shot_references(self, project_id: str, shots: list[Shot]) -> ShotReferences:
        """Which reference images shots would send, such as those of a script being edited before it's saved, so a
        client can say which are left out when a model takes fewer."""
        ctx = self._context(project_id)
        steps = picture_steps(ctx)
        return ShotReferences(
            limits=[(step, ctx.model(step).max_reference_images) for step in steps],
            shots=[shot_references(ctx, shot, keyframes=True) for shot in shots],
            pictured_by=[[step.NAME for step in steps if step.pictures(ctx, shot)] for shot in shots],
        )

    @_logged
    def script_uses(self, project_id: str) -> list[tuple[ScriptUse, UsedBy]]:
        """What the scenes' selected scripts use of the project (see script_uses), each with the scenes whose script
        uses it, those in the trash apart, so a client can say which scripts deleting or changing it puts out of
        date."""
        ctx = self._context(project_id)
        found: dict[ScriptUse, UsedBy] = {}
        for number in self.store.scene_numbers(project_id):
            try:
                script = ctx.script(self.store.load_scene(project_id, number))
            except StepError:
                continue
            for use in script_uses(script):
                found.setdefault(use, UsedBy()).scenes.append(number)
        for number, script in trash.scripts(self.store, project_id).items():
            for use in script_uses(script):
                found.setdefault(use, UsedBy()).trashed.append(number)
        return list(found.items())

    @_logged
    def set_direction(self, project_id: str, scene: int, direction: str | None) -> None:
        state = self.store.load_scene(project_id, scene)
        state.direction = direction
        self.store.save_scene(project_id, state)
        _info("direction changed")

    @_logged
    def set_target_seconds(self, project_id: str, scene: int, seconds: int | None) -> None:
        """Set about how long the scene should run, which its script is written to; None leaves it to the story."""
        state = self.store.load_scene(project_id, scene)
        state.target_seconds = seconds
        self.store.save_scene(project_id, state)
        _info("target length changed", target_seconds=seconds)

    @_logged
    def set_edges(self, project_id: str, scene: int, opening: Edge, ending: Edge) -> None:
        """Set how the scene opens and ends: its fades from and to black, and the black held before and after it."""
        state = self.store.load_scene(project_id, scene)
        state.editing = state.editing.model_copy(update={"opening": opening, "ending": ending})
        self.store.save_scene(project_id, state)
        _info("edges changed")

    @_logged
    def set_cut(self, project_id: str, scene: int, shot: str, cut: Cut) -> None:
        """Set how a shot of the scene's script begins after the one before it; a straight cut removes the choice."""
        ctx = self._context(project_id, scene)
        shot_ids = [each.assigned_id for each in ctx.script().shots]
        if shot not in shot_ids:
            raise LookupError(f"That shot isn't in {ctx.scene_name(scene)}'s script any more")
        if shot == shot_ids[0]:
            raise ValueError(
                f"{ctx.shot_name(shot)} is the scene's first shot, so no shot comes before it; its fade in is the "
                "scene's"
            )
        state = ctx.current_scene
        cuts = {key: value for key, value in state.editing.cuts.items() if key != shot}
        if cut.kind != "cut":
            cuts[shot] = cut
        state.editing = state.editing.model_copy(update={"cuts": cuts})
        self.store.save_scene(project_id, state)
        _info("cut changed", shot=shot, kind=cut.kind)

    @_logged
    def scene_length(self, project_id: str, scene: int) -> SceneLength:
        """How long the scene runs: each shot's clip length (the picture in use, or until there's one, as planned from
        its voice take and its planned seconds; see clip_in_use_seconds), put together with its transitions and black
        (see scene_timeline)."""
        ctx = self._context(project_id, scene)
        laid_out = scene_timeline(ctx, scene)
        shots = {time.shot.assigned_id: time.clip_seconds for time in laid_out.shots}
        return SceneLength(seconds=laid_out.seconds, target_seconds=ctx.current_scene.target_seconds, shots=shots)

    @_logged
    def timeline(self, project_id: str, scene: int) -> Timeline:
        """The scene along its timeline, as its editor shows it: each shot's place, with the takes it plays, its line
        and its effects; the music and the ambience; and what doesn't fit as it's edited now."""
        return timeline(self._context(project_id, scene), scene)

    @_logged
    def edit_scene(self, project_id: str, scene: int, editing: Editing) -> None:
        """Save how the scene is put together (its editing, whole). The script stays as it is: what's edited about a
        shot, its line and effects included, belongs to its video take. Only the subtitles and the assembled scene go
        out of date, and the lip sync of a lip-synced line that moves. Raises ValueError for an edit the scene can't be
        put together with, and saves nothing then."""
        ctx = self._context(project_id, scene)
        ctx.current_scene.editing = editing
        problems = edit_problems(ctx, scene)
        if problems:
            raise ValueError(problems[0])
        ctx.save()
        _info("scene edited")

    @_logged
    def script(self, project_id: str, scene: int) -> Script:
        """The scene's selected script."""
        return self._context(project_id, scene).script()

    # Status

    @_logged
    def status(self, project_id: str, scene: int) -> list[SlotStatus]:
        return self._statuses(self._context(project_id, scene))

    @_logged
    def next_actions(self, project_id: str, scene: int) -> list[Action]:
        """Every (step, target) that a scene run can make now (see scene_work), in step order."""
        return self.scene_work(project_id, scene).actions

    @_logged
    def scene_work(
        self, project_id: str, scene: int, coming: Callable[[Action], bool] = lambda image: False,
        without: Collection[str] = (),
    ) -> SceneWork:
        """The outputs that a scene run makes, that need work and whose dependencies are done: those it can make now,
        and those their step refuses as things are, which it never tries. What's made from a refused one waits for it
        (SlotStatus.waits_for). Reference images are in neither: they're the project's, made by their own jobs and
        checked before the shots that use them, so what's made from one that isn't done waits for it too. What the run
        would have to make again, since something behind it is still to be made, is left for later, so it's paid for
        once (see _survey). coming: whether a reference image is being made by a job the run waits for; what's behind
        one is left for later too. without: the steps the run was asked to leave out (Job.without). Their outputs are
        in neither, so it doesn't make them, isn't failed for one that's refused, and ends without them."""
        ctx = self._context(project_id, scene)
        actions, refused = [], []
        statuses, early = self._survey(ctx, coming)
        for status in statuses:
            if status.step in without:
                continue
            if status.state not in NEEDS_WORK or not status.ready or status.target.is_asset:
                continue
            action = Action(status.step, status.target)
            if status.refusal is None:
                if action not in early:
                    actions.append(action)
            else:
                refused.append(Refused(action, ctx.describe(status.target), status.refusal))
        return SceneWork(actions, refused)

    # Running

    @_logged
    def run(
        self,
        project_id: str,
        scene: int,
        step_name: str,
        shot: str | None = None,
        *,
        effect: str | None = None,
        location: str | None = None,
        on_start: OnAction | None = None,
        on_done: OnAction | None = None,
    ) -> list[Target]:
        """Run a step for every target that needs work (or just one shot or effect, or one of the scene's places, by
        its location), returning the targets run."""
        return self._run(project_id, scene, step_name, shot, effect, location, redo=False, on_start=on_start,
                         on_done=on_done)

    @_logged
    def redo(
        self,
        project_id: str,
        scene: int,
        step_name: str,
        shot: str | None = None,
        *,
        effect: str | None = None,
        location: str | None = None,
        on_start: OnAction | None = None,
        on_done: OnAction | None = None,
    ) -> list[Target]:
        """Generate a new take for every target (or just one shot, effect or place), even ones that are already done."""
        return self._run(project_id, scene, step_name, shot, effect, location, redo=True, on_start=on_start,
                         on_done=on_done)

    @_logged
    def run_next(self, project_id: str, scene: int, *, on_start: OnAction | None = None) -> Action | None:
        """Run the first available action, returning it, or None when nothing can run."""
        actions = self.next_actions(project_id, scene)
        if not actions:
            return None
        action = actions[0]
        ctx = self._context(project_id, scene)
        if on_start is not None:
            on_start(action)
        self._run_target(ctx, ctx.workflow.step(action.step), action.target)
        return action

    @_logged
    def run_all(
        self, project_id: str, scene: int, *, on_start: OnAction | None = None, on_done: OnAction | None = None
    ) -> list[Action]:
        """Run actions until nothing can run (scene_work: never reference images, so what waits for one that isn't
        done is left as it is); a failure stops it and raises StepFailedError. An output its step refuses to make
        doesn't stop it: the rest is made, then this raises StepFailedError for the first that's still refused."""
        done = []
        started = time.perf_counter()
        while (action := self.run_next(project_id, scene, on_start=on_start)) is not None:
            if done and done[-1] == action:
                raise RuntimeError(f"{action.step} for {action.target.describe()} still needs work after running")
            done.append(action)
            if on_done is not None:
                on_done(action)
        refused = self.scene_work(project_id, scene).refused
        _info("scene run finished", actions=len(done), refused=len(refused) or None, seconds=_since(started))
        if refused:
            raise refused[0].error()
        return done

    @_logged
    def targets(
        self, project_id: str, scene: int, step_name: str, shot: str | None = None, *, effect: str | None = None,
        location: str | None = None, redo: bool = False,
    ) -> list[Target]:
        """What run (or redo, with redo) would run, without checking that it's ready."""
        ctx = self._context(project_id, scene)
        return self._targets(ctx, ctx.workflow.step(step_name), scene, shot, effect, location, redo=redo)

    @_logged
    def readiness(
        self, project_id: str, scene: int | None, actions: Collection[Action], *, change: bool = False
    ) -> dict[Action, Readiness]:
        """What a worker needs to know to start each action (in the scene, or of bible assets with None). change:
        whether it's to change a take of each, which always calls the step's model, whatever the output's plan does (a
        cropped keyframe's calls none)."""
        ctx = self._context(project_id, scene)
        readiness = {}
        for action in actions:
            step = ctx.workflow.step(action.step)
            standing = output_state(ctx, step, action.target)
            blockers = self._blockers(ctx, step, action.target)
            refusal = None if blockers else standing.refusal
            remakeable = _remakeable(ctx, step, action.target, standing.plan)
            readiness[action] = Readiness(
                state=standing.state,
                blockers=blockers,
                model=ctx.model_called(step, None if change else standing.plan),
                exclusive=step.EXCLUSIVE,
                refused=None if refusal is None else Refused(action, ctx.describe(action.target), refusal),
                remakeable=None if remakeable is None else remakeable.number,
                placed=_placed(ctx, step, action.target),
            )
        return readiness

    @_logged
    def run_target(
        self,
        project_id: str,
        scene: int | None,
        action: Action,
        *,
        redo: bool = False,
        instead_of: int | None = None,
        named: bool = False,
        user_id: int | None = None,
        use: ModelUse | None = None,
    ) -> bool:
        """Run a step for one target (in the scene, or a bible asset's with None), from the project as it is now, so
        it sees what other runs saved. Unless it's a redo, an output that no longer needs work (another run made it) is
        left as it is. instead_of: the take in use that a redo is to replace, when it's only for that one (Job.remake);
        with another in use by now, or none that can be made again without losing what the person did to it
        (_remakeable), the output is left as it is too, and this returns False. named: whether the run is only for
        outputs it names (Job.only), so one that has lost its place in the scene is left too, and this returns False for
        whatever is left. Its model calls are recorded for user_id. use: what a job's run may ask of models, which is
        told of each call that succeeded, and of each rate limit that refused one before anything was made. When every
        call was refused so, and it says each is worth waiting out, this raises StepPutOffError and leaves the output as
        it was, for the target to be started again; otherwise the step fails, as after any error. When the output needs
        another model than the one use is for, this raises OtherModelError, with no call made and nothing saved."""
        ctx = self._context(project_id, scene, user_id=user_id, use=use)
        step = ctx.workflow.step(action.step)
        if named and not _placed(ctx, step, action.target):
            _info("not in the scene any more", step=step.NAME, target=action.target.describe())
            return False
        if step.SCOPE == "place" and not _placed(ctx, step, action.target):
            # The scene has moved since it was asked for. What's there stays, for when it's staged there again.
            refusal = _not_staged_there(ctx, step, action.target)
            raise StepNotReadyError(refusal, output=action, reason=refusal)
        if not redo and output_state(ctx, step, action.target).state not in NEEDS_WORK:
            _info("step not needed", step=step.NAME, target=action.target.describe())
            return not named
        if instead_of is not None:
            take = _remakeable(ctx, step, action.target, output_state(ctx, step, action.target).plan)
            if take is None or take.number != instead_of:
                _info("take to replace not in use", step=step.NAME, target=action.target.describe(), take=instead_of)
                return False
        self._run_target(ctx, step, action.target)
        return True

    @_logged
    def fail_target(self, project_id: str, scene: int | None, action: Action, message: str) -> StepFailedError:
        """Record that a target failed without running (its model's limit for the day is used up, say), as a failed
        run records its error, so it shows up in status and can be retried; returns the error to raise. A change of a
        take goes through fail_change instead, since it leaves its output as it was."""
        ctx = self._context(project_id, scene)
        slot = ctx.slot(action.step, action.target)
        slot.error = message
        self.store.save_slot(project_id, action.step, action.target, slot)
        with log_context(step=action.step, target=action.target.describe()):
            log_event(logger, logging.WARNING, "step failed", error=message)
        return StepFailedError(
            _step_failed(action.step, ctx.describe(action.target), message), output=action, reason=message
        )

    # Editing

    @_logged
    def edit_script(self, project_id: str, scene: int, script: Script) -> None:
        """Save an edited script as a new take. Shots keep their IDs; shots without one get a new ID."""
        ctx = self._context(project_id, scene)
        # Editing by hand applies no rule and fits no set: the edit keeps to those the take in use was written with. A
        # script first written by hand has no rules, and records the sets as they are, which whoever wrote it could see.
        in_use = ctx.selected_take(ScriptStep.NAME, Target.for_scene(scene))
        if in_use is None or in_use.content is None:
            kept = {"rules": [], "sets": sets_in_words(ctx)}
        else:
            before = Script.model_validate(in_use.content)
            kept = {"rules": before.rules, "sets": before.sets}
        take = self._add_script_take(ctx, script.model_copy(update=kept))
        ctx.save()
        _info("script edited", take=take.number)

    @_logged
    def edit_set(self, project_id: str, location: str, set_: Set, *, take: int | None = None) -> None:
        """Save a location's set changed by hand as a new take, in use. take: the one it was changed from, if that's
        known: with another in use by now, nothing is saved (ConcurrentEditError), as with a staging (edit_staging)."""
        ctx = self._context(project_id)
        step, target = self._asset(ctx, SET, "location", location, None)
        in_use = ctx.slot(step.NAME, target).selected
        if take is not None and take != in_use:
            place = ctx.project.location(location)
            name = location if place is None else place.name
            now = f"{name} has no set now" if in_use is None else f"{name}'s set is take {in_use} now"
            raise ConcurrentEditError(f"Nothing was saved: {now}, and this was changed from take {take}")
        new = self._add_edited(ctx, step, target, set_.model_dump(mode="json"))
        _info("set edited", location=location, take=new.number)

    @_logged
    def set_check(self, project_id: str, location: str, set_: Set, *, user_id: int | None = None) -> SetCheck:
        """What saving a location's set changed by hand would put out of date in every scene that isn't already, or have
        more of made again, with why for a staging that no longer fits it (see dependents.put_out_by), and what it costs
        to make those again, as user_id works. It counts a whole take of each, while a staging of which only a part is
        staged again leaves what's drawn from the rest as it is. With it, the set's take in use. Nothing is saved."""
        ctx = self._context(project_id)
        output = Action(SET, self._asset(ctx, SET, "location", location, None)[1])
        content = set_.model_dump(mode="json")
        estimator = Estimator.for_user(self.ledger, user_id)
        out_of_date, cost, unknown = [], Decimal(0), 0
        for scene in self._scene_contexts(ctx.project):
            found = dependents.put_out_by(scene, output, content)
            if not found:
                continue
            # As they'd be made once it's saved: a staging that a prop is only taken out of now can lose someone's seat.
            with dependents.with_content(scene, output, content):
                known, not_known = costs.of_takes(estimator, scene, found)
            out_of_date, cost, unknown = [*out_of_date, *found], cost + known, unknown + not_known
        return SetCheck(out_of_date, cost, unknown, ctx.slot(SET, output.target).selected)

    @_logged
    def edit_staging(self, project_id: str, scene: int, staging: Staging, *, take: int | None = None) -> None:
        """Save a scene's staging at one of its places (the staging's location), changed by hand, as a new take, in use,
        raising ValueError for one that doesn't fit the scene (see check_staging). take: the one it was changed from, if
        that's known: with another in use there by now, which whoever changed it hasn't seen, nothing is saved
        (ConcurrentEditError)."""
        ctx = self._context(project_id, scene)
        step, target, problems = _staging_problems(ctx, staging)
        in_use = ctx.slot(step.NAME, target).selected
        if take is not None and take != in_use:
            now = f"has no staging now, and this was changed from take {take}"
            if in_use is not None:
                now = f"is staged as take {in_use} now, and this was changed from take {take}"
            raise ConcurrentEditError(f"Nothing was saved: the {names().scene} {now}")
        if problems:
            raise ValueError("; ".join(problems))
        new = self._add_edited(ctx, step, target, staging.model_dump(mode="json"))
        _info("staging edited", location=staging.location, take=new.number)

    @_logged
    def staging_check(
        self, project_id: str, scene: int, staging: Staging
    ) -> tuple[list[str], list[Dependent], int | None]:
        """What edit_staging would refuse a scene's staging changed by hand for; when it wouldn't, what saving it would
        put out of date that isn't already (see dependents.put_out_by); and its place's take in use, by number. Nothing
        is saved."""
        ctx = self._context(project_id, scene)
        step, target, problems = _staging_problems(ctx, staging)
        output = Action(step.NAME, target)
        in_use = ctx.slot(step.NAME, target).selected
        if not problems:
            try:
                _plan_by_hand(ctx, step, target)
            except (StepNotReadyError, ValueError) as error:
                problems = [str(error)]
        if problems:
            return problems, [], in_use
        return [], dependents.put_out_by(ctx, output, staging.model_dump(mode="json")), in_use

    def _add_edited(self, ctx: StepContext, step: Step, target: Target, content: dict[str, Any]) -> Take:
        """Save JSON content changed by hand as a new take of an output, in use. Like an uploaded take, it counts as
        made from what the step is made from now."""
        plan = _plan_by_hand(ctx, step, target)
        slot = ctx.slot(step.NAME, target)
        based_on = ctx.basis(step, target, slot.selected_take(), content)
        take = self.store.add_take(ctx.project.id, step.NAME, target, slot, content=content,
                                   input_hash=ctx.plan_hash(plan), source="edited", based_on=based_on)
        if step.NAME == SET:
            self._keep_finished(ctx.project)
        ctx.save()
        return take

    @_logged
    def set_of(self, project_id: str, location: str) -> Set | None:
        """A location's set in use, or None while it has none."""
        ctx = self._context(project_id)
        step, target = self._asset(ctx, SET, "location", location, None)
        take = ctx.selected_take(step.NAME, target)
        return None if take is None or take.content is None else read_set(take)

    @_logged
    def staging_of(self, project_id: str, scene: int, location: str | None = None) -> Staging | None:
        """A scene's staging in use at one of its places (without a location, the one it's staged at, raising ValueError
        when there are several), or None while it has none, or isn't staged anywhere."""
        ctx = self._context(project_id, scene)
        ctx.workflow.step(STAGING)
        if location is None and not staged_locations(ctx):
            return None
        take = ctx.selected_take(STAGING, self._made_target(ctx, STAGING, scene, None, location=location))
        return None if take is None or take.content is None else read_staging(take)

    @_logged
    def shot_view(self, project_id: str, scene: int, shot: str, *, size: int | None = None) -> bytes:
        """A staged shot's view, as a PNG: the set from its camera, with its characters where the staging places
        them, each in their figure's colour, and the extras in grey, its longer side size pixels (as large as a plate is
        drawn from without it). For checking a staging before anything is drawn from it. StepNotReadyError while
        there's no staging at the shot's place, or the place has no set, and ValueError for a shot that isn't staged."""
        ctx = self._context(project_id, scene)
        ctx.workflow.step(STAGING)
        found = self._shot(ctx, scene, shot)
        if found.location is None or not is_staged(ctx, found):
            raise ValueError(f"{ctx.shot_name(shot)} isn't staged")
        _, staging, set_ = _staged(ctx, found.location)
        if shot not in staging.shots:
            raise ValueError(f"The staging has no camera for {ctx.shot_name(shot)}")
        width, height = view_size(ctx.project.aspect_ratio)
        if size is not None:
            width, height = (max(1, round(side * size / max(width, height))) for side in (width, height))
        files = sign_files(ctx, staging.location, set_)
        characters = found.characters

        def draw() -> bytes:
            signs = sign_pictures(ctx, set_, files)
            return layers.encode(layers.staged_layers(set_, staging, shot, characters, width, height, signs).everyone)

        made_of = ["shot", _json(set_), _json(staging), shot, characters, width, height, _hashes(files)]
        return self._views.get(made_of, draw)

    @_logged
    def staging_parts(self, project_id: str, scene: int, location: str | None = None) -> StagingParts:
        """What there is to draw of a scene's staging in use at one of its places (as staging_of has it; see
        parts.of_staging), for a client that draws it itself, of the shots that are staged there now;
        StepNotReadyError while there's no staging there, or the place has no set."""
        ctx = self._context(project_id, scene)
        ctx.workflow.step(STAGING)
        if location is None and not staged_locations(ctx):
            raise StepNotReadyError(no_staging(ctx))
        target = self._made_target(ctx, STAGING, scene, None, location=location)
        take, staging, set_ = _staged(ctx, target.location_id)
        characters = {shot.assigned_id: shot.characters for shot in shots_at(ctx, ctx.shots(), staging.location)}
        return of_staging(ctx.project, set_, staging, characters, _sign_takes(ctx, staging.location, set_), take.number)

    @_logged
    def set_parts(self, project_id: str, location: str) -> LocationParts:
        """What there is to draw of a location's set in use (see parts.of_location), as staging_parts says it of a
        staging: before any scene is staged there; StepNotReadyError while it has no set."""
        ctx = self._context(project_id)
        self._asset(ctx, SET, "location", location, None)
        try:
            take = set_take(ctx, location)
            set_ = read_set(take)
        except StepError as error:
            raise StepNotReadyError(str(error)) from error
        return of_location(set_, _sign_takes(ctx, location, set_), take.number)

    @_logged
    def set_view(self, project_id: str, location: str, scene: int | None = None, *, image: str | None = None,
                 size: int = SET_VIEW_SIZE) -> bytes:
        """A location's set as a PNG, its longer side size pixels: seen from straight above, with a scene's staging
        where it starts, if given; or with image (a reference image's ID, MAIN_IMAGE for the main one), empty, from
        where the set says that image's camera stood, in the shape of its take in use. StepNotReadyError while there's
        no set (or no staging, or no take of the image), and LookupError for an image the set has no camera of."""
        ctx = self._context(project_id, scene)
        if image is not None and scene is not None:
            raise ValueError("A set is seen with a scene's staging from above, not from where an image's camera stood")
        self._asset(ctx, SET, "location", location, None)
        if scene is not None:
            self._made_target(ctx, STAGING, scene, None, location=location)
        try:
            set_ = read_set(set_take(ctx, location))
            staging = None if scene is None else read_staging(staging_take(ctx, location))
        except StepError as error:
            raise StepNotReadyError(str(error)) from error
        if image is None:
            shown = None if staging is None else passed_over(ctx, staging).cast
            return self._views.get(
                ["above", _json(set_), staging and _json(staging), shown and [_json(each) for each in shown], size],
                lambda: layers.encode(layers.set_view(set_, size, size, staging, shown)),
            )
        target = asset_target(ctx.project, "location", location, None if image == MAIN_IMAGE else image)
        camera = set_.camera_of(image)
        if camera is None:
            raise LookupError(f"The set doesn't say where the camera of {ctx.describe(target)} stood")
        try:
            taken = layers.decode(ctx.read_media(ctx.selected_media(REFERENCES, target).take))
        except StepError as error:
            raise StepNotReadyError(str(error)) from error
        files = sign_files(ctx, location, set_)
        height, width = taken.shape[:2]
        width, height = (max(1, round(side * size / max(width, height))) for side in (width, height))
        return self._views.get(
            ["from", _json(set_), _json(camera), width, height, _hashes(files)],
            lambda: layers.encode(
                layers.empty_view(set_, camera, (), sign_pictures(ctx, set_, files), width, height)
            ),
        )

    def _add_script_take(self, ctx: StepContext, script: Script) -> Take:
        """Add an edited script to the context's scene as a new take, in use, to be saved with the context."""
        step = ctx.workflow.step("script")
        target = Target.for_scene(ctx.current_scene.number)
        prepared = prepare_script(ctx.project, ctx.current_scene, script, keep_ids=True, rules=writes(ctx.workflow))
        input_hash = ctx.plan_hash(ctx.plan(step, target))
        slot = ctx.slot(step.NAME, target)
        content = prepared.model_dump(mode="json")
        return self.store.add_take(
            ctx.project.id, step.NAME, target, slot, content=content, input_hash=input_hash, source="edited"
        )

    @_logged
    def upload(
        self,
        project_id: str,
        scene: int,
        step_name: str,
        data: bytes,
        *,
        shot: str | None = None,
        effect: str | None = None,
        duration_seconds: float | None = None,
    ) -> None:
        """Save a file you made yourself as a new take of a step's output."""
        ctx = self._context(project_id, scene)
        step = ctx.workflow.step(step_name)
        if not step.UPLOADABLE:
            raise ValueError("Use edit_script for scripts")
        self._upload(ctx, step, self._made_target(ctx, step_name, scene, shot, effect), data, duration_seconds)

    @_logged
    def crop_take(
        self, project_id: str, scene: int, step_name: str, take: int, crop: crops.Crop, *, shot: str | None = None
    ) -> None:
        """Make a new take of a shot's keyframe or end frame by cutting one of its takes where the user drew the crop,
        at the project's aspect ratio, enlarged back to the take's size (crops.crop_keyframe), to frame it tighter. No
        model is called, so it's made at once and costs nothing.

        The new take is in use from then on. Like a changed take, it counts as made from what the step is made from
        now, so it stays done until that changes, and it records the take it was cut out of as its first input."""
        ctx = self._context(project_id, scene)
        step = ctx.workflow.step(step_name)
        if not step.croppable:
            raise ValueError(f"A take of {step.NAME} can't be cropped; only a shot's keyframe and end frame can")
        target = self._made_target(ctx, step_name, scene, shot, None)
        slot = ctx.slot(step.NAME, target)
        try:
            source = slot.take(take)
        except LookupError:
            raise LookupError(f"{step.NAME} for {ctx.describe(target)} has no take {take}") from None
        if source.media_key is None:
            raise ValueError(f"Take {take} of {step.NAME} for {ctx.describe(target)} has no file to crop")
        try:
            input_hash = ctx.plan_hash(ctx.plan(step, target))
        except StepError as error:
            raise StepNotReadyError(f"Can't crop {step.NAME} for {ctx.describe(target)} yet: {error}") from error
        try:
            data = crops.crop_keyframe(
                ctx.read_media(source), crop.box, crops.aspect_value(ctx.project.aspect_ratio)
            )
        except StepError as error:
            raise ValueError(str(error)) from error
        new = self.store.add_take(
            ctx.project.id,
            step.NAME,
            target,
            slot,
            data=data,
            extension=step.EXTENSION,
            input_hash=input_hash,
            source="cropped",
            inputs=[TakeInput(output=output_key(step.NAME, target, target.scene), take=source.number)],
        )
        ctx.save()
        _info("take cropped", step=step.NAME, target=target.describe(), take=new.number, cropped_from=source.number)

    @_logged
    def select_take(
        self,
        project_id: str,
        scene: int | None,
        step_name: str,
        take: int,
        *,
        shot: str | None = None,
        effect: str | None = None,
        location: str | None = None,
    ) -> None:
        ctx = self._context(project_id, scene)
        self._select(ctx, self._made_target(ctx, step_name, scene, shot, effect, location), step_name, take)

    @_logged
    def accept(
        self, project_id: str, scene: int | None, step_name: str, *, shot: str | None = None, effect: str | None = None,
        location: str | None = None,
    ) -> None:
        """Keep the selected take as it is even though its inputs changed, so it's no longer stale."""
        ctx = self._context(project_id, scene)
        target = self._made_target(ctx, step_name, scene, shot, effect, location)
        self._accept(ctx, ctx.workflow.step(step_name), target)

    @_logged
    def set_seed(
        self,
        project_id: str,
        scene: int,
        step_name: str,
        seed: int | None,
        *,
        shot: str | None = None,
        effect: str | None = None,
        location: str | None = None,
    ) -> None:
        """Pin the seed every run of an output uses, over its entry's and the project's, or with None, go back to
        those (or a new one each run, without them).

        The step's model must take a seed. A seed is an input, so changing it makes the output stale, except that the
        selected take stays done when it was made with the seed now used (pinning a take's own seed). A run whose
        seed already made a take of the same inputs gets a new seed instead, since it would make the same take.
        """
        ctx = self._context(project_id, scene)
        target = self._made_target(ctx, step_name, scene, shot, effect, location)
        self._set_seed(ctx, ctx.workflow.step(step_name), target, seed)

    @_logged
    def set_settings(
        self,
        project_id: str,
        scene: int,
        step_name: str,
        settings: dict[str, Any],
        *,
        shot: str | None = None,
        effect: str | None = None,
        location: str | None = None,
    ) -> None:
        """Set what the user sets on an output for its model, all of it at once, as its step's SETTINGS read it (such
        as lip sync's speaker, or whether the scene is staged at a place), raising ValueError for settings that don't
        fit and StepNotReadyError for ones that can't be set yet. The plan reads them, so a change makes a take made
        from others stale.

        Settings can also make the output unneeded (lip sync turned off for a shot), which takes effect at once, as a
        run would find it: it's skipped, keeping its takes. Needed again, the take that was in use is back in use if
        it's made from what it's asked now, or else the newest that is; a staging's is either way, since a run makes
        only what of it no longer fits. Settings of an output that isn't needed whatever they are (lip sync for
        narration) are refused."""
        ctx = self._context(project_id, scene)
        step = ctx.workflow.step(step_name)
        if step.SETTINGS is None:
            raise ValueError(f"{step_name} takes no settings")
        if step.SCOPE == "place":
            # One the scene isn't staged at is where it's turned on.
            target = self._target(ctx, step_name, scene, shot, effect, location)
        else:
            target = self._made_target(ctx, step_name, scene, shot, effect, location)
        self._set_settings(ctx, step, target, settings)

    @_logged
    def set_asset_settings(
        self, project_id: str, kind: AssetKind, asset_id: str, settings: dict[str, Any], *, step: str
    ) -> None:
        """Set what the user sets on a bible entry's output (see set_settings), such as whether a location needs a
        set."""
        ctx = self._context(project_id)
        found, target = self._asset(ctx, step, kind, asset_id, None)
        if found.SETTINGS is None:
            raise ValueError(f"{step} takes no settings")
        self._set_settings(ctx, found, target, settings)

    def _set_settings(self, ctx: StepContext, step: Step, target: Target, settings: dict[str, Any]) -> None:
        step_name = step.NAME
        assert step.SETTINGS is not None
        checked = step.SETTINGS.model_validate(settings)
        slot = ctx.slot(step.NAME, target)
        # Whether it's needed with the settings left as they come, and not turned off: what the user can't change.
        current, slot.settings = slot.settings, {"needed": True} if "needed" in step.SETTINGS.model_fields else {}
        unneeded = self._plan_if_ready(ctx, step, target)
        if unneeded is not None and unneeded.skip_reason is not None:
            raise ValueError(f"{step_name} for {ctx.describe(target)} isn't needed: {unneeded.skip_reason}")
        slot.settings = current
        try:
            step.check_settings(ctx, target, checked)
        except StepError as error:
            raise StepNotReadyError(str(error)) from error
        slot.settings = checked.model_dump()
        plan = self._plan_if_ready(ctx, step, target)
        if plan is not None and plan.skip_reason is not None:
            slot.skip(ctx.plan_hash(plan))
        elif slot.skipped_hash is not None:
            slot.skipped_hash = None
            before = slot.selected_before_skip
            made = [
                take.number for take in slot.takes
                if (step.LOOKS_BACK and before in (None, take.number))
                or (plan is not None and ctx.made_from(step, target, plan, take.input_hash))
            ]
            if made:
                slot.selected = before if before in made else made[-1]
        if step_name == SET:
            self._keep_finished(ctx.project)
        ctx.save()
        _info("settings set", step=step.NAME, target=target.describe(), settings=slot.settings)

    def _plan_if_ready(self, ctx: StepContext, step: Step, target: Target) -> Plan | None:
        """The target's plan, or None while what it's made from isn't done; a skip needs nothing made."""
        try:
            return ctx.plan(step, target)
        except StepError:
            return None

    @_logged
    def take_path(
        self,
        project_id: str,
        scene: int | None,
        step_name: str,
        *,
        shot: str | None = None,
        effect: str | None = None,
        take: int | None = None,
    ) -> Path:
        """Path of a media take's file (the selected take by default). Scripts have no file; use read_take."""
        ctx = self._context(project_id, scene)
        return ctx.media_path(self._take(ctx, step_name, self._target(ctx, step_name, scene, shot, effect), take))

    @_logged
    def take_file(
        self,
        project_id: str,
        scene: int | None,
        step_name: str,
        *,
        shot: str | None = None,
        effect: str | None = None,
        take: int | None = None,
        format: CaptionFormat | None = None,
    ) -> TakeFile:
        """A media take's file with the name to save it under (the selected take by default), in a scene or with
        scene None, of the project's own outputs (the whole film). The scene's video and captions are named after the
        scene, and the film's after the project, so each pair shares a name; other outputs add their shot, effect and
        step. The project is its ID in the name, or its title where its ID can't say it (download_name).
        format="srt" converts a captions take to SubRip."""
        ctx = self._context(project_id, scene)
        step = ctx.workflow.step(step_name)
        path = ctx.media_path(self._take(ctx, step_name, self._target(ctx, step_name, scene, shot, effect), take))
        if format is not None and path.suffix != ".vtt":
            raise ValueError(
                f"Only captions can be converted to {format}; the {step_name} take is a {path.suffix} file"
            )
        # What follows the project in the name: only the file's kind for the whole film's.
        rest = "" if scene is None else f"-scene-{scene}"
        if not step.DELIVERABLE:
            rest += "".join(f"-{part}" for part in (shot, effect, step.LABEL.lower().replace(" ", "-")) if part)
        rest += path.suffix if format is None else f".{format}"
        name, plain = download_name(ctx.project.title, project_id, rest), project_id + rest
        if format is None:
            return TakeFile(name, plain, path=path)
        data = render_srt(read_webvtt(path.read_bytes())).encode()
        return TakeFile(name, plain, data=data, media_type="application/x-subrip")

    @_logged
    def read_take(
        self,
        project_id: str,
        scene: int | None,
        step_name: str,
        *,
        shot: str | None = None,
        effect: str | None = None,
        take: int | None = None,
    ) -> bytes | dict:
        """A take's media bytes, or its content for scripts (the selected take by default)."""
        ctx = self._context(project_id, scene)
        chosen = self._take(ctx, step_name, self._target(ctx, step_name, scene, shot, effect), take)
        return ctx.read_media(chosen) if chosen.content is None else chosen.content

    @_logged
    def slot(
        self, project_id: str, scene: int | None, step_name: str, *, shot: str | None = None, effect: str | None = None,
        location: str | None = None,
    ) -> Slot:
        ctx = self._context(project_id, scene)
        return ctx.slot(step_name, self._target(ctx, step_name, scene, shot, effect, location))

    # The whole film: the project's own outputs, made from every scene (server/production/steps/film_step.py). Their
    # takes are read, chosen and downloaded with the slot methods above, with no scene.

    @_logged
    def film(self, project_id: str) -> list[SlotStatus]:
        """The status of the whole film's outputs, its captions before its video; none when the project's workflow
        doesn't put its scenes together as one. While one needs work, its waits_for lists the scenes' assembled videos
        that aren't done, which the film's job doesn't make."""
        ctx = self._context(project_id)
        statuses: dict[Action, SlotStatus] = {}
        for step in _project_steps(ctx):
            for target in step.targets(ctx):
                statuses[Action(step.NAME, target)] = self._status(ctx, step, target, statuses)
        return list(statuses.values())

    @_logged
    def film_actions(self, project_id: str) -> list[Action]:
        """What a job making the whole film runs: each of its outputs, its captions before its video, of which a worker
        leaves out those that don't need work by then. Raises ValueError when the project's workflow doesn't offer a
        film."""
        ctx = self._context(project_id)
        actions = [Action(step.NAME, target) for step in _project_steps(ctx) for target in step.targets(ctx)]
        if not actions:
            raise ValueError(_no_film(ctx))
        return actions

    @_logged
    def check_film_job(self, project_id: str) -> None:
        """Refuse a job making the whole film that has nothing to make: ValueError when the project's workflow doesn't
        offer a film, or it's up to date (it's made from the scenes without a model, so another take would be the
        same), and StepNotReadyError naming the scenes that aren't put together, or have changed since they were."""
        statuses = self.film(project_id)
        if not statuses:
            raise ValueError(_no_film(self._context(project_id)))
        if not any(status.state in NEEDS_WORK for status in statuses):
            skipped = next((status for status in statuses if status.state == "skipped"), None)
            raise ValueError(skipped.message if skipped and skipped.message else f"The {names().project} is up to date")
        waiting = {
            action.target.scene_number
            for status in statuses
            if status.state in NEEDS_WORK
            for action in status.waits_for
            if action.target.scene is not None
        }
        if waiting:
            places = {number: place for place, number in enumerate(self.store.scene_numbers(project_id), start=1)}
            listed = sorted(places[number] for number in waiting if number in places)
            scenes = names().scene if len(listed) == 1 else names().scenes
            raise StepNotReadyError(f"Put {scenes} {in_words([str(place) for place in listed])} together first")

    # Bible assets (reference images), shared by every scene

    @_logged
    def generate_asset(
        self, project_id: str, kind: AssetKind, asset_id: str, *, image: str | None = None, step: str = REFERENCES
    ) -> None:
        """Generate a new take of a bible entry's output: a reference image (the main one, or an extra image) of a
        character, location or prop that doesn't have to match, or with step "set", a location's set."""
        self.run_target(
            project_id, None, self.asset_action(project_id, kind, asset_id, image=image, step=step), redo=True
        )

    @_logged
    def asset_action(
        self, project_id: str, kind: AssetKind, asset_id: str, *, image: str | None = None, step: str = REFERENCES
    ) -> Action:
        """What generating a bible entry's output runs, raising ValueError for a reference image that has to match its
        upload, and for a step the project's workflow doesn't run or that has no such output."""
        ctx = self._context(project_id)
        found, target = self._asset(ctx, step, kind, asset_id, image)
        entry = ctx.project.asset(kind, asset_id)
        if found.NAME == REFERENCES and must_match(entry):
            # Refused before running, so a failed run doesn't mark an uploaded image as failed.
            raise ValueError(must_match_message(entry.name))
        return Action(found.NAME, target)

    def _asset(
        self, ctx: StepContext, step_name: str, kind: AssetKind, asset_id: str, image: str | None
    ) -> tuple[Step, Target]:
        """A bible entry's output by its step: a reference image's, which every workflow makes, or another step's the
        project's workflow runs (a location's set), raising ValueError for an output the step doesn't have."""
        if step_name == REFERENCES:
            return _step(REFERENCES), asset_target(ctx.project, kind, asset_id, image)
        step = ctx.workflow.step(step_name)
        if step.SCOPE != "asset":
            raise ValueError(f"{step.LABEL} isn't a bible entry's")
        if kind != "location" or image is not None:
            raise ValueError(f"A {step.LABEL.lower()} is a location's, made from all its images")
        return step, asset_target(ctx.project, kind, asset_id)

    @_logged
    def upload_asset(
        self, project_id: str, kind: AssetKind, asset_id: str, data: bytes, *, image: str | None = None
    ) -> None:
        ctx = self._context(project_id)
        self._upload(ctx, _step("reference_image"), asset_target(ctx.project, kind, asset_id, image), data, None)

    @_logged
    def select_asset_take(
        self, project_id: str, kind: AssetKind, asset_id: str, take: int, *, image: str | None = None,
        step: str = REFERENCES,
    ) -> None:
        ctx = self._context(project_id)
        found, target = self._asset(ctx, step, kind, asset_id, image)
        self._select(ctx, target, found.NAME, take)

    @_logged
    def accept_asset(
        self, project_id: str, kind: AssetKind, asset_id: str, *, image: str | None = None, step: str = REFERENCES
    ) -> None:
        ctx = self._context(project_id)
        self._accept(ctx, *self._asset(ctx, step, kind, asset_id, image))

    @_logged
    def set_asset_seed(
        self, project_id: str, kind: AssetKind, asset_id: str, seed: int | None, *, image: str | None = None,
        step: str = REFERENCES,
    ) -> None:
        """Pin the seed of a bible entry's output (a reference image, over its entry's; or a set), see set_seed and
        set_entry_seed."""
        ctx = self._context(project_id)
        self._set_seed(ctx, *self._asset(ctx, step, kind, asset_id, image), seed)

    @_logged
    def asset_status(
        self, project_id: str, kind: AssetKind, asset_id: str, *, image: str | None = None, step: str = REFERENCES
    ) -> SlotStatus:
        ctx = self._context(project_id)
        return self._status(ctx, *self._asset(ctx, step, kind, asset_id, image))

    @_logged
    def references(self, project_id: str) -> list[SlotStatus]:
        """The status of every reference image in the bible: each character's, then each location's and prop's, the
        main image before the extra ones; then, in a project staged in 3D, of each location's set, whether a scene is
        staged there or not, and one that's turned off too."""
        ctx = self._context(project_id)
        step = _step(REFERENCES)
        statuses = [self._status(ctx, step, target) for target in bible_image_targets(ctx.project)]
        if ctx.workflow.uses(SET):
            sets = ctx.workflow.step(SET)
            statuses += [self._status(ctx, sets, set_target(each.id)) for each in ctx.project.locations]
        return statuses

    @_logged
    def asset_slot(
        self, project_id: str, kind: AssetKind, asset_id: str, *, image: str | None = None, step: str = REFERENCES
    ) -> Slot:
        ctx = self._context(project_id)
        found, target = self._asset(ctx, step, kind, asset_id, image)
        return ctx.slot(found.NAME, target)

    @_logged
    def asset_take_path(
        self, project_id: str, kind: AssetKind, asset_id: str, *, image: str | None = None, take: int | None = None
    ) -> Path:
        ctx = self._context(project_id)
        target = asset_target(ctx.project, kind, asset_id, image)
        return ctx.media_path(self._take(ctx, "reference_image", target, take))

    # Changing a take by describing the change, and what another take puts out of date

    @_logged
    def change_action(
        self,
        project_id: str,
        scene: int,
        step_name: str,
        take: int,
        *,
        shot: str | None = None,
        effect: str | None = None,
        location: str | None = None,
        references: Sequence[TakeInput] = (),
        change: str = "",
        shots: list[str] | None = None,
        keep_as_rule: bool = False,
        if_current: bool = False,
    ) -> Action:
        """What changing a take of a scene's output runs (see change_take), raising ValueError for an output or a model
        that can't change one, references it can't be sent, or for a script, a change it can't make (see
        check_script_change), LookupError for a take it doesn't have, and StepNotReadyError for a script's that was to
        be changed only while it's current (if_current) and isn't."""
        ctx = self._context(project_id, scene)
        step = ctx.workflow.step(step_name)
        target = self._made_target(ctx, step_name, scene, shot, effect, location)
        if step.NAME == ScriptStep.NAME:
            if references:
                raise ValueError("A script is changed with words alone, without images")
            self._script_change(ctx, target, take, shots, change, keep_as_rule, if_current)
            return Action(step.NAME, target)
        if isinstance(step, ChangesContent):
            self._content_source(ctx, step, target, take, references, change)
            return Action(step.NAME, target)
        changes.change_source(ctx, step, target, take)
        changes.chosen_references(ctx, step, target, references)
        return Action(step.NAME, target)

    def _script_change(
        self, ctx: StepContext, target: Target, take: int, shots: list[str] | None, change: str, keep_as_rule: bool,
        if_current: bool,
    ) -> tuple[Take, Script, list[str], str]:
        """The script take a change is made from, as a script, with the shots it rewrites and the change in words
        (see check_script_change), raising LookupError for a take the scene's script doesn't have. if_current: refuse a
        take that isn't in use any more, whose change would replace the one that is (an edit by hand), or that's out of
        date, which its change would count as up to date."""
        try:
            source = ctx.slot(ScriptStep.NAME, target).take(take)
        except LookupError:
            raise LookupError(f"The script of {ctx.describe(target)} has no take {take}") from None
        if if_current:
            step, selected = ctx.workflow.step(ScriptStep.NAME), ctx.slot(ScriptStep.NAME, target).selected
            reason = None
            if selected != take:
                reason = "no take is in use now" if selected is None else f"take {selected} is in use now"
            elif output_state(ctx, step, target)[0] in NEEDS_WORK:
                reason = "it's out of date now"
            if reason is not None:
                message = f"Take {take} of the script for {ctx.describe(target)} wasn't changed: {reason}"
                raise StepNotReadyError(message, output=Action(ScriptStep.NAME, target), reason=reason)
        script = Script.model_validate(source.content)
        fits = fits_set(ctx, script, shots) if stages(ctx) else None
        chosen, words = check_script_change(ctx.project, script, shots, change, keep_as_rule, fits=fits)
        return source, script, chosen, words

    @_logged
    def asset_change_action(
        self,
        project_id: str,
        kind: AssetKind,
        asset_id: str,
        take: int,
        *,
        image: str | None = None,
        references: Sequence[TakeInput] = (),
        step: str = REFERENCES,
        change: str = "",
    ) -> Action:
        """What changing a take of a bible entry's output runs (see change_action): a reference image (a must-match
        prop's can be changed too, though its label or logo may change with it), or a location's set, changed by the
        text model with words alone."""
        ctx = self._context(project_id)
        found, target = self._asset(ctx, step, kind, asset_id, image)
        if isinstance(found, ChangesContent):
            self._content_source(ctx, found, target, take, references, change)
            return Action(found.NAME, target)
        changes.change_source(ctx, found, target, take)
        changes.chosen_references(ctx, found, target, references)
        return Action(found.NAME, target)

    def _content_source(
        self, ctx: StepContext, step: Step, target: Target, take: int, references: Sequence[TakeInput], change: str
    ) -> Take:
        """The take of JSON content (a set, a staging) a change is made from, raising ValueError for references, which
        a text model isn't sent, for a change without words, and LookupError for a take the output doesn't have."""
        if references:
            raise ValueError(f"A {step.LABEL.lower()} is changed with words alone, without images")
        changes.checked_words(change)
        try:
            source = ctx.slot(step.NAME, target).take(take)
        except LookupError:
            raise LookupError(f"The {step.LABEL.lower()} of {ctx.describe(target)} has no take {take}") from None
        if source.content is None:
            raise ValueError(f"Take {take} of the {step.LABEL.lower()} of {ctx.describe(target)} has nothing to change")
        return source

    @_logged
    def change_references(
        self, project_id: str, scene: int, step_name: str, *, shot: str | None = None, effect: str | None = None,
        location: str | None = None,
    ) -> ChangeReferences:
        """The images a change of a take of a scene's output can send as references: the bible's reference images and
        the scene's keyframes and end frames (see ChangeReferences)."""
        ctx = self._context(project_id, scene)
        step = ctx.workflow.step(step_name)
        return changes.offered_references(ctx, step, self._target(ctx, step_name, scene, shot, effect, location))

    @_logged
    def asset_change_references(
        self, project_id: str, kind: AssetKind, asset_id: str, *, image: str | None = None, step: str = REFERENCES
    ) -> ChangeReferences:
        """The images a change of a take of a bible entry's output can send as references: for a reference image, the
        bible's others; none for a set, which is changed with words alone (see ChangeReferences)."""
        ctx = self._context(project_id)
        return changes.offered_references(ctx, *self._asset(ctx, step, kind, asset_id, image))

    @_logged
    def change_take(
        self,
        project_id: str,
        scene: int | None,
        action: Action,
        *,
        take: int,
        change: str,
        references: Sequence[TakeInput] = (),
        shots: list[str] | None = None,
        keep_as_rule: bool = False,
        if_current: bool = False,
        user_id: int | None = None,
        use: ModelUse | None = None,
    ) -> None:
        """Make a new take of an image or video output (in the scene, or a bible asset's with None) from one of its
        takes, changed as described, such as "remove the water": the step's model gets the take with the words and
        the takes of other images given as references (each named in the words by what it shows), and the take stays
        as it was. An image model gets the take as its first reference image; a video model gets the clip. A script is
        changed by the text model instead (see _change_script): shots, keep_as_rule and if_current are for it.

        The new take is in use from then on. Like an uploaded take, it counts as made from what the step is made from
        now, so it stays done until that changes. It records the take it was changed from as its first input, so a
        chain of changes can be followed back, then the references, and a new seed for a model that takes one. A
        failure doesn't mark the output failed, since the take in use is still as it was. Its model call is recorded
        for user_id. use: what a job's run may ask of models, as for run_target.
        """
        ctx = self._context(project_id, scene, user_id=user_id, use=use)
        step, target = ctx.workflow.step(action.step), action.target
        with log_context(step=step.NAME, target=target.describe()):
            if step.NAME == ScriptStep.NAME:
                self._change_script(ctx, step, target, take, change, shots, keep_as_rule, if_current)
                return
            if isinstance(step, ChangesContent):
                self._change_content(ctx, step, target, take, change)
                return
            source = changes.change_source(ctx, step, target, take)
            chosen = changes.chosen_references(ctx, step, target, references)
            change = changes.checked_words(change)
            try:
                plan = ctx.plan(step, target)
            except StepError as error:
                raise StepNotReadyError(
                    _cant_change(ctx, step, target, error), output=Action(step.NAME, target), reason=str(error)
                ) from error
            model = ctx.model(step)
            seed = _new_seed() if model.supports_seed else None
            request = step.change_request(ctx, plan, source, [(each.name, each.take) for each in chosen], change)
            started = time.perf_counter()
            data = self._call_for_change(ctx, step, target, take, ctx.client_of(model, seed), request)
            slot = ctx.slot(step.NAME, target)
            new = self.store.add_take(
                ctx.project.id,
                step.NAME,
                target,
                slot,
                data=data,
                extension=step.EXTENSION,
                input_hash=ctx.plan_hash(plan),
                prompt=request.prompt,
                source="changed",
                seed=seed,
                model=str(model),
                inputs=[
                    TakeInput(output=output_key(step.NAME, target, target.scene), take=source.number),
                    *(each.input for each in chosen),
                ],
            )
            self._save_recording(ctx, step, target, new, kind="change")
            _info("take changed", take=new.number, changed_from=source.number, seconds=_since(started))

    @_logged
    def fail_change(
        self, project_id: str, scene: int | None, action: Action, take: int, message: str
    ) -> StepFailedError:
        """The error to raise for a change of a take that failed without running (its model's limit for the day is used
        up, say). Nothing is saved, since the take in use is still as it was, as after any failed change."""
        ctx = self._context(project_id, scene)
        with log_context(step=action.step, target=action.target.describe()):
            log_event(logger, logging.WARNING, "take change failed", error=message)
        return StepFailedError(
            _change_failed(ctx, action.step, action.target, take, message), output=action, reason=message
        )

    def _call_for_change(self, ctx: StepContext, step: Step, target: Target, take: int, client, request) -> Any:
        """The model's reply to a change of a take, raising StepFailedError, with what the person is told, when the
        call fails, or StepPutOffError when it'll be started again (see _put_off); the failed call's cost is recorded
        without a take."""
        started = time.perf_counter()
        _info("take change started", take=take)
        try:
            return client.generate(request)
        except Exception as error:
            if _put_off(ctx, error):
                self._record_put_off(ctx, step, target, error, started, kind="change")
                raise StepPutOffError(f"{step.NAME} was put off for {ctx.describe(target)}") from error
            costs.record_take(self.ledger, ctx, step, target, None, kind="change")
            failure = failure_of(error)
            log_event(logger, logging.WARNING if failure.expected else logging.ERROR, "take change failed",
                      exc_info=_traceback(error, failure), seconds=_since(started), error=failure.detail,
                      ref=failure.ref)
            raise StepFailedError(
                _change_failed(ctx, step.NAME, target, take, failure.message),
                output=Action(step.NAME, target),
                reason=failure.message,
            ) from error

    def _change_script(
        self,
        ctx: StepContext,
        step: Step,
        target: Target,
        take: int,
        change: str,
        shots: list[str] | None,
        keep_as_rule: bool,
        if_current: bool,
    ) -> None:
        """Make a new take of the scene's script from one of its takes, the shots chosen (every shot without shots)
        rewritten by the text model as described, or with no words, to keep to the project's rules and fit the sets the
        script was written before (before_sets); the other shots stay exactly as they are, and every shot keeps its ID,
        so only what's made from a rewritten shot goes stale. With keep_as_rule, the words are added to the project's
        rules first, so the model keeps to them, and this and every later script with them. A change of every shot
        records the project's rules as those the script keeps to; one of some shots keeps the source's, since the others
        weren't checked against them. What it was told of a location's set is recorded once every shot there is
        rewritten (told_sets).

        Like a generated script, it's checked as it's prepared (prepare_script), and it adds the entries it brings to
        the bible. It counts as made from what the script step is made from now, so it stays done until that changes,
        and records the take it was changed from as its input."""
        source, script, chosen, words = self._script_change(
            ctx, target, take, shots, change, keep_as_rule, if_current
        )
        ctx.project.rules = check_rules(kept_rules(ctx.project, words, keep_as_rule))
        try:
            plan = ctx.plan(step, target)
        except StepError as error:
            raise StepNotReadyError(
                _cant_change(ctx, step, target, error), output=Action(step.NAME, target), reason=str(error)
            ) from error
        model = ctx.model(step)
        seed = _new_seed() if model.supports_seed else None
        prompt = script_change_prompt(ctx, script, chosen, words)
        started = time.perf_counter()
        client = ctx.client_of(model, seed)
        reply = self._call_for_change(ctx, step, target, take, client, TextInput(prompt, reasoning=True))
        try:
            changed = changed_script(script, reply, chosen)
            prepared = prepare_script(
                ctx.project, ctx.current_scene, changed, keep_ids=True, rules=writes(ctx.workflow)
            )
        except StepError as error:
            costs.record_take(self.ledger, ctx, step, target, None, kind="change")
            log_event(logger, logging.WARNING, "take change failed", seconds=_since(started),
                      error=failure_of(error).detail)
            message = f"Changing take {take} of the script for {ctx.describe(target)} failed: {error}"
            raise StepFailedError(message, output=Action(step.NAME, target), reason=str(error)) from error
        prepared.rules = list(ctx.project.rules) if len(chosen) == len(script.shots) else script.rules
        prepared.sets = told_sets(ctx, prepared, chosen, script.sets)
        new = self.store.add_take(
            ctx.project.id,
            step.NAME,
            target,
            ctx.slot(step.NAME, target),
            content=prepared.model_dump(mode="json"),
            input_hash=ctx.plan_hash(plan),
            prompt=prompt,
            source="changed",
            seed=seed,
            model=str(model),
            inputs=[TakeInput(output=output_key(step.NAME, target, target.scene), take=source.number)],
        )
        self._save_recording(ctx, step, target, new, kind="change")
        _info("take changed", take=new.number, changed_from=source.number, shots=len(chosen),
              rule_kept=keep_as_rule, seconds=_since(started))

    def _change_content(self, ctx: StepContext, step: Step, target: Target, take: int, change: str) -> None:
        """Make a new take of JSON content (a set, a staging) from one of its takes, changed by the step's text model
        as described. Like a changed image, it counts as made from what the step is made from now, and records the
        take it was changed from as its input."""
        assert isinstance(step, ChangesContent)
        source = self._content_source(ctx, step, target, take, (), change)
        words = changes.checked_words(change)
        if step.SCOPE == "place" and not _placed(ctx, step, target):
            # Before the model is asked: it would change it for what the scene shows elsewhere.
            refusal = _not_staged_there(ctx, step, target)
            raise StepNotReadyError(refusal, output=Action(step.NAME, target), reason=refusal)
        try:
            plan = ctx.plan(step, target)
        except StepError as error:
            raise StepNotReadyError(
                _cant_change(ctx, step, target, error), output=Action(step.NAME, target), reason=str(error)
            ) from error
        model = ctx.model(step)
        seed = _new_seed() if model.supports_seed else None
        prompt = step.change_prompt(ctx, target, source.content or {}, words)
        started = time.perf_counter()
        client = ctx.client_of(model, seed)
        reply = self._call_for_change(ctx, step, target, take, client, TextInput(prompt, reasoning=True))
        try:
            content = step.changed_content(ctx, target, reply)
        except StepError as error:
            costs.record_take(self.ledger, ctx, step, target, None, kind="change")
            log_event(logger, logging.WARNING, "take change failed", seconds=_since(started),
                      error=failure_of(error).detail)
            raise StepFailedError(
                f"Changing take {take} of the {step.LABEL.lower()} for {ctx.describe(target)} failed: {error}",
                output=Action(step.NAME, target),
                reason=str(error),
            ) from error
        new = self.store.add_take(
            ctx.project.id, step.NAME, target, ctx.slot(step.NAME, target), content=content,
            input_hash=ctx.plan_hash(plan), prompt=prompt, source="changed", seed=seed, model=str(model),
            inputs=[TakeInput(output=output_key(step.NAME, target, target.scene), take=source.number)],
            based_on=ctx.basis(step, target, source, content),
        )
        self._save_recording(ctx, step, target, new, kind="change")
        _info("take changed", take=new.number, changed_from=source.number, seconds=_since(started))

    @_logged
    def dependents(
        self, project_id: str, scene: int, step_name: str, *, shot: str | None = None, effect: str | None = None,
        location: str | None = None,
    ) -> list[Dependent]:
        """The scene's outputs made from this one's take in use, directly or through others, that have a take in use
        themselves, in step order: what another take of it puts out of date, each with what it then asks of the user
        again (marking the speaker on the new keyframe; see Step.affected_by and Step.asks_again), and which of the
        output's other takes keep it, put in use (Dependent.kept_by)."""
        ctx = self._context(project_id, scene)
        output = Action(step_name, self._target(ctx, step_name, scene, shot, effect, location))
        return dependents.in_scene(ctx, output)

    @_logged
    def found_crop(self, project_id: str, scene: int, shot: str) -> FoundCrop:
        """Where a cropped shot's keyframe is placed around its characters on the keyframe it's cropped from, as a run
        places it when the user hasn't drawn it, for them to check or draw instead (see find_crop)."""
        ctx = self._context(project_id, scene)
        return find_crop(ctx, self._made_target(ctx, KeyframeStep.NAME, scene, shot))

    @_logged
    def found_speaker(self, project_id: str, scene: int, shot: str) -> FoundSpeaker:
        """Where lip sync finds a dialogue shot's speaker on its keyframe in use (or its video's first frame), as it
        does in each frame of the video, for the user to check before it runs (see find_speaker)."""
        ctx = self._context(project_id, scene)
        return find_speaker(ctx, self._made_target(ctx, LipSyncStep.NAME, scene, shot))

    @_logged
    def asset_dependents(
        self, project_id: str, kind: AssetKind, asset_id: str, *, image: str | None = None, step: str = REFERENCES,
        newest: int | None = None,
    ) -> list[Dependent]:
        """What another take of a bible entry's output (a reference image, or a set) puts out of date (see
        dependents), in every scene, in scene order. newest: how many of its other takes kept_by looks at, the newest
        of them, and as many of those that most of what's in use in the scenes was made from, which are the ones to go
        back to; all without it."""
        ctx = self._context(project_id)
        found, target = self._asset(ctx, step, kind, asset_id, image)
        slot = ctx.slot(found.NAME, target)
        others = [take.number for take in slot.takes if take.number != slot.selected]
        scenes, takes = self._scene_contexts(ctx.project), None
        if newest is not None:
            scenes = list(scenes)
            used = dependents.takes_used(scenes, target.slot_key(found.NAME))
            back_to = [number for number, _ in used.most_common() if number in others][:newest]
            takes = sorted({*others[max(len(others) - newest, 0):], *back_to})
        return dependents.in_scenes(scenes, Action(found.NAME, target), takes)

    @_logged
    def made_from(self, project_id: str, scene: int, output: Action) -> list[Action]:
        """What of a scene is made from an output, directly or through others, and has a take in use; nothing for an
        output the project's workflow doesn't have."""
        found = dependents.in_scene(self._context(project_id, scene), output)
        return [Action(each.step, each.target) for each in found]

    # Internals

    def _context(
        self, project_id: str, scene: int | None = None, *, user_id: int | None = None, use: ModelUse | None = None,
    ) -> StepContext:
        """The project (and scene) as saved now. What its workflow calls a project and a scene is said from here on
        (see names.py)."""
        project = self.store.load_project(project_id)
        state = None if scene is None else self.store.load_scene(project_id, scene)
        ctx = StepContext(self.store, project, state, user_id=user_id, use=use)
        try:
            with_names(ctx.workflow.names)
        except WorkflowError:
            # A project whose workflow is gone can still change workflow, and say why everything else fails.
            with_names(Names())
        return ctx

    def _scene_contexts(self, project: Project) -> Iterator[StepContext]:
        """Each of the project's scenes as saved now, in scene order, each read as it's reached."""
        for number in self.store.scene_numbers(project.id):
            yield StepContext(self.store, project, self.store.load_scene(project.id, number))

    def _keep_finished(self, project: Project) -> None:
        """Called just before a project is saved with what may give its locations sets they don't have in use as it's
        saved now, or let them have one again: a set's take, its settings or the project's workflow. In each of its
        scenes, those in the trash too, where shots' pictures at such a place are done, it's written down that the scene
        isn't staged there, whatever was said before: they count as made without the set, and would go out of date (see
        steps/staged.py). But not where more are done with it, as where one shot was drawn again while the set of the
        others was off: then those are the ones that stay."""
        try:
            before = StepContext(self.store, self.store.load_project(project.id), None)
            had = stageable(before)
            # project can have been read before another place got its set, as a job's is when it begins.
            has = stageable(StepContext(self.store, project, None))
            got = {(location, in_use) for location, in_use in has - had if (location, True) not in had}
        except (ProjectNotFoundError, WorkflowError):
            return  # It was deleted while the set was made, or its workflow is gone, without which nothing is done.
        for scene in self.store.every_scene(project.id) if got else ():
            ctx = StepContext(self.store, before.project, scene)
            with_it = StepContext(self.store, project, scene)
            for location, _ in got:
                drawn = [Target.for_shot(scene.number, shot.assigned_id)
                         for shot in shots_at(ctx, ctx.shots(), location)]
                done, done_with_it = (
                    sum(output_state(each, _step(KeyframeStep.NAME), shot, but_for_error=True).state == "done"
                        for shot in drawn)
                    for each in (ctx, with_it))
                if done and done >= done_with_it:
                    target = Target.for_place(scene.number, location)
                    slot = ctx.slot(STAGING, target)
                    slot.settings = StagingSettings(needed=False).model_dump()
                    # Deleted for good meanwhile, there's nothing of it to keep.
                    with suppress(SceneNotFoundError):
                        self.store.save_slot(project.id, STAGING, target, slot, trashed=True)

    def _target(
        self, ctx: StepContext, step_name: str, scene: int | None, shot: str | None, effect: str | None = None,
        location: str | None = None,
    ) -> Target:
        """The target of a step's output in a scene, or with scene None, of one of the project's own outputs (the whole
        film's), raising ValueError for one the step doesn't have there. location: for a step that makes an output for
        each of the scene's places (its staging), which place's; without one, that of the one it's staged at."""
        step = ctx.workflow.step(step_name)
        if location is not None and step.SCOPE != "place":
            raise ValueError(f"{step_name} isn't per place")
        if step.SCOPE == "project":
            if scene is not None or shot is not None or effect is not None:
                raise ValueError(f"{step_name} is the whole {names().project}'s, not a {names().scene}'s")
            return Target.for_project()
        if scene is None:
            raise ValueError(f"{step_name} is made in a {names().scene}, so a {names().scene} is needed")
        if step.SCOPE == "effect":
            if shot is None or effect is None:
                raise ValueError(f"{step_name} is per sound effect, so a shot and an effect are needed")
            if effect not in {e.id for e in self._shot(ctx, scene, shot).sounds}:
                raise ValueError(f"That sound effect isn't in {ctx.shot_name(shot)} any more")
            return Target.for_effect(scene, shot, effect)
        if effect is not None:
            raise ValueError(f"{step_name} isn't per sound effect")
        if step.SCOPE == "shot":
            if shot is None:
                raise ValueError(f"{step_name} is per shot, so a shot is needed")
            if shot not in {s.id for s in ctx.shots()}:
                raise ValueError(f"That shot isn't in {ctx.scene_name(scene)}'s script any more")
            return Target.for_shot(scene, shot)
        if shot is not None:
            raise ValueError(f"{step_name} isn't per shot")
        if step.SCOPE == "asset":
            raise ValueError(f"{step_name} is for bible assets; use the asset methods")
        if step.SCOPE == "place":
            return self._place(ctx, step, scene, location)
        return Target.for_scene(scene)

    def _place(self, ctx: StepContext, step: Step, scene: int, location: str | None) -> Target:
        """The target of a step's output at one of a scene's places. Its takes stay readable while the step makes none
        there, and once the location is deleted, so any place the scene has one for, or the bible has, will do. Without
        a location it's the one place the scene is staged at, raising ValueError when it's at none, or several."""
        if location is not None:
            target = Target.for_place(scene, location)
            if ctx.project.location(location) is None and target.slot_key(step.NAME) not in ctx.current_scene.slots:
                raise ValueError(f"No location {location!r} in the bible")
            return target
        staged = staged_locations(ctx)
        if len(staged) == 1:
            return Target.for_place(scene, staged[0])
        where = ctx.scene_name(scene).capitalize()
        if not staged:
            raise ValueError(f"{where} has no {step.LABEL.lower()}: it isn't staged at any place")
        named = in_words([ctx.location_name(each) for each in staged])
        raise ValueError(f"{where} has a {step.LABEL.lower()} at {named}: say which, by its location")

    def _made_target(
        self, ctx: StepContext, step_name: str, scene: int | None, shot: str | None, effect: str | None = None,
        location: str | None = None,
    ) -> Target:
        """A target, as _target finds it, that the step makes an output for: a shot's keyframe or end frame only
        where it has one, and a scene's staging only where it's staged. Its takes stay readable after it stops having
        one (older takes were made from them), but nothing else is done with them."""
        target = self._target(ctx, step_name, scene, shot, effect, location)
        step = ctx.workflow.step(step_name)
        if step.SCOPE == "place" and not _placed(ctx, step, target):
            raise ValueError(_not_staged_there(ctx, step, target))
        if step.SCOPE == "shot" and target not in step.targets(ctx):
            # A plate is a staged shot's.
            why = why_shot_unstaged(ctx, ctx.shot(target)) if step.NAME == PLATE else None
            raise ValueError(f"{ctx.shot_name(target.shot_id)} has no {step.LABEL.lower()}: "
                             f"{why or 'its script leaves it out'}")
        return target

    def _shot(self, ctx: StepContext, scene: int, shot: str):
        for candidate in ctx.shots():
            if candidate.id == shot:
                return candidate
        raise ValueError(f"That shot isn't in {ctx.scene_name(scene)}'s script any more")

    def _blockers(self, ctx: StepContext, step: Step, target: Target) -> Blockers:
        """What holds a target back from running, the one place that decides it: see Blockers."""
        return Blockers(
            dependencies={
                # Read in the dependency's own scene: the whole film's are every scene's assembled video.
                Action(dep_name, dep_target): output_state(
                    ctx.context_for(dep_target), ctx.workflow.step(dep_name), dep_target
                ).state
                for dep_name, dep_target in step.dependencies(ctx, target)
            },
            needs=step.needs(ctx, target),
            name=ctx.describe,
        )

    def _statuses(self, ctx: StepContext) -> list[SlotStatus]:
        """The status of every output of the context's scene, in step order (see _survey)."""
        return self._survey(ctx)[0]

    def _survey(
        self, ctx: StepContext, coming: Callable[[Action], bool] = lambda image: False
    ) -> tuple[list[SlotStatus], set[Action]]:
        """The status of every output of the context's scene, in step order, and those of them that a scene run would
        have to make again if it made them now, since it's still to make something they're made from, directly or
        through others: a video whose shot's keyframe is done, but drawn with another shot's that isn't.

        coming: whether a reference image (or set) is being made, or about to be, by a job the run waits for, so that
        the run goes on to make what waits for it.

        What each output is made from comes before it (a step's REQUIRES come first, and a shot only matches earlier
        ones), so what it waits for, and what puts it out of date, is read from theirs."""
        statuses: dict[Action, SlotStatus] = {}
        # What a run makes, or may make again because of what it makes.
        remade: set[Action] = set()
        early: set[Action] = set()
        # What each done or skipped output has behind it that needs work (SlotStatus.remade_after, for the done ones).
        behind: dict[Action, list[Action]] = {}

        def unmade(sources: list[Action]) -> list[Action]:
            found: dict[Action, None] = {}
            for source in sources:
                if source in statuses:
                    needs_work = statuses[source].state in NEEDS_WORK
                    found |= dict.fromkeys([source] if needs_work else behind[source])
            return list(found)

        for step in ctx.workflow.steps:
            for target in step.targets(ctx):
                action = Action(step.NAME, target)
                sources = [Action(name, each) for name, each in step.affected_by(ctx, target)]
                status = statuses[action] = self._status(ctx, step, target, statuses, remade)
                # An image isn't among the outputs a scene lists when it only places a crop, so it's asked for itself.
                changing = [
                    source for source in sources
                    if source in remade or (source.target.is_asset and coming(source))
                ]
                if status.state in NEEDS_WORK:
                    held = status.needs is not None or status.refusal is not None or not all(
                        each.target.is_asset and coming(each) for each in status.waits_for
                    )
                    if not target.is_asset and not held:
                        remade.add(action)
                    # An image it's made from directly isn't counted: whoever starts it waits for that, saying so.
                    needed = step.dependencies(ctx, target)
                    if any(not each.target.is_asset or (each.step, each.target) not in needed for each in changing):
                        early.add(action)
                    continue
                behind[action] = unmade(sources)
                if changing:
                    remade.add(action)
                after = behind[action]
                if status.state == "skipped":
                    # The script or the user left it out, which nothing made changes, but for what an edit removed.
                    after = []
                    if step.unneeded(ctx, target) is not None:
                        after = unmade([Action(name, each) for name, each in step.unneeded_by(ctx, target)])
                statuses[action] = replace(status, remade_after=after)
        return list(statuses.values()), early

    def _status(
        self, ctx: StepContext, step: Step, target: Target, earlier: dict[Action, SlotStatus] | None = None,
        remade: Collection[Action] = (),
    ) -> SlotStatus:
        """An output's status; earlier: the statuses worked out before it, by output, which it reads what its
        dependencies wait for from (one not among them is worked out here). remade: the outputs before it that a scene
        run makes, or may make again (see _survey)."""
        state, message, refusal, plan = output_state(ctx, step, target)
        slot = ctx.slot(step.NAME, target)
        take = ctx.selected_take(step.NAME, target)
        seed, seed_from = ctx.seed(step, target)
        blockers = self._blockers(ctx, step, target)
        # A refusal that rests on a take the run is to replace, as the subtitles' does on a clip's length, says nothing
        # of what it'll find then. Without a take, what's planned for it is gone by, which making it doesn't change. Nor
        # does making again what it waits for, whose refusals are about the script and the model.
        needed = step.dependencies(ctx, target)
        replaced = refusal is not None and not blockers and any(
            Action(name, each) in remade and (name, each) not in needed and ctx.slot(name, each).selected is not None
            for name, each in step.affected_by(ctx, target)
        )
        waits_for: list[Action] = []
        if state in NEEDS_WORK:
            for dependency in blockers.waiting_on:
                if dependency.target.is_asset or dependency.target.scene != target.scene:
                    # A reference image, which a scene run doesn't make, or another scene's output (a scene's
                    # assembled video, for the whole film), which the film's job doesn't make.
                    waits_for.append(dependency)
                    continue
                known = (earlier or {}).get(dependency)
                if known is None:
                    known = self._status(ctx, ctx.workflow.step(dependency.step), dependency.target, earlier)
                if known.needs is not None or known.refusal is not None:
                    waits_for.append(dependency)
                waits_for += known.waits_for
        failed_again = state == "failed" and output_state(ctx, step, target, but_for_error=True).state == "done"
        run_changes = None
        if take is not None and plan is not None and state != "skipped":
            run_changes = step.run_changes(ctx, target, take, up_to_date=state == "done" or failed_again)
        return SlotStatus(
            step=step.NAME,
            target=target,
            state=state,
            ready=not blockers and not replaced,
            takes=len(slot.takes),
            selected=slot.selected,
            message=message,
            seed=seed,
            seed_from=seed_from,
            needs=blockers.needs,
            # Until what it's made from is done, what the plan finds missing isn't about the output itself.
            refusal=None if blockers or replaced else refusal,
            settings=step.shown_settings(ctx, target),
            waits_for=list(dict.fromkeys(waits_for)),
            other_model=_other_model(ctx, step, target, plan) if state == "done" else None,
            made_from=list(dict.fromkeys(
                output_key(name, each, target.scene) for name, each in step.affected_by(ctx, target)
            )),
            made_before=step.made_before(ctx, take) if state == "done" and take is not None else [],
            failed_again=failed_again,
            run_changes=run_changes,
        )

    def _run(
        self,
        project_id: str,
        scene: int,
        step_name: str,
        shot: str | None,
        effect: str | None,
        location: str | None,
        *,
        redo: bool,
        on_start: OnAction | None,
        on_done: OnAction | None,
    ) -> list[Target]:
        ctx = self._context(project_id, scene)
        step = ctx.workflow.step(step_name)
        targets = self._targets(ctx, step, scene, shot, effect, location, redo=redo)
        # A target can wait on one the run makes before it (a keyframe drawn with an earlier shot's).
        not_ready = {
            t: blockers
            for index, t in enumerate(targets)
            if (blockers := self._blockers(ctx, step, t))
            and (blockers.needs is not None or any(
                action not in {Action(step.NAME, earlier) for earlier in targets[:index]}
                for action in blockers.waiting_on
            ))
        }
        if not_ready:
            details = "; ".join(blockers.describe(t) for t, blockers in not_ready.items())
            raise StepNotReadyError(_cant_run(step_name, details))
        for target in targets:
            action = Action(step_name, target)
            if on_start is not None:
                on_start(action)
            self.run_target(project_id, scene, action, redo=redo)
            if on_done is not None:
                on_done(action)
        return targets

    def _targets(
        self, ctx: StepContext, step: Step, scene: int, shot: str | None, effect: str | None, location: str | None, *,
        redo: bool,
    ) -> list[Target]:
        if step.SCOPE == "effect" and effect is None:
            # Every effect, or every effect in one shot.
            if shot is not None:
                self._shot(ctx, scene, shot)
            targets = [target for target in step.targets(ctx) if shot is None or target.shot == shot]
        elif (shot, effect, location) != (None, None, None) or step.SCOPE in ("scene", "project"):
            # A project step's output isn't a scene's, so _target refuses it here (see film_actions).
            targets = [self._made_target(ctx, step.NAME, scene, shot, effect, location)]
        elif step.SCOPE == "place":
            # Not those it isn't staged at, which are listed only to say so.
            targets = [each for each in step.targets(ctx) if _placed(ctx, step, each)]
        else:
            targets = step.targets(ctx)
        if not redo:
            targets = [t for t in targets if output_state(ctx, step, t).state in NEEDS_WORK]
        return targets

    def _run_target(self, ctx: StepContext, step: Step, target: Target) -> None:
        with log_context(step=step.NAME, target=target.describe()):
            self._run_target_logged(ctx, step, target)

    def _run_target_logged(self, ctx: StepContext, step: Step, target: Target) -> None:
        blockers = self._blockers(ctx, step, target)
        if blockers:
            raise NotReady.found(Action(step.NAME, target), blockers).error()
        slot = ctx.slot(step.NAME, target)
        started = time.perf_counter()
        _info("step started")
        plan = None
        try:
            plan = ctx.plan(step, target)
            input_hash = ctx.plan_hash(plan)
            take = None
            if plan.skip_reason is not None:
                slot.skip(input_hash)
            else:
                # A model that takes a seed gets a new one, recorded so the take can be redone, when none is set or
                # the set one already made a take of these inputs (it would only make the same take again). The
                # take still counts as made from the current inputs, like one made with a random seed.
                model = None if step.MODEL_TYPE is None else ctx.model(step)
                seedable = model is not None and model.supports_seed and plan.seeded
                if seedable and (plan.seed is None or _made_with(ctx, step, target, slot, plan, str(model))):
                    plan = replace(plan, seed=_new_seed())
                output = step.produce(ctx, target, plan)
                # Its own take, of which the model made part again, comes first, as the one a change is made from does.
                changed = None if output.changed_from is None else slot.take(output.changed_from)
                own = [] if changed is None else [
                    TakeInput(output=output_key(step.NAME, target, target.scene), take=changed.number)
                ]
                # A take of which something was only taken out has no model either.
                generated = plan.calls_model and (output.source == "generated" or changed is not None)
                take = self.store.add_take(
                    ctx.project.id,
                    step.NAME,
                    target,
                    slot,
                    data=output.data,
                    content=output.content,
                    extension=output.extension or step.EXTENSION,
                    input_hash=input_hash,
                    prompt=plan.prompt,
                    source=output.source,
                    duration_seconds=output.duration_seconds,
                    # A take the model didn't make (such as a project track used as music) had no seed or model.
                    seed=plan.seed if generated else None,
                    model=str(model) if generated and model is not None else None,
                    inputs=[
                        *own,
                        *(TakeInput(output=output_key(file.step, file.target, target.scene), take=file.take.number)
                          for file in plan.files.values()),
                    ],
                    left_out=[
                        LeftOutInput(output=output_key(left.step, left.target, target.scene), reason=left.reason)
                        for left in plan.left_out
                    ],
                    based_on=ctx.basis(step, target, changed, output.content),
                )
        except OtherModelError:
            # Nothing was called, so nothing is recorded: the worker looks at the target again.
            raise
        except Exception as error:
            if plan is None and isinstance(error, StepError):
                # Refused before any model was called, so the output is left as it was: its status plans it again each
                # time, and says this itself for as long as it holds (see output_state). Only the plan's refusals are:
                # what a run finds wrong after it, status can't see, so it's recorded below.
                log_event(logger, logging.WARNING, "step failed", seconds=_since(started), error=str(error))
                raise StepFailedError(
                    _step_failed(step.NAME, ctx.describe(target), str(error)),
                    output=Action(step.NAME, target),
                    reason=str(error),
                ) from error
            if _put_off(ctx, error):
                self._record_put_off(ctx, step, target, error, started)
                raise StepPutOffError(f"{step.NAME} was put off for {ctx.describe(target)}") from error
            # Provider errors are recorded too, so a failed shot shows up in status and can be retried. The slot keeps
            # what the person is told; the log, what went wrong (see failure_of).
            failure = failure_of(error)
            slot.error = failure.message
            try:
                ctx.save_output(step, target)
            finally:
                costs.record_take(self.ledger, ctx, step, target, None)
            log_event(logger, logging.WARNING if failure.expected else logging.ERROR, "step failed",
                      exc_info=_traceback(error, failure), seconds=_since(started), error=failure.detail,
                      ref=failure.ref)
            raise StepFailedError(
                _step_failed(step.NAME, ctx.describe(target), slot.error),
                output=Action(step.NAME, target),
                reason=slot.error,
            ) from error
        self._save_recording(ctx, step, target, take)
        if take is None:
            _info("step skipped", reason=plan.skip_reason)
        else:
            _info("step finished", take=take.number, seconds=_since(started))

    def _record_put_off(
        self, ctx: StepContext, step: Step, target: Target, error: Exception, started: float,
        *, kind: ChargeKind = "take",
    ) -> None:
        """Record the refused calls of a run that's put off, and log it. Nothing is saved: the output's state and error
        stay as they were before the run."""
        costs.record_take(self.ledger, ctx, step, target, None, kind=kind)
        log_event(logger, logging.WARNING, "step put off", seconds=_since(started), error=str(error))

    # Costs, estimated as user_id works (costs.py)

    @_logged
    def scene_costs(self, project_id: str, scene: int, *, user_id: int | None = None) -> SceneCosts:
        """What a scene, its shots and each of its outputs have cost and are expected to cost."""
        return costs.of_scene(self.ledger, self._context(project_id, scene), user_id, self._needs_work)

    @_logged
    def project_costs(self, project_id: str, *, user_id: int | None = None) -> ProjectCosts:
        """What a project, each of its scenes and its reference images have cost and are expected to cost. It
        estimates every scene, so it reads about as much as scene_costs() for each."""
        ctx = self._context(project_id)
        return costs.of_project(self.ledger, ctx, self._scene_contexts(ctx.project), user_id, self._needs_work)

    @_logged
    def output_costs(
        self,
        project_id: str,
        scene: int | None,
        step_name: str,
        shot: str | None = None,
        *,
        effect: str | None = None,
        location: str | None = None,
        user_id: int | None = None,
    ) -> OutputCosts:
        """What one of a scene's outputs, and each of its takes, cost, and what another take costs."""
        ctx = self._context(project_id, scene)
        step, target = ctx.workflow.step(step_name), self._target(ctx, step_name, scene, shot, effect, location)
        return costs.of_output(self.ledger, ctx, step, target, user_id, self._needs_work(ctx, step, target))

    @_logged
    def asset_costs(
        self, project_id: str, kind: AssetKind, asset_id: str, *, image: str | None = None, user_id: int | None = None,
        step: str = REFERENCES,
    ) -> OutputCosts:
        """What a bible entry's output (a reference image, or a set), and each of its takes, cost, and what another
        take costs."""
        ctx = self._context(project_id)
        found, target = self._asset(ctx, step, kind, asset_id, image)
        return costs.of_output(self.ledger, ctx, found, target, user_id, self._needs_work(ctx, found, target))

    def _needs_work(self, ctx: StepContext, step: Step, target: Target) -> bool:
        return output_state(ctx, step, target).state in NEEDS_WORK

    def _save_recording(
        self, ctx: StepContext, step: Step, target: Target, take: Take | None, *, kind: ChargeKind = "take"
    ) -> None:
        """Save a run's output, then record its model calls with the take they made, or none if the save failed."""
        saved = None
        try:
            if step.NAME == SET:
                self._keep_finished(ctx.project)
            ctx.save_output(step, target)
            saved = take
        finally:
            costs.record_take(self.ledger, ctx, step, target, None if saved is None else saved.number, kind=kind)

    def _upload(
        self, ctx: StepContext, step: Step, target: Target, data: bytes, duration_seconds: float | None
    ) -> None:
        """Save the file as a take of the output, in the format it really is (see uploads.py), in use from then on. A
        sound's length is read from it when it isn't given: later steps time the shot by its voice."""
        upload = read_upload(step.EXTENSION, data)
        try:
            input_hash = ctx.plan_hash(ctx.plan(step, target))
        except StepError as error:
            raise StepNotReadyError(f"Can't upload {step.NAME} for {ctx.describe(target)} yet: {error}") from error
        slot = ctx.slot(step.NAME, target)
        take = self.store.add_take(
            ctx.project.id,
            step.NAME,
            target,
            slot,
            data=upload.data,
            extension=upload.extension,
            input_hash=input_hash,
            source="uploaded",
            duration_seconds=upload.seconds if duration_seconds is None else duration_seconds,
        )
        ctx.save()
        _info("take uploaded", step=step.NAME, target=target.describe(), take=take.number)

    def _select(self, ctx: StepContext, target: Target, step_name: str, take: int) -> None:
        slot = ctx.slot(step_name, target)
        slot.take(take)
        slot.selected, slot.skipped_hash, slot.error = take, None, None
        if step_name == SET:
            self._keep_finished(ctx.project)
        ctx.save()
        _info("take selected", step=step_name, target=target.describe(), take=take)

    def _accept(self, ctx: StepContext, step: Step, target: Target) -> None:
        slot = ctx.slot(step.NAME, target)
        take = _require(slot.selected_take(), f"No {step.NAME} take is selected for {ctx.describe(target)}")
        try:
            take.input_hash = ctx.plan_hash(ctx.plan(step, target))
            take.based_on = ctx.basis(step, target)
        except StepError as error:
            raise StepNotReadyError(f"Can't accept {step.NAME} for {ctx.describe(target)}: {error}") from error
        slot.error = None
        ctx.save()
        _info("take accepted", step=step.NAME, target=target.describe(), take=take.number)

    def _set_seed(self, ctx: StepContext, step: Step, target: Target, seed: int | None) -> None:
        if seed is not None:
            if step.MODEL_TYPE is None:
                raise ValueError(f"{step.NAME} doesn't use a model, so it takes no seed")
            if not ctx.model(step).supports_seed:
                raise ValueError(f"{ctx.model(step)} doesn't take a seed")
            _check_seed(seed)
        was_done = output_state(ctx, step, target).state == "done"
        slot = ctx.slot(step.NAME, target)
        slot.seed = seed
        # The selected take stays done when it was made with the seed now used, such as when pinning its own seed.
        take = slot.selected_take()
        # So does one the model made part of again, whatever had been done to the rest by hand.
        made = take is not None and (take.source == "generated" or (step.LOOKS_BACK and take.seed is not None))
        if was_done and take is not None and made and take.seed == ctx.seed(step, target)[0]:
            take.input_hash = ctx.plan_hash(ctx.plan(step, target))
            if take.based_on is not None:
                # The takes it's based on stay: one that still fits a set changed since is judged by the one it's for.
                take.based_on = take.based_on.model_copy(update={"seed": take.seed})
        ctx.save()
        _info("seed pinned" if seed is not None else "seed unpinned", step=step.NAME, target=target.describe(),
              seed=seed)

    def _take(self, ctx: StepContext, step_name: str, target: Target, take: int | None) -> Take:
        slot = ctx.slot(step_name, target)
        chosen = slot.selected_take() if take is None else slot.take(take)
        return _require(chosen, f"No {step_name} take is selected for {ctx.describe(target)}")


def _new_seed() -> int:
    return random.randint(0, MAX_SEED)


def _check_seed(seed: int) -> None:
    if not 0 <= seed <= MAX_SEED:
        raise ValueError(f"A seed is a whole number from 0 to {MAX_SEED}")


def _made_with(ctx: StepContext, step: Step, target: Target, slot: Slot, plan: Plan, model: str) -> bool:
    """Whether a take of the slot that a run made, whole or in part (a part of one the person had a hand in is saved as
    changed), was made from the plan's inputs with its seed, by this model (another model makes another take with the
    same seed)."""
    return any(
        take.source in ("generated", "changed") and take.seed == plan.seed and take.model == model
        and ctx.made_from(step, target, plan, take.input_hash)
        for take in slot.takes
    )


def _placed(ctx: StepContext, step: Step, target: Target) -> bool:
    """Whether an output still has its place: a scene's, in its script (its shot, its sound effect, the frame its shot
    ends on), and its staging, where it's staged. Anything else has none to lose, and a reference image can be asked
    about without a scene."""
    if step.SCOPE == "place":
        return why_unstaged(ctx, target.location_id) is None
    return target.scene is None or target in step.targets(ctx)


def _remakeable(ctx: StepContext, step: Step, target: Target, plan: Plan | None) -> Take | None:
    """An output's take in use, when another take can be made in its place and nothing the person did to it is lost:
    one a run made. None for one they uploaded, cropped, edited or changed as they described, for a project's track, for
    an output the scene does without (a sound effect removed in the editor) or whose place in the script is gone (a
    shot, or the frame it ended on), and when a run of the plan would call no model."""
    take = ctx.selected_take(step.NAME, target)
    if take is None or take.source != "generated":
        return None
    if not _placed(ctx, step, target):
        return None
    if step.unneeded(ctx, target) is not None:
        return None
    return None if ctx.model_called(step, plan) is None else take


def _other_model(ctx: StepContext, step: Step, target: Target, plan: Plan | None) -> OtherModel | None:
    """The model that made an output's take in use and the one a run would call now, when they differ and the take can
    be made again (_remakeable). None for a take made before models were recorded."""
    take, now = _remakeable(ctx, step, target, plan), ctx.model_called(step, plan)
    if take is None or take.model is None or now is None or take.model == str(now):
        return None
    return OtherModel(made_by=take.model, now=str(now))


def _plan_by_hand(ctx: StepContext, step: Step, target: Target) -> Plan:
    """What an output changed by hand counts as made from, refusing one that can't be made now (StepNotReadyError) or
    isn't needed (ValueError), such as the staging of a place whose set was turned off."""
    try:
        plan = ctx.plan(step, target)
    except StepError as error:
        raise StepNotReadyError(_cant_change(ctx, step, target, error)) from error
    if plan.skip_reason is not None:
        raise ValueError(f"{step.LABEL} for {ctx.describe(target)} isn't needed: {plan.skip_reason}")
    return plan


def _not_staged_there(ctx: StepContext, step: Step, target: Target) -> str:
    """What the person is told when a scene isn't staged at the place they ask for."""
    return f"{step.LABEL} for {ctx.describe(target)} isn't needed: {why_unstaged(ctx, target.location_id)}"


def _staging_problems(ctx: StepContext, staging: Staging) -> tuple[StagingStep, Target, list[str]]:
    """The step that stages the context's scene, the place of the scene that a staging is of, and what's wrong with it
    for the scene (see check_staging)."""
    step = ctx.workflow.step(STAGING)
    assert isinstance(step, StagingStep)
    return step, Target.for_place(ctx.current_scene.number, staging.location), step.problems(ctx, staging)


def _staged(ctx: StepContext, location: str) -> tuple[Take, Staging, Set]:
    """The context's scene's staging in use at a place (its take, and read) and the place's set, raising
    StepNotReadyError while it has no staging there or the location has no set."""
    try:
        take = staging_take(ctx, location)
        staging = read_staging(take)
        return take, staging, read_set(set_take(ctx, staging.location))
    except StepError as error:
        raise StepNotReadyError(str(error)) from error


def _json(record: pydantic.BaseModel) -> Any:
    """A record as JSON, to tell a view drawn from it from one drawn from another."""
    return record.model_dump(mode="json")


def _hashes(files: dict[str, InputFile]) -> dict[str, str]:
    """What's in the files, by name, to tell a view drawn with them from one drawn with others."""
    return {name: file.take.content_hash for name, file in files.items()}


def _sign_takes(ctx: StepContext, location: str, set_: Set) -> dict[str, int]:
    """The takes in use of the reference images the set's signs are cut out of, by image ID (MAIN_IMAGE for the main
    one)."""
    return {file.target.image or MAIN_IMAGE: file.take.number for file in sign_files(ctx, location, set_).values()}


def _since(started: float) -> float:
    return round(time.perf_counter() - started, 3)


def _step_failed(step: str, where: str, reason: str, *, mid_sentence: bool = False) -> str:
    """What the person is told when an output wasn't made: its step by its label (step_label), what it's of (where) and
    why, as in "Sound effects failed for scene 1, Shot 1, Effect 2: …". mid_sentence: whether the words follow others
    in their sentence (a job's "Everything else it could make is made, but "), so the label is in lower case."""
    return f"{step_label(step, start=not mid_sentence)} failed for {where}: {reason}"


def _cant_run(step: str, described: str, *, mid_sentence: bool = False) -> str:
    """What the person is told when a step's outputs can't run as things are: the step by its label, and what holds
    each back (Blockers.describe), as in "Keyframe can't run yet: scene 1, Shot 2 waits on reference images for
    character Hero (not made yet)". mid_sentence: as for _step_failed."""
    return f"{step_label(step, start=not mid_sentence)} can't run yet: {described}"


def _cant_change(ctx: StepContext, step: Step, target: Target, refusal: StepError) -> str:
    """What the person is told when a take can't be changed, or one changed by hand saved, since the step's plan refuses
    the output as things are."""
    return f"Can't change the {step.LABEL.lower()} of {ctx.describe(target)} yet: {refusal}"


def _change_failed(ctx: StepContext, step: str, target: Target, take: int, message: str) -> str:
    """What the person is told when a change of a take fails: which take of what, and why."""
    return f"Changing take {take} of the {step_label(step)} for {ctx.describe(target)} failed: {message}"


def _put_off(ctx: StepContext, error: Exception) -> bool:
    """Whether a run that failed will be started again instead, since nothing was made that would be paid for twice: a
    rate limit refused every model call it made (a staged keyframe makes several at once) before anything was made, and
    the job's worker (the context's use) says each is worth waiting out. A run that made anything, or had a call fail in
    another way, fails, since starting over could pay for that again; the worker is told of its refusals all the same,
    so its model is left alone for a while, unless one is too long to wait out."""
    if ctx.use is None:
        return False
    refusals = [call.refusal for call in ctx.calls if call.refusal is not None]
    made_some = any(call.ok for call in ctx.calls)
    # Each is told, even after one that's given up on: the longest wait holds.
    waits = [ctx.use.refused(refusal, made_some) for refusal in refusals]
    return error in refusals and len(refusals) == len(ctx.calls) and all(waits)


def _traceback(error: Exception, failure: Failure) -> bool:
    """Whether a failure is logged with its traceback: a bug's is, and a provider's says what it needs without one."""
    return not failure.expected and not isinstance(error, ProviderError)


def _picked(workflow: str, choices: dict[str, str]) -> dict[str, str]:
    """The option of each of the workflow's choices: those in choices, the defaults for the others. Raises
    ValueError (a WorkflowError for the workflow) for a workflow, choice or option that doesn't exist."""
    file = workflow_file(workflow)
    for choice_id, option_id in choices.items():
        choice = file.choices.get(choice_id)
        if choice is None:
            offered = ", ".join(file.choices) or "none"
            raise ValueError(f"The {file.name} workflow has no choice {choice_id!r}; its choices are {offered}")
        if option_id not in choice.options:
            raise ValueError(f"{choice.label} has no option {option_id!r}; its options are {', '.join(choice.options)}")
    return file.picked(choices)


def _step(name: str) -> Step:
    try:
        return STEPS_BY_NAME[name]
    except KeyError:
        raise ValueError(f"Unknown step {name!r}; steps are {', '.join(STEPS_BY_NAME)}") from None


def _usable(model: Model, model_type: ModelType, user: str, keys: ApiKeyStore) -> Model:
    """The model, if user (a step, or what a choice is for) can use it: of the type, not retired, with a client that
    this process runs (not another platform's in a demo), whose libraries are installed and whose service, if it runs
    the model on one, has it, and with its platform's API key set where it takes one. One its client doesn't list any
    more can be used while it's its type's default, by what goes by a project's own model (a suggestion, say), as the
    project's steps do; choosing it is another matter (_choosable)."""
    if model.type is not model_type:
        raise ValueError(f"{user} needs a {model_type.value} model, not {model.type.value}")
    if model.retired:
        raise ValueError(f"{model} is retired")
    BaseClient.get_client_class(model.platform, model.type)
    problem = (
        BaseClient.not_run(model.platform)
        or _not_installed(model)
        or _key_problem(model.platform, keys)
    )
    if problem is not None:
        raise ValueError(f"{model} can't run: {problem}")
    return model


def _choosable(model: Model, model_type: ModelType, user: str, keys: ApiKeyStore) -> Model:
    """The model, if it can be chosen for user from now on: one that can use it (_usable), and that its client still
    lists. That it doesn't is said before what the model would need to run (its key, say), which wouldn't help."""
    dropped = BaseClient.is_registered(model.platform, model.type) and not BaseClient.has_client(model)
    if dropped and model.type is model_type and not model.retired:
        raise ValueError(_no_client(model))
    return _usable(model, model_type, user, keys)


def _type_model(catalog: Catalog, model_type: ModelType, choice: ModelChoice) -> tuple[Model, ModelType, str]:
    """The model a choice is of, with what _usable and _choosable say it's for: every step of the type."""
    return catalog.model(choice.platform, choice.model_id), model_type, f"The {model_type.value} model"


def _no_client(model: Model) -> str | None:
    """Why a model can't be chosen for want of a client that lists it, in words for the person; None when one does."""
    return None if BaseClient.has_client(model) else _runs_no_more(model)


def _runs_no_more(model: Model) -> str:
    """What's said of a model that no client lists, or that none can run, in words for the person."""
    return f"No client runs {model} any more"


def _client_gone(model: Model) -> str | None:
    """Why a model can't run for want of a client that can run it, in the words of one that no client lists any more:
    its platform has no client for the type, or has one that can't run this model any more (BaseClient.still_runs, a
    local model whose repository the client no longer has). None while one can, whether or not it lists the model."""
    registered = BaseClient.is_registered(model.platform, model.type)
    if registered and BaseClient.get_client_class(model.platform, model.type).still_runs(model.id):
        return None
    return _runs_no_more(model)


def _not_installed(model: Model) -> str | None:
    """Why a model that has a client can't run for want of what the client needs on this server, its libraries or the
    service it runs the model on, in words for the person; None when it's all there."""
    client = BaseClient.get_client_class(model.platform, model.type)
    return BaseClient.not_installed(model.platform, model.type) or client.service_missing(model)


def _key_problem(platform: str, keys: ApiKeyStore, status: Mapping[str, bool] | None = None) -> str | None:
    """Why the platform's models can't run for want of an API key, in words for the person; None when it takes none or
    its key is set and can be read. status: the keys' status (ApiKeyStore.status()), when already read."""
    declared = BaseClient.key_platforms().get(platform)
    if declared is None:
        return None
    status = keys.status() if status is None else status
    if status.get(platform):
        return None
    return MissingApiKeyError(declared.provider, "", "unreadable" if platform in status else "missing").message


def _voices(model: Model) -> list[Voice]:
    """The voices the model speaks in: a speech model's, or a video model's that takes voices (max_voices)."""
    if model.type is not ModelType.SPEECH and not model.max_voices:
        raise ValueError(f"{model} speaks in no voices of its own to choose from")
    client = BaseClient.get_client_class(model.platform, model.type)(model)
    if not isinstance(client, Voices):
        raise ValueError(f"The client of {model} can't list its voices")
    return client.voices()


def _speaking_step(workflow: Workflow) -> Step:
    """The step whose model speaks the workflow's lines, raising ValueError for a workflow without lines."""
    step = workflow.speaking_step
    if step is None:
        raise ValueError(f"The {workflow.name} workflow has no spoken lines, so there are no voices to choose")
    return step


def _project_steps(ctx: StepContext) -> list[Step]:
    """The steps of the project's own outputs (the whole film's) that its workflow runs, in order."""
    return [step for step in ctx.workflow.steps if step.SCOPE == "project"]


def _video_behind(ctx: StepContext, statuses: list[SlotStatus]) -> list[str] | None:
    """The steps that a scene's assembled video in use is behind (SceneSummary.video_behind), from the statuses of all
    the scene's outputs, in step order."""
    video = next((status for status in statuses if status.step == AssemblyStep.NAME), None)
    if video is None or video.selected is None:
        return None

    def needs_work(status: SlotStatus) -> bool:
        if status.state != "failed":
            return status.state in NEEDS_WORK
        step = ctx.workflow.step(status.step)
        return output_state(ctx, step, status.target, but_for_error=True).state in NEEDS_WORK

    by_key = {output_key(status.step, status.target, video.target.scene): status for status in statuses}
    behind = {video.step} if needs_work(video) else set()
    # What it's made from, and what that is made from, as far as what needs work: what's behind that comes with it.
    looked_at: set[str] = set()
    to_look_at = [*video.made_from]
    while to_look_at:
        key = to_look_at.pop()
        status = by_key.get(key)
        if status is None or key in looked_at:
            continue
        looked_at.add(key)
        if needs_work(status):
            behind.add(status.step)
        else:
            to_look_at += status.made_from
    return [step for step in dict.fromkeys(status.step for status in statuses) if step in behind]


def _no_film(ctx: StepContext) -> str:
    return (f"This {names().project}'s workflow ({ctx.workflow.name}) doesn't put its {names().scenes} together as "
            f"one")


def _drop_asset_slots(project: Project, kind: AssetKind, asset_id: str, image: str | None = None) -> None:
    """Remove the slots of an entry's reference images, or with image, of that one extra image. Saving the project
    then deletes them with their takes and files."""
    for key in list(project.project_slots):
        _, target = Target.from_slot_key(key, None)
        # The project's own outputs (the whole film's) are no entry's.
        if target.is_asset and target.asset_ref == (kind, asset_id) and (image is None or target.image == image):
            del project.project_slots[key]


def _check_owner(project: Project, owner: Owner | None) -> None:
    """A track can only belong to a character, location or prop in the bible."""
    if owner is not None:
        _require(project.asset(owner.kind, owner.id), f"No {owner.kind} {owner.id!r} for the track to belong to")


def _require[T](value: T | None, message: str) -> T:
    if value is None:
        raise LookupError(message)
    return value


def _names_by_id(entries: Iterable[Character | Location | Prop | Document | Track | Graphic]) -> dict[str, str]:
    """The names of a project's entries of one kind by ID, for making a new one's ID beside them (see new_id)."""
    return {entry.id: entry.name for entry in entries}
