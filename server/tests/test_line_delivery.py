"""How a line is said (Shot.delivery): the model that speaks the line is told, and the captions never show it."""

import dataclasses
import json

import pytest
from conftest import kit_project, produce, script_dict, shot, states

from server.clients.payloads import SpokenLine, VideoSound
from server.clients.usage import Size
from server.clients.video_sound import describe_sound
from server.constants.ai_platforms import ModelType
from server.production.pipeline import STEPS_BY_NAME
from server.production.steps.script_step import EVERYTHING, _example
from server.production.target import Target

DELIVERY = "whispering, out of breath"


def script_said(delivery):
    return script_dict(shots=[
        shot("The hero looks up", characters=["hero"], location="town", line="I'm home.", speaker="hero",
             line_kind="dialogue", delivery=delivery),
    ])


def made(pipeline, kit, delivery, **project):
    project_id = kit_project(pipeline, "Said", **project)
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_said(delivery))
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene, marked=True)
    return project_id, scene


def say(pipeline, project_id, scene, delivery):
    script = pipeline.script(project_id, scene).model_copy(deep=True)
    script.shots[0].delivery = delivery
    pipeline.edit_script(project_id, scene, script)


def captions(pipeline, project_id, scene):
    return pipeline.take_file(project_id, scene, "subtitles").path.read_text()


def test_the_speech_model_is_told_and_the_captions_arent(pipeline, kit, kit_catalog):
    project_id, scene = made(pipeline, kit, DELIVERY)

    [request] = kit.calls_of(ModelType.SPEECH)
    assert (request.text, request.delivery) == ("I'm home.", DELIVERY)
    assert "I'm home." in captions(pipeline, project_id, scene)
    assert "whispering" not in captions(pipeline, project_id, scene)


def test_a_video_model_that_speaks_the_line_is_told_and_the_captions_arent(pipeline, kit, kit_catalog):
    project_id, scene = made(pipeline, kit, DELIVERY, workflow_choices={"lines": "video"})

    [request] = kit.calls_of(ModelType.VIDEO)
    assert [(line.text, line.delivery) for line in request.sound.lines] == [("I'm home.", DELIVERY)]
    assert "whispering" not in captions(pipeline, project_id, scene)


def test_changing_it_puts_the_voice_out_of_date_but_not_the_captions(pipeline, kit, kit_catalog):
    project_id, scene = made(pipeline, kit, "")
    say(pipeline, project_id, scene, DELIVERY)

    found = states(pipeline, project_id, scene)
    assert found["voice", "shot_01"] == "stale"
    assert found["video", "shot_01"] == "done"


def test_a_model_that_cant_be_told_keeps_its_takes(pipeline, kit, kit_catalog, monkeypatch):
    project_id, scene = made(pipeline, kit, "")
    say(pipeline, project_id, scene, DELIVERY)
    ctx = pipeline._context(project_id, scene)
    step, target = STEPS_BY_NAME["voice"], Target.for_shot(scene, "shot_01")
    told = ctx.plan(step, target)
    cant = dataclasses.replace(ctx.model(step), supports_delivery=False)
    monkeypatch.setattr(ctx, "model", lambda step: cant)

    assert told.params["delivery"] == DELIVERY
    assert "delivery" not in step.plan(ctx, target).params
    assert step.size(ctx, target) == Size(chars=len("I'm home."))


@pytest.mark.parametrize("delivery, said", [
    (DELIVERY, 'Mara says (whispering, out of breath): "Hi."'),
    ("", 'Mara says: "Hi."'),
])
def test_the_soundtrack_says_how_a_line_is_said(delivery, said):
    assert said in describe_sound(VideoSound(lines=(SpokenLine("Mara", "Hi.", delivery=delivery),)))


def test_scripts_are_asked_for_it_only_where_there_are_lines():
    assert "delivery" in _example(EVERYTHING)["shots"][0]
    assert "delivery" not in _example(dataclasses.replace(EVERYTHING, lines=False))["shots"][0]
