"""Request bodies, and responses that aren't the production models themselves (those are returned as they are)."""

import base64
import dataclasses
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal, Self, cast, get_args

from pydantic import BaseModel, ConfigDict, Field, NonNegativeFloat, PositiveFloat, PositiveInt, model_validator

from server.api.deps import SceneNumber
from server.clients.api_keys import ApiKey
from server.clients.base_client import BaseClient
from server.clients.payloads import AudioOutput, Voice
from server.constants.ai_platforms import Model, ModelType
from server.costs.estimates import Costs, OutputCost, OutputCosts, ProjectCosts, SceneCosts
from server.costs.ledger import Spent
from server.costs.prices import CURRENCY, PaidBilling
from server.deployment.keys import MAX_API_KEY_CHARS, StoredKey
from server.deployment.settings import LimitView, PlatformPricesView, Unused
from server.production.assembly import (
    CARD_MARGIN,
    DUCK_DB,
    DUCK_RAMP_SECONDS,
    EDGE_FADE_SECONDS,
    LOOP_CROSSFADE_SECONDS,
)
from server.production.audio import EXTENSIONS as AUDIO_EXTENSIONS
from server.production.crops import MIN_CROP_WIDTH, Crop
from server.production.dependents import Dependent
from server.production.graphics import MAX_GRAPHIC_BYTES
from server.production.loudness import STANDARDS
from server.production.models import (
    BED_FADE_SECONDS,
    DEFAULT_WORKFLOW,
    MAX_BED_FADE_SECONDS,
    MAX_BLACK_SECONDS,
    MAX_CHANGE_CHARS,
    MAX_DOCUMENT_CHARS,
    MAX_END_CARD_SECONDS,
    MAX_GAIN_DB,
    MAX_RULE_CHARS,
    MAX_RULES,
    MAX_SEED,
    MAX_TOTAL_DOCUMENT_CHARS,
    MAX_TRANSITION_SECONDS,
    MIN_EFFECT_SECONDS,
    MIN_END_CARD_SIZE,
    MIN_GAIN_DB,
    MIN_SHOT_SECONDS,
    AspectRatio,
    AssetKind,
    CardPosition,
    Edge,
    Editing,
    Id,
    LoudnessTarget,
    Only,
    Owner,
    Remake,
    Seed,
    Slot,
    TakeInput,
    TrackKind,
    required,
)
from server.production.names import Names
from server.production.parts import SIGN_BRIGHTNESS
from server.production.pipeline import (
    MAX_TRACK_BYTES,
    MAX_VOICE_SAMPLE_BYTES,
    STEPS_BY_NAME,
    ClonedVoice,
    SceneLength,
    SceneNumbering,
    SceneSummary,
    ScriptInUse,
    SetCheck,
    ShotReferences,
    SlotState,
    SlotStatus,
    StepModel,
    Unavailable,
    UnavailableKind,
)
from server.production.staging import (
    MAX_FOV,
    MAX_LENGTH,
    MAX_LOOK,
    MAX_PLACED,
    MAX_SHAPE_NAME,
    MAX_SHAPES,
    MAX_TEXT,
    MIN_FOV,
    NEW_SHAPE_COLOUR,
    NEW_SHAPE_SIZE,
    Person,
    PlacedProp,
    Staging,
)
from server.production.states import STATE_LABELS
from server.production.steps.assembly_step import AMBIENCE_DB, CLIP_DB, EFFECT_DB, MUSIC_DB, VOICE_DB
from server.production.steps.base_step import Scope, Step
from server.production.steps.registry import from_picture
from server.production.steps.tracks import track_kind, track_steps
from server.production.suggestions import SuggestionField
from server.production.target import Target
from server.production.trash import TRASH_DAYS, TrashedProject
from server.production.uploads import ACCEPTED, MAX_CAPTION_BYTES, MAX_SOUND_SECONDS, MAX_UPLOAD_BYTES
from server.production.workflow import Workflow, WorkflowFile, workflow_file, workflow_files


