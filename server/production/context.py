"""What a step can see while planning and producing: the project, the current scene and their saved takes."""

import dataclasses
import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any, Literal

import pydantic

from server.catalog import Catalog
from server.clients.base_client import BaseClient
from server.clients.errors import ProviderError
from server.clients.logged_client import Call, LoggedClient, OnCall
from server.constants.ai_platforms import Model
from server.production.models import Basis, BasisTake, Project, SceneState, Script, Shot, Slot, Take
from server.production.names import names
from server.production.outputs import output_key
from server.production.steps.base_step import InputFile, Plan, Step, StepError
from server.production.steps.registry import step_label
from server.production.store import ProjectStore
from server.production.target import Target
from server.production.workflow import Workflow, workflow_file

# Where a target's seed comes from: its own pinned one, its bible entry's, or the project's for the model's type.
SeedSource = Literal["output", "entry", "project"]


class OtherModelError(Exception):
    """A run came to need another model than the one it was started for, or one when it was started for none, since the
    project changed as it started. It called none and saved nothing, so its target is to be looked at again."""


@dataclass(frozen=True)
class ModelUse:
    """What a job's run may ask of models, as the worker counted it toward their limits when it started the run, and
    who's told of its calls. A run outside a job has none: it may call any model, and fails whatever refuses it."""

    # The one model it may call ("platform/id"), or None for none.
    model: str | None
    # Told of each rate limit that refused one of its calls before anything was made, and whether the run made
    # something all the same: whether it's worth waiting out (see Pipeline.run_target).
    refused: Callable[[ProviderError, bool], bool] = lambda error, made_some: False
    # Told of each call that succeeded, whatever becomes of the run.
    made: Callable[[], None] = lambda: None


