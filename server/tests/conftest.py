"""Shared test helpers: a fake "kit" platform whose clients record their calls and return controllable outputs."""

import json
from typing import Any, Callable

import pytest

from server.clients.base_client import BaseClient
from server.clients.payloads import AudioOutput
from server.constants.ai_platforms import AIPlatform, Model, ModelType
from server.production.pipeline import STEPS, Pipeline
from server.production.store import ProjectStore


class KitPlatform(AIPlatform):
    NAME = "kit"

    TEXT = Model("kit-text", ModelType.TEXT)
    IMAGE = Model("kit-image", ModelType.IMAGE)
    VIDEO = Model("kit-video", ModelType.VIDEO, max_reference_images=2, supports_first_frame=True, clip_seconds=(4, 8))
    VIDEO_BASIC = Model("kit-video-basic", ModelType.VIDEO, clip_seconds=(10,))
    VIDEO_UNKNOWN = Model("kit-video-unknown", ModelType.VIDEO)
    SPEECH = Model("kit-speech", ModelType.SPEECH)
    MUSIC = Model("kit-music", ModelType.MUSIC)
    LIPSYNC = Model("kit-lipsync", ModelType.LIPSYNC)


def shot(visual="A shot", *, characters=(), location=None, line="", speaker=None, line_kind="narration", **extra):
    return {
        "visual": visual,
        "characters": list(characters),
        "location": location,
        "line": line,
        "speaker": speaker,
        "line_kind": line_kind,
        **extra,
    }


def script_dict(shots=None, *, summary="The hero arrives in town.", music_needed=False, new_characters=None,
                new_locations=None):
    return {
        "summary": summary,
        "music": {"needed": music_needed, "description": "Soft strings" if music_needed else ""},
        "new_characters": new_characters if new_characters is not None else [
            {"id": "hero", "name": "Hero", "description": "A tired traveller"},
        ],
        "new_locations": new_locations if new_locations is not None else [
            {"id": "town", "name": "Town", "description": "A dusty town square"},
        ],
        "shots": shots if shots is not None else [
            shot("The town at dawn", location="town", line="Nobody expected him back.", line_kind="narration"),
            shot("The hero looks up", characters=["hero"], location="town", line="I'm home.", speaker="hero",
                 line_kind="dialogue"),
        ],
    }


DEFAULT_OUTPUTS: dict[ModelType, Callable[[Any], Any]] = {
    ModelType.TEXT: lambda prompt: json.dumps(script_dict()),
    ModelType.IMAGE: lambda request: f"image: {request.prompt[:20]}".encode(),
    ModelType.VIDEO: lambda request: f"video: {request.duration_seconds}s".encode(),
    ModelType.SPEECH: lambda request: AudioOutput(f"speech: {request.text}".encode(), 3.0),
    ModelType.MUSIC: lambda request: f"music: {request.duration_seconds}s".encode(),
    ModelType.LIPSYNC: lambda request: b"lipsync: " + request.video,
}


class Kit:
    """Records every kit client call; tests set handlers to control a model type's output."""

    def __init__(self) -> None:
        self.calls: list[tuple[ModelType, Any]] = []
        self.handlers: dict[ModelType, Callable[[Any], Any]] = {}

    def calls_of(self, model_type: ModelType) -> list[Any]:
        return [request for called_type, request in self.calls if called_type is model_type]

    def reset(self) -> None:
        self.calls.clear()
        self.handlers.clear()


KIT = Kit()


class KitClient(BaseClient[Any, Any], platform=KitPlatform):
    def generate(self, input_data: Any) -> Any:
        KIT.calls.append((self.model_type, input_data))
        return KIT.handlers.get(self.model_type, DEFAULT_OUTPUTS[self.model_type])(input_data)


class KitTextClient(KitClient, model_type=ModelType.TEXT):
    pass


class KitImageClient(KitClient, model_type=ModelType.IMAGE):
    pass


class KitVideoClient(KitClient, model_type=ModelType.VIDEO):
    pass


class KitSpeechClient(KitClient, model_type=ModelType.SPEECH):
    pass


class KitMusicClient(KitClient, model_type=ModelType.MUSIC):
    pass


class KitLipSyncClient(KitClient, model_type=ModelType.LIPSYNC):
    pass


@pytest.fixture
def kit():
    KIT.reset()
    yield KIT
    KIT.reset()


@pytest.fixture
def pipeline(tmp_path):
    return Pipeline(ProjectStore(tmp_path))


@pytest.fixture
def project_id(pipeline, kit):
    """A project whose every step uses the kit platform."""
    project = pipeline.create_project("Test Movie", "A traveller returns home.", style="Muted film look")
    for step in STEPS:
        model = next(iter(KitPlatform.models(step.MODEL_TYPE).values()))
        pipeline.set_model(project.id, step.NAME, KitPlatform.NAME, model.id)
    return project.id


def states(pipeline, project_id, scene, step_name=None):
    """Slot states of a scene, keyed by (step, shot or None)."""
    return {
        (status.step, status.target.shot or status.target.asset_id): status.state
        for status in pipeline.status(project_id, scene)
        if step_name is None or status.step == step_name
    }