class Body(BaseModel):
    """Unknown fields are rejected, so a typo in a request isn't silently ignored. So is a number that isn't one:
    Python reads Infinity, -Infinity and NaN in JSON as numbers, a price that only has to be at least 0 would take
    the first, and the database's JSON holds none of them. What's saved for a project refuses them itself (Record)."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


# Requests


class ModelChoiceIn(Body):
    platform: str
    model_id: str


class ProjectCreate(Body):
    title: str
    premise: str
    style: str = ""
    aspect_ratio: AspectRatio = "16:9"
    loudness: LoudnessTarget = "web"
    # Made from the title when left out. A demo's guest can't give one.
    id: Id | None = None
    # The model every step of a type uses, by type; the others use the catalog's default model of their type.
    models: dict[ModelType, ModelChoiceIn] = {}
    # The seed of every output made by a model of a type, by type (a type left out has none, for a new one each run).
    # Left out: a random one for every type.
    seeds: dict[ModelType, Seed] | None = None
    # The workflow it runs (GET /workflows), and the option picked for each of its choices; the defaults for the
    # others.
    workflow: Id = DEFAULT_WORKFLOW
    workflow_choices: dict[Id, Id] = {}


class WorkflowChoiceIn(Body):
    workflow: Id
    # The option picked for each of its choices; the defaults for the others.
    choices: dict[Id, Id] = {}


class NamesOut(BaseModel):
    """What a project and a scene of a workflow are called, in lowercase."""

    project: str
    projects: str
    scene: str
    scenes: str


class OptionOut(BaseModel):
    id: str
    label: str
    description: str


class ChoiceOut(BaseModel):
    """Something a project of a workflow chooses, with its options in the order to offer them."""

    id: str
    label: str
    description: str
    default: str
    options: list[OptionOut]


class WorkflowOut(BaseModel):
    """A workflow a project can run (server/workflows/), and the choices it offers."""

    id: str
    name: str
    description: str
    names: NamesOut
    choices: list[ChoiceOut]

    @classmethod
    def of(cls, file: WorkflowFile) -> "WorkflowOut":
        return cls(
            id=file.id,
            name=file.name,
            description=file.description,
            names=NamesOut(**file.names.model_dump()),
            choices=[
                ChoiceOut(
                    id=choice_id, label=choice.label, description=choice.description, default=choice.default,
                    options=[
                        OptionOut(id=option_id, label=option.label, description=option.description)
                        for option_id, option in choice.options.items()
                    ],
                )
                for choice_id, choice in file.choices.items()
            ],
        )


class ResolvedWorkflowOut(BaseModel):
    """A workflow as a project runs it with the options it picked: the steps it runs, in order, and what makes each
    kind of sound."""

    id: str
    name: str
    description: str
    names: NamesOut
    # The option of each choice.
    choices: dict[str, str]
    # The steps it runs, in the order a scene runs them; those whose scope is "project" make the whole film, from
    # every scene, rather than a scene's outputs.
    steps: list[str]
    # The step that makes each kind of sound (line, effect, ambience, music), or None for a kind it doesn't have.
    sounds: dict[str, str | None]
    # The step that makes each shot's picture; sounds it makes are part of the shot's clip.
    picture: str
    # The step whose model speaks the lines, whose voices speakers choose from; None without lines.
    speaking_step: str | None
    # The types of model its steps use, in ModelType's order.
    model_types: list[ModelType]
    # Whether a shot can go without a keyframe (an option the project picked).
    optional_keyframes: bool

    @classmethod
    def of(cls, workflow: Workflow) -> "ResolvedWorkflowOut":
        used = {step.MODEL_TYPE for step in workflow.steps if step.MODEL_TYPE}
        return cls(
            id=workflow.id,
            name=workflow.name,
            description=workflow.description,
            names=NamesOut(**workflow.names.model_dump()),
            choices=dict(workflow.choices),
            steps=[step.NAME for step in workflow.steps],
            sounds={kind: maker.NAME if maker else None for kind, maker in workflow.makers.items()},
            picture=workflow.picture.NAME,
            speaking_step=workflow.speaking_step.NAME if workflow.speaking_step else None,
            model_types=[model_type for model_type in ModelType if model_type in used],
            optional_keyframes=workflow.uses("keyframe") and workflow.script.optional_keyframes,
        )


class ProjectUpdate(Body):
    title: str | None = None
    premise: str | None = None
    style: str | None = None
    aspect_ratio: AspectRatio | None = None
    loudness: LoudnessTarget | None = None


class BibleEntryCreate(Body):
    name: str
    description: str
    # Made from the name when left out.
    id: Id | None = None


class BibleEntryUpdate(Body):
    name: str | None = None
    description: str | None = None


class PropCreate(BibleEntryCreate):
    # A real object, such as the product of a commercial: its reference image must be uploaded, never generated.
    must_match: bool = False


class PropUpdate(BibleEntryUpdate):
    must_match: bool | None = None


class ExtraImageCreate(Body):
    # What the image shows, such as "side view"; a generated image is drawn as this.
    label: str
    # What it shows in full, in place of the entry's description (ExtraImage.description).
    description: str = ""
    # Made from the label when left out.
    id: Id | None = None


class ExtraImageUpdate(Body):
    # Left out, each stays as it is.
    label: str | None = None
    description: str | None = None


class DocumentCreate(Body):
    name: str
    text: str = Field(max_length=MAX_DOCUMENT_CHARS)
    # Made from the name when left out.
    id: Id | None = None


class DocumentUpdate(Body):
    name: str | None = None
    text: str | None = Field(default=None, max_length=MAX_DOCUMENT_CHARS)


class TrackUpdate(Body):
    name: str | None = None
    description: str | None = None
    kind: TrackKind | None = None
    # What the track belongs to; null for the whole project. Left out, it stays as it is.
    owner: Owner | None = None


class GraphicUpdate(Body):
    name: str = Field(min_length=1)


class VoiceChoice(Body):
    voice_id: str


class SceneCreate(Body):
    direction: str | None = None
    target_seconds: int | None = Field(default=None, gt=0)
    # The scene it goes directly after in the story, or null for the first. Left out, it goes at the end.
    after: SceneNumber | None = None


class ScenePlace(Body):
    """Where a scene goes in the story: directly after this scene, or with null, first. It has no default, so a request
    that doesn't say isn't a move to the start."""

    after: SceneNumber | None


class Direction(Body):
    direction: str | None


class Edges(Body):
    """How a scene opens and ends."""

    opening: Edge
    ending: Edge


class SceneEdit(Body):
    """How a scene is put together: its editing, whole."""

    editing: Editing


class TargetLength(Body):
    """About how long a scene should run, which its script is written to, or null to leave it to the story."""

    target_seconds: int | None = Field(gt=0)


class TakeChoice(Body):
    take: int


class SeedChoice(Body):
    """A seed every run uses, or null for the one it would use without it (or a new one each run)."""

    seed: Seed | None


class StagingIn(Staging):
    """A staging changed by hand, which places only so many. The record has no such limits, since a model can write a
    staging that places more, and one that's saved has to be read."""

    cast: list[Person] = Field(default=[], max_length=MAX_PLACED)
    props: list[PlacedProp] = Field(default=[], max_length=MAX_PLACED)

    @model_validator(mode="after")
    def _moved(self) -> Self:
        if any(len(shot.moved) > MAX_PLACED for shot in self.shots.values()):
            raise ValueError(f"A shot moves at most {MAX_PLACED} people")
        return self