class StepContext:
    def __init__(
        self,
        store: ProjectStore,
        project: Project,
        scene: SceneState | None = None,
        *,
        user_id: int | None = None,
        use: ModelUse | None = None,
    ) -> None:
        self.store = store
        self.project = project
        self.scene = scene
        # Who the run is for, and the model calls made through the context's clients since they were last recorded
        # (Pipeline records them with what they made, server/costs/ledger.py).
        self.user_id = user_id
        self.calls: list[Call] = []
        # What the run may ask of models; None for one outside a job.
        self.use = use
        self._scripts: dict[str, Script] = {}
        # Other scenes of the project, loaded to name their shots in messages.
        self._other_scenes: dict[int, SceneState | None] = {}
        # Contexts of the project's scenes, for one without a scene (see context_for).
        self._scene_contexts: dict[int, StepContext] = {}
        self._saved_project = _snapshot(project)
        self._saved_scene = _snapshot(scene)

    @property
    def current_scene(self) -> SceneState:
        """The loaded scene, which every context a scene's steps run in has."""
        if self.scene is None:
            raise StepError(f"No {names().scene} is loaded")
        return self.scene

    # Saving

    def save(self) -> None:
        """Save the project and scene, each only if it changed since it was loaded or last saved.

        Saving only what changed keeps runs on different scenes of one project from conflicting.
        """
        if _snapshot(self.project) != self._saved_project:
            self.store.save_project(self.project)
            self._saved_project = _snapshot(self.project)
        if self.scene is not None and _snapshot(self.scene) != self._saved_scene:
            self.store.save_scene(self.project.id, self.scene)
            self._saved_scene = _snapshot(self.scene)

    def save_output(self, step: Step, target: Target) -> None:
        """Save what a run of a step did for a target: the project and scene, for an EXCLUSIVE step; otherwise just the
        target's slot, so runs of other outputs save beside it. The context's versions aren't brought up to date by
        the latter, so a whole save of it afterwards conflicts.

        Raises RuntimeError if a step that isn't exclusive changed anything but its output, which saving the slot would
        lose.
        """
        if step.EXCLUSIVE:
            self.save()
            return
        key = target.slot_key(step.NAME)
        project, scene = _snapshot(self.project), _snapshot(self.scene)
        if _without(project, key) != _without(self._saved_project, key) or _without(scene, key) != _without(
            self._saved_scene, key
        ):
            raise RuntimeError(f"{step.NAME} changed more than its output for {target.describe()}; make it EXCLUSIVE")
        self.store.save_slot(self.project.id, step.NAME, target, self.slot(step.NAME, target))
        self._saved_project, self._saved_scene = project, scene

    # The workflow

    @cached_property
    def workflow(self) -> Workflow:
        """The project's workflow, with the options it picked: the steps it runs, and which makes each sound. Raises
        WorkflowError when its file is gone."""
        return workflow_file(self.project.workflow).resolve(self.project.workflow_choices)

    # Models

    @cached_property
    def catalog(self) -> Catalog:
        """The model catalog, loaded once per context so status checks don't query it for every slot."""
        return self.store.load_catalog()

    def model(self, step: Step) -> Model:
        """The model chosen for a step, defaulting to the catalog's default model of the step's type."""
        if step.MODEL_TYPE is None:
            raise ValueError(f"{step.NAME} doesn't use a model")
        choice = self.project.model_choices.get(step.NAME)
        if choice is None:
            return self.catalog.default_model(step.MODEL_TYPE)
        return self.catalog.model(choice.platform, choice.model_id)

    def client(self, step: Step, plan: Plan) -> LoggedClient:
        """A client for the step's model, giving it the plan's seed (see client_of). Raises RuntimeError for a plan that
        says it calls no model, since the worker counted its run toward no limit."""
        if not plan.calls_model:
            raise RuntimeError(f"{step.NAME}'s plan calls no model, so its run can't")
        return self.client_of(self.model(step), plan.seed)

    def client_of(self, model: Model, seed: int | None) -> LoggedClient:
        """The one place a run's clients are made: every call is logged, kept in calls to be recorded, and told to the
        worker of the run's job. Raises OtherModelError for a model the worker didn't start the run for, which would be
        called without counting toward its limits. The project is loaded once for a run, so that's always before its
        first call."""
        if self.use is not None and str(model) != self.use.model:
            raise OtherModelError(f"Started for {self.use.model or 'no model'}, but it needs {model} now")
        return client_for(model, seed, self._called)

    def _called(self, call: Call) -> None:
        self.calls.append(call)
        if call.ok and self.use is not None:
            self.use.made()

    def model_called(self, step: Step, plan: Plan | None) -> Model | None:
        """The model a run of the plan calls, or None when it calls none; without a plan, the step's."""
        if step.MODEL_TYPE is None or (plan is not None and not plan.calls_model):
            return None
        return self.model(step)

    def take_calls(self) -> list[Call]:
        """The calls made since this was last asked, to record."""
        calls, self.calls = self.calls, []
        return calls

    def plan(self, step: Step, target: Target) -> Plan:
        """The step's plan for a target, with its seed (see seed) when there is one and the plan calls the model."""
        plan = step.plan(self, target)
        seed, _ = self.seed(step, target)
        return plan if seed is None or not plan.seeded else dataclasses.replace(plan, seed=seed)

    def seed(self, step: Step, target: Target) -> tuple[int | None, SeedSource | None]:
        """The seed runs of a target use, and where it comes from: the output's pinned seed, else its entry's (for a
        reference image), else the project's for the model's type. None when the model takes no seed or none is set,
        so each run picks a new one."""
        if step.MODEL_TYPE is None or not self.model(step).supports_seed:
            return None, None
        pinned = self.slot(step.NAME, target).seed
        if pinned is not None:
            return pinned, "output"
        if target.is_asset:
            entry = self.project.asset(*target.asset_ref)
            if entry is not None and entry.seed is not None:
                return entry.seed, "entry"
        project_seed = self.project.seeds.get(step.MODEL_TYPE)
        return (None, None) if project_seed is None else (project_seed, "project")

    def plan_hash(self, plan: Plan) -> str:
        """The hash of a plan's request, which a take made from it records as its input_hash. The model isn't part of
        it: choosing another model doesn't make a take stale, unless the new model changes the request (its prompt,
        params, files or seed)."""
        return _digest(_hash_basis(plan))

    def made_from(self, step: Step, target: Target, plan: Plan, recorded: str) -> bool:
        """Whether a take (or skip) of the target that recorded this hash was made from the plan's request: it has the
        plan's hash, or that of one of the step's older plans for the same inputs (Step.older_plans), or, for any of
        them, the one takes got before the model was left out of it, with any model of the step's type (whichever made
        it). Those are only worked out when the plan's hash doesn't match, so up-to-date takes cost nothing more."""
        if recorded == self.plan_hash(plan):
            return True
        bases = [_hash_basis(each) for each in [plan, *step.older_plans(self, target, plan)]]
        if any(recorded == _digest(basis) for basis in bases[1:]):
            return True
        models = [None] if step.MODEL_TYPE is None else [
            str(model) for model in self.catalog.models(model_type=step.MODEL_TYPE, include_retired=True)
        ]
        return any(recorded == _digest({**basis, "model": model}) for basis in bases for model in models)

    def old_plan_hash(self, plan: Plan, model: str | None) -> str:
        """The hash a take made from the plan by model ("platform/id", None for a step without one) got before the
        model was left out of it."""
        return _digest({**_hash_basis(plan), "model": model})

    # Slots and takes

    def slot(self, step_name: str, target: Target) -> Slot:
        slots = self.project.project_slots if target.scene is None else self._scene_for(target).slots
        return slots.setdefault(target.slot_key(step_name), Slot())

    def context_for(self, target: Target) -> "StepContext":
        """The context a target's output is read in: this one for a target of the project (its own outputs and the
        bible's) or of its loaded scene; for another scene's, from a context without a scene (such as the whole
        film's, which is made from every scene), a context of that scene as it's saved, loaded once. A scene's
        context doesn't reach other scenes (_scene_for refuses them)."""
        if target.scene is None or self.scene is not None:
            return self
        number = target.scene
        if number not in self._scene_contexts:
            try:
                scene = self.store.load_scene(self.project.id, number)
            except LookupError as error:
                raise StepError(f"{names().capital_scene} {self.scene_place(number)} isn't there any more") from error
            context = StepContext(self.store, self.project, scene, user_id=self.user_id, use=self.use)
            # Loaded once for the project, not again for each scene.
            context.__dict__["catalog"] = self.catalog
            self._scene_contexts[number] = context
        return self._scene_contexts[number]

    def selected_take(self, step_name: str, target: Target) -> Take | None:
        return self.slot(step_name, target).selected_take()

    def basis(self, step: Step, target: Target, changed: Take | None = None,
              content: dict[str, Any] | None = None) -> Basis | None:
        """What a take of the target made now counts as made from, for a step that looks back at it (Step.LOOKS_BACK):
        the takes in use of what it waits for, and its seed. changed: the take that this content was made from by
        changing some of it, of which the rest may be from earlier ones (Basis.kept). None for any other step, and
        while something it waits for has no take."""
        if not step.LOOKS_BACK:
            return None
        found = []
        for name, each in step.dependencies(self, target):
            take = self.selected_take(name, each)
            if take is None:
                return None
            key = output_key(name, each, target.scene)
            found.append(BasisTake(output=key, take=take.number, content_hash=take.content_hash))
        kept = {} if changed is None or content is None else step.kept(self, changed, content)
        return Basis(takes=found, seed=self.seed(step, target)[0], kept=kept)

    def based_on(self, take: Take, step_name: str, target: Target) -> Take | None:
        """The take of one of the scene's outputs, or the bible's, that one of the scene's takes counts as made from.
        None when it doesn't say, or when that take isn't there any more."""
        key = output_key(step_name, target, self.current_scene.number)
        takes = [] if take.based_on is None else take.based_on.takes
        return next((self.basis_take(each, step_name, target) for each in takes if each.output == key), None)

    def basis_take(self, basis: BasisTake, step_name: str, target: Target) -> Take | None:
        """The take of an output that a basis names, or None when it isn't there any more."""
        return next((take for take in self.slot(step_name, target).takes
                     if (take.number, take.content_hash) == (basis.take, basis.content_hash)), None)

    def selected_media(self, step_name: str, target: Target) -> InputFile:
        """The selected take of a media output, to send a model, raising StepError if there's none."""
        take = self.selected_take(step_name, target)
        if take is None or take.media_key is None:
            raise StepError(f"No {step_label(step_name)} selected for {self.describe(target)}")
        return InputFile(step_name, target, take)

    def read_media(self, take: Take) -> bytes:
        return self.store.read_media(take)

    def media_path(self, take: Take) -> Path:
        return self.store.media_path(take)

    # Script and shots

    def script(self, scene: SceneState | None = None) -> Script:
        """The selected script of a scene (the current scene by default)."""
        scene = scene or self.current_scene
        take = self.script_take(scene)
        if take is None:
            raise StepError(f"{names().capital_scene} {self.scene_place(scene.number)} has no script yet")
        try:
            return self.read_script(take)
        except pydantic.ValidationError as error:
            raise StepError(f"Script of {self.scene_name(scene.number)} is invalid: {error}") from error

    def read_script(self, take: Take) -> Script:
        """A script take as a Script (read once per content), raising pydantic's ValidationError for one that isn't."""
        if take.content_hash not in self._scripts:
            self._scripts[take.content_hash] = Script.model_validate(take.content)
        return self._scripts[take.content_hash]

    def shots(self) -> list[Shot]:
        """The current scene's shots, or none while it has no usable script."""
        try:
            return self.script().shots
        except StepError:
            return []

    def shot(self, target: Target) -> Shot:
        for shot in self.script().shots:
            if shot.id == target.shot:
                return shot
        raise StepError(f"That shot isn't in {self.scene_name(target.scene_number)}'s script any more")

    def previous_summaries(self) -> list[tuple[int, str]]:
        """Summaries of the scenes before this one that have a usable script, each with its place among the project's
        scenes (from 1), which is how people number them; a scene's number says neither its place nor what's before
        it, since scenes are deleted and moved."""
        summaries = []
        for position, number in enumerate(self.store.scene_numbers(self.project.id), start=1):
            if number == self.current_scene.number:
                break
            scene = self.store.load_scene(self.project.id, number)
            try:
                summaries.append((position, self.script(scene).summary))
            except StepError:
                continue
        return summaries

    def script_take(self, scene: SceneState) -> Take | None:
        slot = scene.slots.get(Target.for_scene(scene.number).slot_key("script"))
        return slot.selected_take() if slot else None

    def voice_for(self, speaker: str | None, platform: str) -> str:
        """Voice ID for a speaker (None for the narrator) on a speech platform, or the platform's default voice."""
        if speaker is None:
            voice, who = self.project.narrator_voices.get(platform), "the narrator"
        else:
            character = self.project.character(speaker)
            if character is None:
                raise StepError(f"Unknown speaker {speaker!r}")
            voice, who = character.voices.get(platform), character.name
        voice = voice or self.catalog.platform(platform).default_voice
        if voice is None:
            raise StepError(f"Set a voice for {who} on {platform}; it has no default voice")
        return voice

    def _scene_for(self, target: Target) -> SceneState:
        if self.scene is None or self.scene.number != target.scene:
            raise StepError(f"{self.describe(target)} isn't in the loaded {names().scene}")
        return self.scene

    # Names, as people number scenes, shots and sound effects: by their places (see Pipeline.numbering), not by the
    # scene numbers and IDs their outputs are kept by, which keep gaps where something was deleted or written again;
    # and characters, locations and props by their names, not by the IDs made from them.
    # Messages for people use these; logs keep the numbers and IDs (Target.describe()).

    @cached_property
    def _scene_places(self) -> dict[int, int]:
        return {number: place for place, number in enumerate(self.store.scene_numbers(self.project.id), start=1)}

    def scene_place(self, number: int) -> int:
        """A scene's place among the project's scenes, from 1; one not saved yet comes after the rest."""
        places = self._scene_places
        return places.get(number, len(places) + 1)

    def scene_name(self, number: int) -> str:
        """Such as "scene 2", with what the project's workflow calls a scene."""
        return f"{names().scene} {self.scene_place(number)}"

    def shot_name(self, shot_id: str, scene: int | None = None) -> str:
        """Such as "Shot 3": a shot by its place in its scene's selected script (the current scene's by default), or
        "Removed shot" for one no longer in it."""
        for place, shot in enumerate(self._shots_of(scene), start=1):
            if shot.id == shot_id:
                return f"Shot {place}"
        return "Removed shot"

    def effect_name(self, effect_id: str, scene: int | None = None) -> str:
        """Such as "Effect 2": a sound effect by its place in its shot, or "Removed effect" for one no longer in the
        script."""
        for shot in self._shots_of(scene):
            for place, effect in enumerate(shot.sounds, start=1):
                if effect.id == effect_id:
                    return f"Effect {place}"
        return "Removed effect"

    def location_name(self, location: str) -> str:
        """What the bible calls a location, or its ID for one that's deleted."""
        entry = self.project.location(location)
        return location if entry is None else entry.name

    def describe(self, target: Target) -> str:
        """Where a target is, for people: such as "scene 2, Shot 3, Effect 1", "scene 2, The Lucky Dog" for a scene at
        one of its places, or "character Mara, image Side view" for an asset, by its name and its image's label; one
        deleted since is named as Target.describe() says, and so is a place, by its ID."""
        if target.is_asset:
            kind, asset_id = target.asset_ref
            entry = self.project.asset(kind, asset_id)
            image = None if entry is None or target.image is None else entry.extra_image(target.image)
            if entry is None or (target.image is not None and image is None):
                return target.describe()
            return f"{kind} {entry.name}" + ("" if image is None else f", image {image.label}")
        if target.scene is None:
            return target.describe()
        parts = [self.scene_name(target.scene)]
        if target.location is not None:
            parts.append(self.location_name(target.location))
        if target.shot is not None:
            parts.append(self.shot_name(target.shot, target.scene))
        if target.effect is not None:
            parts.append(self.effect_name(target.effect, target.scene))
        return ", ".join(parts)

    def _shots_of(self, number: int | None) -> list[Shot]:
        """The shots of a scene's selected script (the current scene's by default, loading another), or none without a
        usable script."""
        if number is None or (self.scene is not None and self.scene.number == number):
            scene = self.scene
        else:
            if number not in self._other_scenes:
                try:
                    self._other_scenes[number] = self.store.load_scene(self.project.id, number)
                except LookupError:
                    self._other_scenes[number] = None
            scene = self._other_scenes[number]
        if scene is None:
            return []
        try:
            return self.script(scene).shots
        except StepError:
            return []


