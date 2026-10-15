"""What a step can see while planning and producing: the project, the current scene and their saved takes."""

import hashlib
import json
from pathlib import Path

import pydantic

from server.clients.base_client import BaseClient
from server.constants.ai_platforms import AIPlatform, Mock, Model, ModelType
from server.production.models import Project, SceneState, Script, Shot, Slot, Take
from server.production.steps.base_step import Plan, Step, StepError
from server.production.store import ProjectStore
from server.production.target import Target

# Used when a character, or the narrator, has no voice set for the speech platform.
DEFAULT_VOICE = "default"


class StepContext:
    def __init__(self, store: ProjectStore, project: Project, scene: SceneState | None = None) -> None:
        self.store = store
        self.project = project
        self.scene = scene
        self._scripts: dict[Path, tuple[str, Script]] = {}

    # Models

    def model(self, step: Step) -> tuple[type[AIPlatform], Model]:
        """The platform and model chosen for a step, defaulting to the Mock model of the step's type."""
        choice = self.project.model_choices.get(step.NAME)
        if choice is None:
            return Mock, default_mock_model(step.MODEL_TYPE)
        platform = AIPlatform.by_name(choice.platform)
        return platform, platform.model_by_id(choice.model_id)

    def client(self, step: Step) -> BaseClient:
        platform, model = self.model(step)
        return BaseClient.get_client_class(platform, model.type)(model)

    def plan_hash(self, step: Step, plan: Plan) -> str:
        platform, model = self.model(step)
        basis = {
            "model": f"{platform.NAME}/{model.id}",
            "prompt": plan.prompt if plan.hash_basis is None else plan.hash_basis,
            "params": plan.params,
            "skip": plan.skip_reason is not None,
            "files": {name: self.store.file_hash(path) for name, path in plan.files.items()},
        }
        return hashlib.sha256(json.dumps(basis, sort_keys=True).encode()).hexdigest()

    # Slots and takes

    def slot(self, step_name: str, target: Target) -> Slot:
        slots = self.project.asset_slots if target.is_asset else self._scene_for(target).slots
        return slots.setdefault(target.slot_key(step_name), Slot())

    def take_path(self, step_name: str, target: Target, take: Take) -> Path:
        return self.store.take_path(self.project.id, step_name, target, take)

    def selected_take(self, step_name: str, target: Target) -> Take | None:
        return self.slot(step_name, target).selected_take()

    def selected_path(self, step_name: str, target: Target) -> Path:
        """Path of the selected take, raising StepError if there's none."""
        take = self.selected_take(step_name, target)
        if take is None:
            raise StepError(f"No {step_name} selected for {target.describe()}")
        return self.take_path(step_name, target, take)

    # Script and shots

    def script(self, scene: SceneState | None = None) -> Script:
        """The selected script of a scene (the current scene by default)."""
        scene = scene or self.scene
        take = self.script_take(scene)
        if take is None:
            raise StepError(f"Scene {scene.number} has no script yet")
        path = self.take_path("script", Target.for_scene(scene.number), take)
        digest = self.store.file_hash(path)
        cached = self._scripts.get(path)
        if cached and cached[0] == digest:
            return cached[1]
        try:
            script = Script.model_validate_json(path.read_text())
        except pydantic.ValidationError as error:
            raise StepError(f"Script of scene {scene.number} is invalid: {error}") from error
        self._scripts[path] = (digest, script)
        return script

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
        raise StepError(f"Scene {target.scene} has no shot {target.shot}")

    def previous_summaries(self) -> list[tuple[int, str]]:
        """Summaries of earlier scenes that have a usable script."""
        summaries = []
        for number in self.store.scene_numbers(self.project.id):
            if number >= self.scene.number:
                break
            scene = self.store.load_scene(self.project.id, number)
            try:
                summaries.append((number, self.script(scene).summary))
            except StepError:
                continue
        return summaries

    def script_take(self, scene: SceneState) -> Take | None:
        slot = scene.slots.get(Target.for_scene(scene.number).slot_key("script"))
        return slot.selected_take() if slot else None

    def voice_for(self, speaker: str | None, platform: type[AIPlatform]) -> str:
        if speaker is None:
            return self.project.narrator_voices.get(platform.NAME, DEFAULT_VOICE)
        character = self.project.character(speaker)
        if character is None:
            raise StepError(f"Unknown speaker {speaker!r}")
        return character.voices.get(platform.NAME, DEFAULT_VOICE)

    def _scene_for(self, target: Target) -> SceneState:
        if self.scene is None or self.scene.number != target.scene:
            raise StepError(f"{target.describe()} isn't in the loaded scene")
        return self.scene


def default_mock_model(model_type: ModelType) -> Model:
    return next(iter(Mock.models(model_type).values()))