class ChangeRequest(Body):
    """A new take of an image or video output, made from one of its takes changed as described ("Remove the water"),
    with takes of other images as references, in order, by their outputs' slot keys (see GET .../change-references).

    A script's take is changed by the text model instead: shots are the shots it rewrites, by ID (every shot when
    left out), keep_as_rule adds the words to the project's rules, and without words it keeps the shots to the
    rules, and fits them to the set the script was written before. Only a script's change can be without words. With
    if_current, the script is changed only if the take is still the one in use, and up to date, when its turn comes:
    otherwise the change is refused, or its job fails."""

    take: int
    change: str = Field(default="", max_length=MAX_CHANGE_CHARS)
    references: list[TakeInput] = []
    shots: list[Id] | None = None
    keep_as_rule: bool = False
    if_current: bool = False


class CropRequest(Body):
    """A new take of a keyframe or an end frame, cut out of one of its takes (take) where the user drew the crop,
    which keeps the project's aspect ratio."""

    take: int
    crop: Crop


class RulesUpdate(Body):
    """Every rule of a project, in order, replacing those it has."""

    rules: list[str] = Field(max_length=MAX_RULES)


class RunRequest(Body):
    """Run a step for every target that needs work, or one shot, effect or place; redo makes new takes even of done
    ones.

    run_all runs everything that can run until the scene is finished or a step fails. What a step refuses to make as
    things are doesn't stop any of them: the job makes the rest, then fails naming it. Nor does what isn't ready, with
    nothing on its way to make it so: a run or redo of a step then fails naming it too, and run_all leaves it as it is.

    A run_all with without_picture leaves out the shots' videos and what's made from them (the steps from_picture names
    in GET /project-rules), so the scene can be watched without them before they're paid for: it ends once everything
    else is made, and a run_all after it makes the rest.

    A redo with remake makes again only the outputs it names, each with the take in use as the person saw it, by the
    model they saw. One with another take in use by its turn is left as it is; with another model chosen for the step
    by then, the job makes nothing more and fails, saying so.

    A run with only makes, of the outputs it names, those that still need work by their turn, by the model the person
    saw, or none for what called none; with another model chosen for the step by then, it fails in the same way.
    """

    action: Literal["run", "redo", "run_all"] = "run"
    step: str | None = None
    # A shot and a sound effect of the scene's script, by ID. Whether the script has them is found when the job runs;
    # text that no shot's or effect's ID can be is refused here, before it's saved with the job.
    shot: Id | None = None
    effect: Id | None = None
    # One of the scene's places, by its location's ID, for a step that makes an output for each (its staging); left
    # out, every place's that the scene is staged at.
    location: Id | None = None
    without_picture: bool = False
    # A redo's: which of the step's outputs it makes again, in place of all of them.
    remake: Remake | None = None
    # A run's: which of the step's outputs it's for, in place of every one that needs work.
    only: Only | None = None


# Long enough for any passphrase; the limit only stops huge bodies from being hashed.
Password = Annotated[str, Field(max_length=1024)]


class ShotEntries(Body):
    """What a shot shows, as a script's shot has it: its location, characters and props, and the images it chose."""

    location: Id | None = None
    characters: list[Id] = []
    props: list[Id] = []
    images: dict[Id, list[Id]] = {}
    # Which stills it has, the earlier shot it matches, and whether its keyframe is cropped out of that shot's (see
    # Shot), which decide what its stills are drawn with.
    keyframe: bool = True
    last_frame: str = ""
    match_shot: Id | None = None
    crop: bool = False


class ShotReferencesRequest(Body):
    shots: list[ShotEntries]


class LoginRequest(Body):
    username: str = Field(max_length=64)
    password: Password


class GuestRequest(Body):
    # The visitor's address, as the client saw it; null when it couldn't tell.
    address: str | None = Field(default=None, max_length=100)


class DemoOut(BaseModel):
    """What a guest of a public demo may use: how long they last, and how much they can make; and where to get Mythra,
    to run it with real providers."""

    source_url: str
    guest_hours: int
    max_projects: int
    max_scenes: int
    max_project_mb: int


class DeploymentOut(BaseModel):
    # What a guest may use when this is a public demo; null otherwise.
    demo: DemoOut | None


class PasswordChange(Body):
    current_password: Password
    new_password: Password


# Responses


# An output's status (SlotStatus), an action (Action) and their targets go out as the pipeline makes them, so a field
# added there needs nothing here.


class AssetOut(BaseModel):
    status: SlotStatus
    slot: Slot


# Costs (server/costs/): amounts are numbers in the response's currency.


class SpentOut(BaseModel):
    # Calls whose cost is known, in all.
    cost: float
    # Calls whose cost isn't known (their prices weren't set), and takes made before costs were recorded.
    unpriced: int
    unrecorded: int

    @classmethod
    def of(cls, spent: Spent) -> "SpentOut":
        return cls(cost=float(spent.cost), unpriced=spent.unpriced, unrecorded=spent.unrecorded)


class CostsOut(BaseModel):
    spent: SpentOut
    # What it's expected to cost in all once it's made: what's been spent, and for each output that still needs work,
    # one take's cost times how many takes the user usually makes.
    expected: float
    # Whether expected covers everything; gaps says what it leaves out.
    complete: bool
    gaps: list[str]
    # Whether nothing that costs anything is left to make, so it's expected to cost what it has.
    finished: bool

    @classmethod
    def of(cls, costs: Costs) -> "CostsOut":
        return cls(spent=SpentOut.of(costs.spent), expected=float(costs.expected), complete=costs.complete,
                   gaps=costs.gaps, finished=costs.finished)