def client_for(model: Model, seed: int | None = None, on_call: OnCall | None = None) -> LoggedClient:
    """A client for a model, giving every call the seed (for a model that takes one); every call is logged, and told
    to on_call."""
    return LoggedClient(BaseClient.get_client_class(model.platform, model.type)(model), seed, on_call)


_EMPTY_SLOT = Slot().model_dump()


def _hash_basis(plan: Plan) -> dict[str, Any]:
    basis: dict[str, Any] = {
        "prompt": plan.prompt if plan.hash_basis is None else plan.hash_basis,
        "params": plan.params,
        "skip": plan.skip_reason is not None,
        "files": {name: file.take.content_hash for name, file in plan.files.items()},
    }
    # Only a set seed (see StepContext.seed) is an input; leaving it out otherwise keeps the hashes of takes made
    # before seeds.
    if plan.seed is not None:
        basis["seed"] = plan.seed
    return basis


def _digest(basis: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(basis, sort_keys=True).encode()).hexdigest()


def _without(snapshot: dict[str, Any] | None, slot_key: str) -> dict[str, Any] | None:
    """A snapshot without one slot, whichever of the project's or the scene's slots holds it."""
    if snapshot is None:
        return None
    slots = "project_slots" if "project_slots" in snapshot else "slots"
    return {**snapshot, slots: {key: slot for key, slot in snapshot[slots].items() if key != slot_key}}


def _snapshot(state: Project | SceneState | None) -> dict[str, Any] | None:
    """State as saved, ignoring empty slots that reading status adds in memory, and the version."""
    if state is None:
        return None
    data = state.model_dump(exclude={"version"})
    slots = "project_slots" if isinstance(state, Project) else "slots"
    data[slots] = {key: slot for key, slot in data[slots].items() if slot != _EMPTY_SLOT}
    return data
