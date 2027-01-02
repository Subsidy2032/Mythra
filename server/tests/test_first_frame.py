"""A shot's first frame: its keyframe pictures it instead of what happens in the shot, which its video acts out."""

import json

import pytest
from conftest import produce, script_dict, shot, states

from server.constants.ai_platforms import ModelType
from server.production.models import Shot
from server.production.steps import video_step
from server.production.steps.shot_prompt import one_picture

OPENING = "Noa holds the bottle away from her mouth, the cap in her other hand"
ACTION = "Noa wipes her mouth and grins, then closes the cap"


def produced(pipeline, project_id, kit, *shots):
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots=list(shots)))
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene)
    return scene


def prompts(kit, model_type):
    return [request.prompt for request in kit.calls_of(model_type)]


def test_a_shot_has_no_first_frame_unless_given_one():
    assert Shot(visual="A shot").first_frame == ""
    assert Shot.model_validate({"visual": "A shot"}).first_frame == ""


def test_the_keyframe_pictures_the_first_frame_and_the_video_acts_out_the_shot(pipeline, project_id, kit):
    produced(pipeline, project_id, kit, shot(ACTION, first_frame=OPENING))

    [keyframe] = prompts(kit, ModelType.IMAGE)
    [video] = prompts(kit, ModelType.VIDEO)
    assert keyframe.splitlines()[0] == OPENING
    assert ACTION not in keyframe
    assert video.splitlines()[:2] == [ACTION, f"It opens on: {OPENING}"]


def test_a_shot_without_a_first_frame_keeps_its_prompts(pipeline, project_id, kit):
    produced(pipeline, project_id, kit, shot(ACTION))

    [keyframe] = prompts(kit, ModelType.IMAGE)
    [video] = prompts(kit, ModelType.VIDEO)
    # Both picture what happens, as before shots had first frames, so their takes stay current. The keyframe's also
    # asks for one picture, which its plan doesn't hash.
    assert keyframe == one_picture(video)
    assert keyframe.splitlines()[0] == ACTION
    assert "opens on" not in video


@pytest.mark.parametrize("starts_from_it", [True, False])
def test_only_a_video_not_sent_its_keyframe_is_told_what_its_characters_and_props_look_like(
    pipeline, project_id, kit, starts_from_it
):
    if not starts_from_it:
        pipeline.set_model(project_id, "video", "kit", "kit-video-basic")
    pipeline.add_prop(project_id, "Cart", "A dented steel cart")
    produced(pipeline, project_id, kit, shot(ACTION, characters=["hero"], props=["cart"]))

    [video] = prompts(kit, ModelType.VIDEO)
    hero = pipeline.load_project(project_id).character("hero")
    told = [line in video for line in (f"\n{hero.name}: {hero.description}", "\nCart: A dented steel cart")]
    assert told == [not starts_from_it, not starts_from_it]
    [keyframe] = [prompt for prompt in prompts(kit, ModelType.IMAGE) if prompt.startswith(ACTION)]
    assert "\nCart: A dented steel cart" in keyframe


def test_a_video_made_when_it_was_told_what_its_props_look_like_stays_current(
    pipeline, project_id, kit, monkeypatch
):
    pipeline.add_prop(project_id, "Cart", "A dented steel cart")
    describe = video_step.describe_video

    def told(*args, **said):
        return describe(*args, **said | {"described": True})

    with monkeypatch.context() as before:
        before.setattr(video_step, "describe_video", told)
        scene = produced(pipeline, project_id, kit, shot(ACTION, characters=["hero"], props=["cart"]))
    [video] = prompts(kit, ModelType.VIDEO)
    assert "\nCart: A dented steel cart" in video

    assert states(pipeline, project_id, scene)[("video", "shot_01")] == "done"


def test_changing_a_first_frame_remakes_that_shots_keyframe_and_video(pipeline, project_id, kit):
    scene = produced(pipeline, project_id, kit, shot(ACTION), shot("The tide comes in"))

    script = pipeline.script(project_id, scene).model_copy(deep=True)
    script.shots[0].first_frame = OPENING
    pipeline.edit_script(project_id, scene, script)

    current = states(pipeline, project_id, scene)
    assert current[("keyframe", "shot_01")] == "stale"
    assert current[("video", "shot_01")] == "stale"
    assert current[("keyframe", "shot_02")] == "done"
    assert current[("video", "shot_02")] == "done"


def test_the_script_is_asked_for_first_frames_and_few_actions_per_shot(pipeline, project_id, kit):
    scene = produced(pipeline, project_id, kit, shot(ACTION, first_frame=OPENING))

    # The kit records a text call's prompt itself.
    [prompt] = kit.calls_of(ModelType.TEXT)
    assert '"first_frame"' in prompt
    assert "Carry on from where the shot before ends" in prompt
    assert "about one action for every two or three seconds" in prompt
    # A place the first frame doesn't fill is drawn empty, so everyone seen is described and listed.
    assert "a place it doesn't fill is drawn empty" in prompt
    assert "Frame a detail shot (a speaker, a screen) tightly on its detail" in prompt
    assert pipeline.script(project_id, scene).shots[0].first_frame == OPENING