class ShotCostsOut(CostsOut):
    shot: str


class SceneCostsTotalOut(CostsOut):
    number: int


class OutputCostOut(BaseModel):
    step: str
    target: Target
    spent: SpentOut
    # What another take costs with the step's model now: 0 when it calls no model or its platform costs nothing, null
    # when it isn't known.
    per_take: float | None
    # The model that another take would call now ("platform/id"); null when it calls none.
    model: str | None
    takes_per_output: float
    # What it will have cost once it's made: spent, and per_take times takes_per_output while it needs work.
    expected: float | None
    needs_work: bool
    # Why expected isn't known, or leaves something out.
    gap: str | None
    # The same of per_take, also for an output that's done.
    take_gap: str | None

    @classmethod
    def of(cls, output: OutputCost) -> "OutputCostOut":
        return cls(step=output.step, target=output.target, spent=SpentOut.of(output.spent),
                   per_take=_money(output.per_take), model=output.model, takes_per_output=output.takes_per_output,
                   expected=_money(output.expected), needs_work=output.needs_work, gap=output.gap,
                   take_gap=output.take_gap)


class SceneCostsOut(BaseModel):
    currency: str
    # The whole scene (its shots and its own outputs); its own outputs: the script, music and ambience; each shot.
    total: CostsOut
    scene: CostsOut
    shots: list[ShotCostsOut]
    # Every output of the scene, as its status lists them (reference images too, which count toward the project).
    outputs: list[OutputCostOut]
    # By step, how many takes the user usually makes of an output, where they've made any (1 is assumed elsewhere).
    takes_per_output: dict[str, float]

    @classmethod
    def of(cls, costs: SceneCosts) -> "SceneCostsOut":
        return cls(
            currency=CURRENCY,
            total=CostsOut.of(costs.total),
            scene=CostsOut.of(costs.scene),
            shots=[ShotCostsOut(shot=shot, **CostsOut.of(each).model_dump()) for shot, each in costs.shots.items()],
            outputs=[OutputCostOut.of(output) for output in costs.outputs],
            takes_per_output=costs.takes_per_output,
        )


class ProjectCostsOut(BaseModel):
    currency: str
    total: CostsOut
    scenes: list[SceneCostsTotalOut]
    references: CostsOut
    # Spent outside the scenes and reference images: suggestions, and outputs since deleted.
    other: SpentOut

    @classmethod
    def of(cls, costs: ProjectCosts) -> "ProjectCostsOut":
        return cls(
            currency=CURRENCY,
            total=CostsOut.of(costs.total),
            scenes=[SceneCostsTotalOut(number=number, **CostsOut.of(each).model_dump())
                    for number, each in costs.scenes.items()],
            references=CostsOut.of(costs.references),
            other=SpentOut.of(costs.other),
        )


class TakeCostOut(BaseModel):
    take: int
    # Null when its price wasn't known.
    cost: float | None


class ChangeCostOut(BaseModel):
    take: int
    # Without reference images: 0 when it costs nothing, null when it isn't known.
    cost: float | None
    # What the cost leaves out, or why it isn't known.
    gap: str | None


class OutputCostsOut(BaseModel):
    currency: str
    output: OutputCostOut
    # The takes whose calls were recorded; a take not listed was made before costs were recorded (or wasn't made by
    # a model).
    takes: list[TakeCostOut]
    # What changing each take as described costs, for those that can be.
    changes: list[ChangeCostOut]

    @classmethod
    def of(cls, costs: OutputCosts) -> "OutputCostsOut":
        return cls(
            currency=CURRENCY,
            output=OutputCostOut.of(costs.output),
            takes=[TakeCostOut(take=take, cost=_money(cost)) for take, cost in sorted(costs.takes.items())],
            changes=[ChangeCostOut(take=take, cost=_money(cost), gap=gap)
                     for take, (cost, gap) in sorted(costs.changes.items())],
        )


def _money(amount: Decimal | None) -> float | None:
    return None if amount is None else float(amount)


class ProjectSummary(BaseModel):
    id: str
    title: str
    premise: str
    aspect_ratio: str
    created_at: datetime
    # Its workflow's ID (GET /workflows), and the workflow's name; the ID when its file is gone.
    workflow: str
    workflow_name: str


class TrashedProjectOut(BaseModel):
    """A project in the trash (GET /trash/projects)."""

    id: str
    title: str
    # What its workflow calls a project and a scene; the defaults when its file is gone.
    names: NamesOut
    # How many scenes it has, without those in a trash of its own.
    scenes: int
    # What was spent on it in all, in this currency.
    currency: str
    spent: SpentOut
    # When it's deleted for good.
    trashed_until: datetime

    @classmethod
    def of(cls, project: TrashedProject, spent: Spent) -> "TrashedProjectOut":
        workflow = workflow_files().get(project.workflow)
        names = workflow.names if workflow else Names()
        return cls(id=project.id, title=project.title, names=NamesOut(**names.model_dump()), scenes=project.scenes,
                   currency=CURRENCY, spent=SpentOut.of(spent), trashed_until=project.trashed_until)


class ScriptUseOut(BaseModel):
    """Something of the project the scenes' scripts use: a character, location or prop (with image, one of its extra
    images), or a track, used as_kind; and the scenes whose script uses it, those in the project's trash apart."""

    kind: str
    id: str
    image: str | None
    as_kind: TrackKind | None
    scenes: list[int]
    trashed: list[int]


class ReferenceLimitOut(BaseModel):
    """A step that sends a shot's reference images to its model, and how many its model takes."""

    step: str
    label: str
    max_reference_images: int


