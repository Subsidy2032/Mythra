"""Changing a take of an image by describing the change (Pipeline.change_take), and what another take of an output
puts out of date (Pipeline.dependents)."""

import json

import pytest
from conftest import KIT_PLATFORM, run_all_marking_speakers, script_dict, states

from server.clients.errors import ProviderError
from server.constants.ai_platforms import Model, ModelType
from server.production import pipeline as pipeline_module
from server.production.models import TakeInput
from server.production.pipeline import StepFailedError

SEED = 4242


@pytest.fixture(autouse=True)
def fixed_seed(monkeypatch):
    """Every new seed is SEED, so a test can say which seed a take got."""
    monkeypatch.setattr(pipeline_module, "_new_seed", lambda: SEED)


@pytest.fixture
def produced(pipeline, project_id):
    """Scene 1, made whole with the default script: the town, then the hero saying a line."""
    scene = pipeline.new_scene(project_id)
    run_all_marking_speakers(pipeline, project_id, scene)
    return scene


def change(pipeline, project_id, scene, step, take, words, **target):
    """Change a take of a scene's output, as a change job does."""
    action = pipeline.change_action(project_id, scene, step, take, **target)
    pipeline.change_take(project_id, scene, action, take=take, change=words)


def change_asset(pipeline, project_id, kind, asset_id, take, words, image=None):
    action = pipeline.asset_change_action(project_id, kind, asset_id, take, image=image)
    pipeline.change_take(project_id, None, action, take=take, change=words)


def scene_with_hero(pipeline, project_id, kit) -> int:
    """A scene whose script is the default one, with the hero and the town already in the bible."""
    script = script_dict(new_characters=[], new_locations=[])
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    scene = pipeline.new_scene(project_id)
    run_all_marking_speakers(pipeline, project_id, scene)
    return scene


# Changing a take


def test_a_keyframe_take_is_changed_by_its_model_from_that_take(pipeline, project_id, kit, produced):
    original = pipeline.read_take(project_id, produced, "keyframe", shot="shot_02")
    kit.calls.clear()
    kit.seeds.clear()

    change(pipeline, project_id, produced, "keyframe", 1, "  Remove the water ", shot="shot_02")

    [request] = kit.calls_of(ModelType.IMAGE)
    assert request.prompt == "Remove the water\n\nKeep everything else in the image as it is."
    assert (request.reference_images, request.aspect_ratio) == ((original,), "16:9")
    assert kit.seeds == [(ModelType.IMAGE, SEED)]
    slot = pipeline.slot(project_id, produced, "keyframe", shot="shot_02")
    new = slot.takes[-1]
    assert (slot.selected, new.number, new.source, new.seed, new.model) == (2, 2, "changed", SEED, "kit/kit-image")
    assert (new.prompt, new.inputs) == (request.prompt, [TakeInput(output="keyframe/shot_02", take=1)])
    assert pipeline.read_take(project_id, produced, "keyframe", shot="shot_02") != original
    # The take it came from is as it was.
    assert pipeline.read_take(project_id, produced, "keyframe", shot="shot_02", take=1) == original


def test_a_changed_take_is_in_use_and_done_until_what_it_is_made_from_changes(pipeline, project_id, produced):
    change(pipeline, project_id, produced, "keyframe", 1, "Remove the water", shot="shot_02")

    shot = {key: state for key, state in states(pipeline, project_id, produced).items() if key[1] == "shot_02"}
    assert (shot[("keyframe", "shot_02")], shot[("video", "shot_02")]) == ("done", "stale")
    lipsync = next(status for status in pipeline.status(project_id, produced)
                   if (status.step, status.target.shot) == ("lipsync", "shot_02"))
    assert "mark it again" in lipsync.needs

    # Choosing the take it came from again puts the video back as it was.
    pipeline.select_take(project_id, produced, "keyframe", 1, shot="shot_02")
    assert states(pipeline, project_id, produced)[("video", "shot_02")] == "done"
    pipeline.select_take(project_id, produced, "keyframe", 2, shot="shot_02")

    # Like an uploaded take, it goes stale once what the step is made from changes.
    pipeline.upload_asset(project_id, "character", "hero", b"\x89PNG another hero")
    assert states(pipeline, project_id, produced)[("keyframe", "shot_02")] == "stale"


