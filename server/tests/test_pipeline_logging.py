import json
import logging

import pytest
from conftest import script_dict, shot

from server.clients.logged_client import PROMPT_PREVIEW_CHARS
from server.constants.ai_platforms import ModelType
from server.logs import ROOT_LOGGER
from server.production.pipeline import StepFailedError
from server.production.store import ConcurrentEditError


@pytest.fixture
def logged(caplog):
    caplog.set_level(logging.INFO, logger=ROOT_LOGGER)
    return caplog


def records(caplog, message):
    return [record for record in caplog.records if record.getMessage() == message]


def scene_with_script(pipeline, project_id):
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    return scene


def test_model_calls_are_logged_with_what_was_being_made(pipeline, project_id, kit, logged):
    scene = scene_with_script(pipeline, project_id)
    pipeline.run(project_id, scene, "voice")

    calls = [r.fields for r in records(logged, "model call finished") if r.fields.get("step") == "voice"]
    assert sorted(call["target"] for call in calls) == ["scene 1 shot_01", "scene 1 shot_02"]
    for call in calls:
        assert (call["project"], call["scene"], call["model"]) == (project_id, scene, "kit/kit-speech")
        assert call["seconds"] >= 0 and call["prompt_chars"] > 0
    assert records(logged, "model call prompt") == []


def test_prompts_are_logged_shortened_only_at_debug(pipeline, project_id, kit, caplog):
    caplog.set_level(logging.DEBUG, logger=ROOT_LOGGER)
    scene_with_script(pipeline, project_id)

    [record] = records(caplog, "model call prompt")
    prompt = record.fields["prompt"]
    assert record.fields["step"] == "script"
    assert len(prompt) == PROMPT_PREVIEW_CHARS + 1 and prompt.endswith("…")


def test_step_runs_are_logged(pipeline, project_id, kit, logged):
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots=[shot(), shot(line="Hello")]))
    scene = scene_with_script(pipeline, project_id)
    pipeline.run(project_id, scene, "voice")

    # shot_01 has no line, so it isn't needed and doesn't run.
    voice = [r for r in logged.records if r.fields.get("step") == "voice" if r.name.endswith("pipeline")]
    assert [(r.getMessage(), r.fields["target"]) for r in voice] == [
        ("step started", "scene 1 shot_02"),
        ("step finished", "scene 1 shot_02"),
    ]
    assert voice[1].fields["take"] == 1


def test_a_take_no_longer_needed_is_cleared_and_logged(pipeline, project_id, kit, logged):
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots=[shot(line="Hi"), shot(line="Hello")]))
    scene = scene_with_script(pipeline, project_id)
    pipeline.run(project_id, scene, "voice")
    script = pipeline.script(project_id, scene)
    script.shots[0].line = ""
    pipeline.edit_script(project_id, scene, script)

    pipeline.run(project_id, scene, "voice")

    [skipped] = records(logged, "step skipped")
    assert (skipped.fields["target"], skipped.fields["reason"]) == ("scene 1 shot_01", "The shot has no spoken line")


def test_provider_failure_logs_the_call_and_the_step_with_a_traceback(pipeline, project_id, kit, logged):
    scene = scene_with_script(pipeline, project_id)

    def refuse(request):
        raise RuntimeError("provider refused")

    kit.handlers[ModelType.SPEECH] = refuse
    with pytest.raises(StepFailedError):
        pipeline.run(project_id, scene, "voice")

    [call] = records(logged, "model call failed")
    assert (call.levelno, call.fields["error"]) == (logging.WARNING, "RuntimeError: provider refused")
    [step] = records(logged, "step failed")
    assert step.levelno == logging.ERROR and step.exc_info is not None


def test_expected_step_problem_is_a_warning_without_a_traceback(pipeline, project_id, kit, logged):
    pipeline.set_model(project_id, "voice", "kit-quiet", "kit-quiet-speech")
    scene = scene_with_script(pipeline, project_id)

    with pytest.raises(StepFailedError):
        pipeline.run(project_id, scene, "voice")

    [step] = records(logged, "step failed")
    assert step.levelno == logging.WARNING and not step.exc_info
    assert "Set a voice" in step.fields["error"]
    assert records(logged, "model call failed") == []


def test_edits_and_choices_are_logged(pipeline, project_id, kit, logged):
    scene = scene_with_script(pipeline, project_id)
    pipeline.edit_script(project_id, scene, pipeline.script(project_id, scene))
    pipeline.select_take(project_id, scene, "script", 1)
    pipeline.set_model(project_id, "voice", "kit", "kit-speech")

    [edited] = records(logged, "script edited")
    assert (edited.fields["project"], edited.fields["scene"], edited.fields["take"]) == (project_id, scene, 2)
    [selected] = records(logged, "take selected")
    assert (selected.fields["step"], selected.fields["take"]) == ("script", 1)
    assert records(logged, "model chosen")[-1].fields["model"] == "kit/kit-speech"


def test_save_conflicts_are_logged(pipeline, project_id, store, logged):
    first, second = store.load_project(project_id), store.load_project(project_id)
    store.save_project(first)
    with pytest.raises(ConcurrentEditError):
        store.save_project(second)

    [conflict] = records(logged, "save conflict")
    assert conflict.levelno == logging.WARNING and conflict.fields["project"] == project_id