class ShotReferenceOut(BaseModel):
    """A reference image of something a shot shows (with image, one of its extra images), or with kind "shot", the
    keyframe of a shot (by ID: this one's, for its end frame, or the one it matches); and the steps whose models take
    it: none when there are more than they take."""

    kind: AssetKind | Literal["shot"]
    id: str
    image: str | None
    steps: list[str]


def _shot_reference(target: Target, steps: list[str]) -> ShotReferenceOut:
    if not target.is_asset:
        return ShotReferenceOut(kind="shot", id=target.shot_id, image=None, steps=steps)
    kind, asset_id = target.asset_ref
    return ShotReferenceOut(kind=kind, id=asset_id, image=target.image, steps=steps)


class ShotReferencesOut(BaseModel):
    limits: list[ReferenceLimitOut]
    # For each shot asked about, in order, its reference images, most important first, then keyframes.
    shots: list[list[ShotReferenceOut]]
    # For each shot asked about, the steps of limits that picture it.
    pictured_by: list[list[str]]

    @classmethod
    def of(cls, references: ShotReferences) -> "ShotReferencesOut":
        return cls(
            limits=[
                ReferenceLimitOut(step=step.NAME, label=step.LABEL, max_reference_images=limit)
                for step, limit in references.limits
            ],
            shots=[[_shot_reference(target, steps) for target, steps in shot] for shot in references.shots],
            pictured_by=references.pictured_by,
        )


class SceneCreated(BaseModel):
    number: int


class SceneLengthOut(BaseModel):
    """How long the scene runs, in seconds, against its target; shots is each shot's clip length by ID."""

    seconds: float
    target_seconds: int | None
    shots: dict[str, float]

    @classmethod
    def of(cls, length: SceneLength) -> "SceneLengthOut":
        return cls(**dataclasses.asdict(length))


class StagingCheckOut(BaseModel):
    """What saving a staging would do: what's wrong with it, which PUT refuses it for, and while there's nothing, what
    it puts out of date in use that isn't already. take: the scene's staging in use, by take number, which a client that
    started from another one hasn't seen; null while there's none."""

    problems: list[str]
    out_of_date: list[Dependent]
    take: int | None


class SetCheckOut(BaseModel):
    """What saving a location's set would do: what it puts out of date in use that isn't already, in every scene, or has
    more of made again, with why where it can be told (whose seat is gone); what one take of each costs together, as far
    as it's known; and how many of them cost more than that, or can, since what they cost isn't known, or not all.
    take: the set's take in use, by number, which a client that started from another one hasn't seen; null while there's
    none."""

    out_of_date: list[Dependent]
    cost: float
    unknown: int
    currency: str = CURRENCY
    take: int | None

    @classmethod
    def of(cls, check: SetCheck) -> "SetCheckOut":
        return cls(out_of_date=check.out_of_date, cost=float(check.cost), unknown=check.unknown, take=check.take)


class SceneSummaryOut(BaseModel):
    number: int
    direction: str | None
    summary: str | None
    shots: int
    cover_shot: str | None
    states: dict[SlotState, int]
    script: ScriptInUse | None
    video_behind: list[str] | None
    update_can_cost: bool

    @classmethod
    def of(cls, summary: SceneSummary) -> "SceneSummaryOut":
        return cls(**dataclasses.asdict(summary))


class ShotNumberingOut(BaseModel):
    id: str
    effects: list[str]


class SceneNumberingOut(BaseModel):
    """A scene's number and its shots with their sound effects, in order; see SceneNumbering."""

    number: int
    shots: list[ShotNumberingOut]

    @classmethod
    def of(cls, scene: SceneNumbering) -> "SceneNumberingOut":
        return cls.model_validate(dataclasses.asdict(scene))


@dataclasses.dataclass(frozen=True)
class ModelOut(Model):
    """A model as the API shows it: every field of Model, so a new capability needs nothing here, and these."""

    # Speech models: the voice speakers without one get on the model's platform; None means each needs one.
    default_voice: str | None = None
    # Whether speakers choose from its voices when it speaks their lines (GET .../voices): a speech model's, or a
    # video model's that takes voices, as long as there's a client to list them.
    has_voices: bool = False
    # Why it can't run now, in words for the person; None when it can. Its kind, for a client to say it in a few words
    # of its own: retired, no_client, not_run (a public demo's), not_installed (the client's libraries, or the service
    # it runs the model on, aren't on this server) or api_key.
    unavailable: str | None = None
    unavailable_kind: UnavailableKind | None = None

    @classmethod
    def of(cls, model: Model, default_voice: str | None = None, unavailable: Unavailable | None = None) -> "ModelOut":
        speaks = model.type is ModelType.SPEECH or model.max_voices > 0
        has_voices = speaks and BaseClient.is_registered(model.platform, model.type)
        return cls(
            **vars(model), default_voice=default_voice, has_voices=has_voices,
            unavailable=None if unavailable is None else unavailable.reason,
            unavailable_kind=None if unavailable is None else unavailable.kind,
        )


class StepModelOut(BaseModel):
    """The model one of a project's steps would call if it ran now, and why it can't run here, if it can't."""

    step: str
    platform: str
    model_id: str
    # Why the step can't run it now, in words for the person, and its kind, as ModelOut has them; None when it can.
    # A retired model, or one its client doesn't list any more, still runs for the project that has it, so no_client
    # here is a model that no client can run at all (its platform has none for the type, or the one it has can't run
    # this model any more), and retired is never said.
    unavailable: str | None
    unavailable_kind: UnavailableKind | None

    @classmethod
    def of(cls, each: StepModel) -> "StepModelOut":
        return cls(
            step=each.step.NAME, platform=each.model.platform, model_id=each.model.id,
            unavailable=None if each.cant_run is None else each.cant_run.reason,
            unavailable_kind=None if each.cant_run is None else each.cant_run.kind,
        )