def test_any_take_can_be_changed_and_a_changed_take_changed_again(pipeline, project_id, kit, produced):
    pipeline.redo(project_id, produced, "keyframe", "shot_01")
    first = pipeline.read_take(project_id, produced, "keyframe", shot="shot_01", take=1)
    kit.calls.clear()

    change(pipeline, project_id, produced, "keyframe", 1, "Make it dusk", shot="shot_01")
    change(pipeline, project_id, produced, "keyframe", 3, "Add a crow", shot="shot_01")

    changed_from_first, changed_again = kit.calls_of(ModelType.IMAGE)
    assert changed_from_first.reference_images == (first,)
    assert changed_again.reference_images == (pipeline.read_take(project_id, produced, "keyframe", shot="shot_01",
                                                                 take=3),)
    takes = pipeline.slot(project_id, produced, "keyframe", shot="shot_01").takes
    assert [(take.source, take.inputs and take.inputs[0].take) for take in takes[2:]] == [
        ("changed", 1), ("changed", 3),
    ]


def test_reference_images_main_and_extra_are_changed_too(pipeline, project_id, kit):
    pipeline.add_character(project_id, "Hero", "A tired traveller")
    pipeline.add_extra_image(project_id, "character", "hero", "Side view")
    pipeline.generate_asset(project_id, "character", "hero")
    pipeline.upload_asset(project_id, "character", "hero", b"\x89PNG side", image="side_view")
    kit.calls.clear()

    change_asset(pipeline, project_id, "character", "hero", 1, "Give him a hat")
    change_asset(pipeline, project_id, "character", "hero", 1, "Give him a hat", image="side_view")

    main, side = kit.calls_of(ModelType.IMAGE)
    assert main.aspect_ratio == side.aspect_ratio == "1:1"
    assert side.reference_images == (b"\x89PNG side",)
    main_slot = pipeline.asset_slot(project_id, "character", "hero")
    assert main_slot.takes[-1].inputs == [TakeInput(output="reference_image/character/hero", take=1)]
    side_slot = pipeline.asset_slot(project_id, "character", "hero", image="side_view")
    assert [take.source for take in side_slot.takes] == ["uploaded", "changed"]
    assert side_slot.takes[-1].inputs == [TakeInput(output="reference_image/character/hero/side_view", take=1)]
    assert pipeline.asset_status(project_id, "character", "hero", image="side_view").state == "done"


def test_a_must_match_props_image_can_be_changed(pipeline, project_id, kit):
    pipeline.add_prop(project_id, "Bottle", "A green glass bottle", must_match=True)
    pipeline.upload_asset(project_id, "prop", "bottle", b"\x89PNG bottle")

    change_asset(pipeline, project_id, "prop", "bottle", 1, "Remove the reflection")

    assert [take.source for take in pipeline.asset_slot(project_id, "prop", "bottle").takes] == ["uploaded", "changed"]
    assert pipeline.asset_status(project_id, "prop", "bottle").state == "done"


def test_only_images_are_changed(pipeline, project_id, produced):
    with pytest.raises(ValueError, match="Only images can be changed by describing the change, not a voice take"):
        pipeline.change_action(project_id, produced, "voice", 1, shot="shot_02")


def test_a_take_the_output_doesnt_have_cant_be_changed(pipeline, project_id, produced):
    with pytest.raises(LookupError, match="keyframe for scene 1 shot_02 has no take 7"):
        pipeline.change_action(project_id, produced, "keyframe", 7, shot="shot_02")


def test_a_model_that_takes_no_reference_image_cant_change_one(pipeline, project_id, store, produced):
    store.add_model(Model(KIT_PLATFORM, "kit-image-plain", ModelType.IMAGE, aspect_ratios=("16:9", "1:1")))
    pipeline.set_model(project_id, "keyframe", KIT_PLATFORM, "kit-image-plain")

    with pytest.raises(ValueError, match="kit/kit-image-plain can't take an image to change"):
        pipeline.change_action(project_id, produced, "keyframe", 1, shot="shot_02")


def test_a_change_needs_words(pipeline, project_id, produced):
    action = pipeline.change_action(project_id, produced, "keyframe", 1, shot="shot_02")
    with pytest.raises(ValueError, match="Describe the change"):
        pipeline.change_take(project_id, produced, action, take=1, change="   ")


def test_a_failed_change_leaves_the_output_as_it_was(pipeline, project_id, kit, produced):
    def refuse(request):
        raise ProviderError("busy", "HTTP 503: Service Unavailable")

    kit.handlers[ModelType.IMAGE] = refuse

    with pytest.raises(StepFailedError, match="shot_02 failed: The model's provider is busy or can't be reached"):
        change(pipeline, project_id, produced, "keyframe", 1, "Remove the water", shot="shot_02")

    slot = pipeline.slot(project_id, produced, "keyframe", shot="shot_02")
    assert (len(slot.takes), slot.selected, slot.error) == (1, 1, None)
    assert states(pipeline, project_id, produced)[("keyframe", "shot_02")] == "done"


# What another take puts out of date