class ApiKeyOut(BaseModel):
    """A platform's API key as the settings page shows it: never the key itself."""

    platform: str
    # The provider's name, and what kind of key it takes where that needs saying.
    provider: str
    note: str
    is_set: bool
    # Whether it can be decrypted with the deployment's secret key file; one that can't is entered again.
    readable: bool
    # Its last few characters; None when none is set or it's too short to show any of.
    hint: str | None
    updated_at: datetime | None
    updated_by: str | None
    # Whether its provider can be asked whether it takes a key (POST .../test).
    can_test: bool

    @classmethod
    def of(cls, platform: str, declared: ApiKey, stored: StoredKey | None) -> "ApiKeyOut":
        return cls(
            platform=platform,
            provider=declared.provider,
            note=declared.note,
            is_set=stored is not None,
            readable=stored is not None and stored.readable,
            hint=stored and stored.hint,
            updated_at=stored and stored.updated_at,
            updated_by=stored and stored.updated_by,
            can_test=BaseClient.key_check(platform) is not None,
        )


class ApiKeyIn(Body):
    key: Annotated[str, Field(min_length=1, max_length=MAX_API_KEY_CHARS)]


class KeyTestIn(Body):
    """The key to check; None for the saved one."""

    key: Annotated[str, Field(min_length=1, max_length=MAX_API_KEY_CHARS)] | None = None


class KeyTestOut(BaseModel):
    """What a provider said of a key: it took it (True), refused it (False), or its answer didn't say (None)."""

    works: bool | None
    message: str


class PlanIn(Body):
    """A platform's billing and plan, replacing the file's entry whole (see server/costs/prices.py); ends_on, the last
    day a plan that ends (rather than renews) can be used."""

    billing: PaidBilling
    plan_prices: dict[str, NonNegativeFloat] = {}
    plan_price: NonNegativeFloat | None = None
    allowance: PositiveFloat | None = None
    ends_on: date | None = None

    def value(self) -> dict:
        """As the prices file would give it: only the plan fields set."""
        return {key: value for key, value in self.model_dump(mode="json").items() if value is not None and value != {}}


class RatesIn(Body):
    """A model's rates for a billing, by meter: dollars per use, plan units by allowance. None for a billing goes back
    to the file's."""

    billing: PaidBilling
    rates: dict[str, NonNegativeFloat]


class LimitIn(Body):
    """A limit's fields over the file's; null clears one (at_once back to one at a time)."""

    at_once: PositiveInt | None = None
    per_minute: PositiveInt | None = None
    per_day: PositiveInt | None = None


class PricesOut(BaseModel):
    currency: str = CURRENCY
    platforms: list[PlatformPricesView]
    unused: list[Unused]


class LimitsOut(BaseModel):
    groups: list[LimitView]
    models: list[LimitView]
    unused: list[Unused]


class DefaultModelOut(BaseModel):
    """The model new projects take for a type; None when the type has no default."""

    type: ModelType
    model: ModelOut | None


class VoiceOut(BaseModel):
    id: str
    name: str
    description: str
    sample_url: str | None
    # The platform's default voice, used for speakers who have none set.
    is_default: bool

    @classmethod
    def of(cls, voice: Voice, default_voice: str | None) -> "VoiceOut":
        return cls(**dataclasses.asdict(voice), is_default=voice.id == default_voice)


class VoiceSampleOut(BaseModel):
    """A short line spoken in a voice: the file as the speech model made it (MP3), base64-encoded."""

    audio_base64: str
    duration_seconds: float

    @classmethod
    def of(cls, audio: AudioOutput) -> "VoiceSampleOut":
        return cls(audio_base64=base64.b64encode(audio.data).decode(), duration_seconds=audio.duration_seconds)


class ClonedVoiceOut(BaseModel):
    """A voice cloned from a recording, now the speaker's voice on platform."""

    platform: str
    voice_id: str
    duration_seconds: float

    @classmethod
    def of(cls, cloned: ClonedVoice) -> "ClonedVoiceOut":
        return cls(platform=cloned.platform, voice_id=cloned.voice.id, duration_seconds=cloned.sample.duration_seconds)


class SuggestedVoiceOut(BaseModel):
    id: str
    name: str
    description: str
    sample_url: str | None


class SuggestionOut(BaseModel):
    field: SuggestionField
    # Set for text fields.
    text: str | None = None
    # Set for images: the file as the image model made it (usually PNG), base64-encoded.
    image_base64: str | None = None
    # Set for voices (text is its ID), so it can be shown without listing every voice.
    voice: SuggestedVoiceOut | None = None
    # Set for a track's audio: the file as the music or sound model made it, base64-encoded, its format (the extension
    # to save it with, such as ".mp3") and its length.
    audio_base64: str | None = None
    audio_extension: str | None = None
    duration_seconds: float | None = None
    # The seed the model was given, if it takes one: sent again, it makes the same suggestion from the same form.
    seed: int | None = None
    # What its model calls cost, in currency; None when that isn't known.
    cost: float | None = None
    currency: str = CURRENCY


class TrackKindOut(BaseModel):
    kind: TrackKind
    # How a track of the kind is labelled, such as "Sound effect", and named in a sentence, such as "a sound effect".
    label: str
    phrase: str
    # The type of the model that makes its audio.
    model_type: ModelType
    # How long a new track's generated audio is until the user changes it, in seconds.
    default_seconds: float
    # A track of the kind a project could have, to show in empty fields.
    example_name: str
    example_description: str

    @classmethod
    def of(cls, kind: TrackKind) -> "TrackKindOut":
        step, info = track_steps()[kind], track_kind(kind)
        return cls(
            kind=kind,
            label=info.name[:1].upper() + info.name[1:],
            phrase=info.phrase,
            model_type=required(step.MODEL_TYPE, f"{step.NAME} makes {kind} tracks without a model"),
            default_seconds=info.default_seconds,
            example_name=info.example_name,
            example_description=info.example_description,
        )


# How a client shows each step's output, by the step's file extension.
# How a client shows a step's output: by its extension, or the step's own MEDIA ("layout": a set or a staging, shown by
# pictures of it).
StepMedia = Literal["script", "image", "audio", "video", "captions", "layout"]
MEDIA: dict[str, StepMedia] = {
    ".json": "script",
    ".png": "image",
    ".mp3": "audio",
    ".mp4": "video",
    ".vtt": "captions",
}


class StepOut(BaseModel):
    name: str
    label: str
    scope: Scope
    model_type: ModelType | None
    media: StepMedia
    uploadable: bool
    # Whether a take can be changed by describing the change (POST .../changes): images and videos.
    changeable: bool
    # Whether a take can be cropped into a new take (POST .../crops): a shot's keyframe and end frame.
    croppable: bool
    # What the user sets on each output for its model (PUT .../slots/{step}/settings), by name, such as ["speaker"]
    # for lip sync; the client shows a control for each it knows.
    settings: list[str]
    # For a step that makes a still of a shot's frame, which: "first" (its keyframe) or "last" (its end frame).
    frame: Literal["first", "last"] | None
    # Whether it makes the shots' picture (their videos), or something made from that: what a scene run leaves out when
    # it's asked to do without them (RunRequest.without_picture).
    from_picture: bool

    @classmethod
    def of(cls, step: Step) -> "StepOut":
        return cls(
            name=step.NAME,
            label=step.LABEL,
            scope=step.SCOPE,
            model_type=step.MODEL_TYPE,
            media=cast(StepMedia, step.MEDIA) if step.MEDIA else MEDIA[step.EXTENSION],
            uploadable=step.UPLOADABLE,
            changeable=step.changeable,
            croppable=step.croppable,
            settings=[] if step.SETTINGS is None else list(step.SETTINGS.model_fields),
            frame=step.FRAME,
            from_picture=step.NAME in from_picture(),
        )


def _steps() -> list[Step]:
    """Every step: the default workflow's in its order, then any others. Which a project runs, and in what order, is
    its workflow's."""
    order = workflow_file(DEFAULT_WORKFLOW).steps
    return sorted(STEPS_BY_NAME.values(), key=lambda step: order.index(step.NAME) if step.NAME in order else len(order))


class LoudnessStandardOut(BaseModel):
    """A loudness standard a project's scenes can be mixed to: its integrated loudness and its true-peak ceiling."""

    name: LoudnessTarget
    label: str
    lufs: float
    true_peak_db: float


class MixOut(BaseModel):
    """The levels a scene's sound is mixed at before its editing moves them, in dB, so a client can play a scene as
    it's being edited: lines, effects, music and ambience; how far music drops under lines and how long it takes to
    get there and back; how quickly every sound fades in and out so it doesn't click; and how much of a looped
    ambience's end and start overlap each time it comes round. clip_db: the level of the sound a clip was made with
    (what the workflow makes with the picture)."""

    voice_db: float
    clip_db: float
    effect_db: float
    music_db: float
    ambience_db: float
    duck_db: float
    duck_ramp_seconds: float
    edge_fade_seconds: float
    loop_crossfade_seconds: float

    @classmethod
    def current(cls) -> "MixOut":
        return cls(voice_db=VOICE_DB, clip_db=CLIP_DB, effect_db=EFFECT_DB, music_db=MUSIC_DB, ambience_db=AMBIENCE_DB,
                   duck_db=DUCK_DB, duck_ramp_seconds=DUCK_RAMP_SECONDS, edge_fade_seconds=EDGE_FADE_SECONDS,
                   loop_crossfade_seconds=LOOP_CROSSFADE_SECONDS)


class StateOut(BaseModel):
    """A state an output can be in (SlotStatus.state), and the label a client shows for it, as a badge says it."""

    name: SlotState
    label: str


class NewShapeOut(BaseModel):
    """What a shape is as it's put in a set by hand: its width, depth and height in metres, and its colour."""

    size: tuple[float, float, float]
    colour: str


class StagingRulesOut(BaseModel):
    """What a staging changed by hand can hold: how wide a shot's camera sees, by its vertical field of view in
    degrees; how many extras, and how many props; and how long a shot's words about the extras, or about what's added
    at the end, can be. And a set: how many shapes, how long the name of one can be, and what a new one is; how long a
    side of anything in it, or of its room, can be, in metres; how long the words for what it looks like can be; and how
    bright a sign's picture is drawn, and that of one that's lit (WallPicture.brightness)."""

    min_fov: float
    max_fov: float
    max_placed: int
    max_text: int
    max_shapes: int
    max_shape_name: int
    new_shape: NewShapeOut
    max_length: float
    max_look: int
    sign_brightness: tuple[float, float]

    @classmethod
    def current(cls) -> "StagingRulesOut":
        return cls(min_fov=MIN_FOV, max_fov=MAX_FOV, max_placed=MAX_PLACED, max_text=MAX_TEXT, max_shapes=MAX_SHAPES,
                   max_shape_name=MAX_SHAPE_NAME,
                   new_shape=NewShapeOut(size=NEW_SHAPE_SIZE, colour=NEW_SHAPE_COLOUR), max_length=MAX_LENGTH,
                   max_look=MAX_LOOK, sign_brightness=SIGN_BRIGHTNESS)