def test_a_reference_images_dependents_are_in_every_scene_that_uses_it(pipeline, project_id, kit):
    pipeline.add_character(project_id, "Hero", "A tired traveller")
    pipeline.add_location(project_id, "Town", "A dusty town square")
    first, second = scene_with_hero(pipeline, project_id, kit), scene_with_hero(pipeline, project_id, kit)

    dependents = pipeline.asset_dependents(project_id, "character", "hero")

    # Only the second shot shows the hero; its lip sync is marked on the keyframe, and the scene is made from all. The
    # subtitles are timed by the voice, so they stay.
    per_scene = [("keyframe", "shot_02"), ("video", "shot_02"), ("lipsync", "shot_02"), ("assembly", None)]
    assert [(action.target.scene, action.step, action.target.shot) for action in dependents] == [
        (scene, step, shot) for scene in (first, second) for step, shot in per_scene
    ]


def test_a_keyframes_dependents_include_lip_sync_marked_on_it(pipeline, project_id, produced):
    dependents = pipeline.dependents(project_id, produced, "keyframe", shot="shot_02")

    assert [(action.step, action.target.shot) for action in dependents] == [
        ("video", "shot_02"), ("lipsync", "shot_02"), ("assembly", None),
    ]


def test_dependents_without_a_take_are_left_out(pipeline, project_id):
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    pipeline.run(project_id, scene, "reference_image")
    pipeline.run(project_id, scene, "voice")
    pipeline.run(project_id, scene, "keyframe")

    assert pipeline.dependents(project_id, scene, "keyframe", shot="shot_02") == []
    assert [(action.step, action.target.shot) for action in pipeline.asset_dependents(project_id, "character", "hero")
            ] == [("keyframe", "shot_02")]


# Jobs


def test_a_change_job_makes_a_changed_take_of_a_done_output(pipeline, queue, worker, project_id, produced):
    action = pipeline.change_action(project_id, produced, "keyframe", 1, shot="shot_02")
    job = queue.enqueue_change(project_id, action, 1, " Remove the water ")
    assert (job.kind, job.scene, job.step, job.shot, job.take, job.change) == (
        "change_take", produced, "keyframe", "shot_02", 1, "Remove the water",
    )
    assert job.covers(action, needs_work=False)
    assert not job.covers(pipeline.change_action(project_id, produced, "keyframe", 1, shot="shot_01"), False)

    finished = worker.run_once()

    assert (finished.status, finished.error) == ("succeeded", None)
    assert finished.progress == [{"step": "keyframe", "scene": produced, "shot": "shot_02"}]
    assert pipeline.slot(project_id, produced, "keyframe", shot="shot_02").takes[-1].source == "changed"


def test_a_change_job_doesnt_wait_for_what_isnt_done(pipeline, queue, worker, project_id, produced):
    # A new description makes the hero's reference image stale, which would stop a run of the keyframe.
    pipeline.update_character(project_id, "hero", description="A hero in a hat")
    action = pipeline.change_action(project_id, produced, "keyframe", 1, shot="shot_02")
    queue.enqueue_change(project_id, action, 1, "Add a hat")

    finished = worker.run_once()

    assert (finished.status, finished.error) == ("succeeded", None)
    assert pipeline.slot(project_id, produced, "keyframe", shot="shot_02").selected == 2


def test_a_change_job_of_a_reference_image(pipeline, queue, worker, project_id):
    pipeline.add_character(project_id, "Hero", "A tired traveller")
    pipeline.add_extra_image(project_id, "character", "hero", "Side view")
    pipeline.upload_asset(project_id, "character", "hero", b"\x89PNG side", image="side_view")
    action = pipeline.asset_change_action(project_id, "character", "hero", 1, image="side_view")
    job = queue.enqueue_change(project_id, action, 1, "Give him a hat")
    assert (job.scene, job.asset_kind, job.asset_id, job.asset_image) == (None, "character", "hero", "side_view")

    assert worker.run_once().status == "succeeded"
    assert pipeline.asset_slot(project_id, "character", "hero", image="side_view").selected == 2


def test_a_change_job_fails_when_its_take_is_gone(pipeline, queue, worker, project_id):
    pipeline.add_character(project_id, "Hero", "A tired traveller")
    pipeline.add_extra_image(project_id, "character", "hero", "Side view")
    pipeline.upload_asset(project_id, "character", "hero", b"\x89PNG side", image="side_view")
    action = pipeline.asset_change_action(project_id, "character", "hero", 1, image="side_view")
    queue.enqueue_change(project_id, action, 1, "Give him a hat")
    pipeline.delete_extra_image(project_id, "character", "hero", "side_view")

    finished = worker.run_once()

    assert (finished.status, finished.error) == ("failed", "Hero has no image 'side_view'")