class ProjectRulesOut(BaseModel):
    """What a project can hold, so a form can be checked before it's sent; the API checks everything again."""

    max_seed: int
    max_document_chars: int
    max_total_document_chars: int
    max_track_bytes: int
    max_voice_sample_bytes: int
    # The longest description of a change to a take (POST .../changes).
    max_change_chars: int
    # How many rules a project can have, and the longest one (PUT /projects/{id}/rules).
    max_rules: int
    max_rule_chars: int
    # How many days what's deleted stays in the trash, to be restored: a project (DELETE /projects/{id}), and a scene in
    # its project's (DELETE /projects/{id}/scenes/{n}).
    trash_days: int
    # The longest a transition between shots or a fade at a scene's start or end can be, and the longest black held
    # before or after a scene.
    max_transition_seconds: float
    max_black_seconds: float
    # The shortest a shot and a sound effect can be trimmed to; how far a sound's level can be moved from the mix's,
    # in dB; the longest the music or ambience can take to fade in or out (and an effect to fade out), and how long
    # the music or ambience takes where it comes in or goes out at a time of its own, unless that's set.
    min_shot_seconds: float
    min_effect_seconds: float
    min_gain_db: float
    max_gain_db: float
    max_bed_fade_seconds: float
    bed_fade_seconds: float
    # An end card: the longest it can be held after the picture, the smallest share of the frame its graphic can be
    # fitted into, where in the frame it can sit, and its margin from the frame's edges there (as a share of the
    # frame's height); and the largest graphic file.
    max_end_card_seconds: float
    min_end_card_size: float
    card_positions: list[CardPosition]
    card_margin: float
    max_graphic_bytes: int
    # The narrowest crop the user can draw of the keyframe a cropped shot's keyframe is cut out of, as a share of its
    # width (the keyframe's crop setting).
    min_crop_width: float
    staging: StagingRulesOut
    mix: MixOut
    # The extensions of the audio formats tracks and voice recordings can be in.
    audio_extensions: list[str]
    # The extensions of the files that can be uploaded as a take, by the media of its step.
    upload_extensions: dict[StepMedia, list[str]]
    # The largest file that can be uploaded as a take, the largest when it's captions (which have a smaller limit of
    # their own), and the longest sound an uploaded file (a take, a track or a voice recording) can hold, which is known
    # once the file is read.
    max_upload_bytes: int
    max_caption_bytes: int
    max_sound_seconds: int
    # A model is chosen for each type, for every step of that type.
    model_types: list[ModelType]
    # The type of model each step that uses one takes, by step: a project's models are chosen per step
    # (PUT /projects/{id}/models/{step}), so a type's model is changed for each of its steps.
    model_steps: dict[str, ModelType]
    track_kinds: list[TrackKindOut]
    # Every step: the default workflow's in its order, then any others (a project runs its workflow's).
    steps: list[StepOut]
    # The loudness standards a project can choose (its loudness), in the order to offer them.
    loudness_standards: list[LoudnessStandardOut]
    # Every state an output can be in, with the label a client shows for it ("Not made yet"); a message says the same
    # words in lower case (STATE_WORDS).
    states: list[StateOut]

    @classmethod
    def current(cls) -> "ProjectRulesOut":
        return cls(
            max_seed=MAX_SEED,
            max_document_chars=MAX_DOCUMENT_CHARS,
            max_total_document_chars=MAX_TOTAL_DOCUMENT_CHARS,
            max_track_bytes=MAX_TRACK_BYTES,
            max_voice_sample_bytes=MAX_VOICE_SAMPLE_BYTES,
            max_change_chars=MAX_CHANGE_CHARS,
            max_rules=MAX_RULES,
            max_rule_chars=MAX_RULE_CHARS,
            trash_days=TRASH_DAYS,
            max_transition_seconds=MAX_TRANSITION_SECONDS,
            max_black_seconds=MAX_BLACK_SECONDS,
            min_shot_seconds=MIN_SHOT_SECONDS,
            min_effect_seconds=MIN_EFFECT_SECONDS,
            min_gain_db=MIN_GAIN_DB,
            max_gain_db=MAX_GAIN_DB,
            max_bed_fade_seconds=MAX_BED_FADE_SECONDS,
            bed_fade_seconds=BED_FADE_SECONDS,
            max_end_card_seconds=MAX_END_CARD_SECONDS,
            min_end_card_size=MIN_END_CARD_SIZE,
            card_positions=list(get_args(CardPosition)),
            card_margin=CARD_MARGIN,
            max_graphic_bytes=MAX_GRAPHIC_BYTES,
            min_crop_width=MIN_CROP_WIDTH,
            staging=StagingRulesOut.current(),
            mix=MixOut.current(),
            audio_extensions=list(AUDIO_EXTENSIONS.values()),
            upload_extensions={MEDIA[kind]: list(extensions) for kind, extensions in ACCEPTED.items()},
            max_upload_bytes=MAX_UPLOAD_BYTES,
            max_caption_bytes=MAX_CAPTION_BYTES,
            max_sound_seconds=MAX_SOUND_SECONDS,
            model_types=list(ModelType),
            model_steps={step.NAME: step.MODEL_TYPE for step in _steps() if step.MODEL_TYPE},
            track_kinds=[TrackKindOut.of(kind) for kind in track_steps()],
            steps=[StepOut.of(step) for step in _steps()],
            loudness_standards=[
                LoudnessStandardOut(name=name, label=standard.label, lufs=standard.loudness.lufs,
                                    true_peak_db=standard.loudness.true_peak_db)
                for name, standard in STANDARDS.items()
            ],
            states=[StateOut(name=state, label=STATE_LABELS[state]) for state in get_args(SlotState)],
        )
