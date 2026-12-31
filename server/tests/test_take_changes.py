"""Changing a take of an image or a video by describing the change (Pipeline.change_take), with takes of other images
as references, and what another take of an output puts out of date (Pipeline.dependents)."""

import json

import pytest
from conftest import KIT_PLATFORM, frame_size, kit_mp3, kit_png, produce, script_dict, states

from server.clients.errors import ProviderError
from server.clients.mock_client.mock_mp4 import mp4, panning
from server.clients.payloads import AudioOutput
from server.clients.video_files import video_length
from server.constants.ai_platforms import Model, ModelType
from server.production import pipeline as pipeline_module
from server.production.models import MusicCue, TakeInput
from server.production.pipeline import StepFailedError
from server.production.target import Action, Target

SEED = 4242


@pytest.fixture(autouse=True)
def fixed_seed(monkeypatch):
    """Every new seed is SEED, so a test can say which seed a take got."""
    monkeypatch.setattr(pipeline_module, "_new_seed", lambda: SEED)


@pytest.fixture
def produced(pipeline, project_id):
    """Scene 1, made whole with the default script: the town, then the hero saying a line."""
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene, marked=True)
    return scene


def change(pipeline, project_id, scene, step, take, words, references=(), **target):
    """Change a take of a scene's output, as a change job does; references as (slot key, take)."""
    references = [TakeInput(output=output, take=number) for output, number in references]
    action = pipeline.change_action(project_id, scene, step, take, references=references, **target)
    pipeline.change_take(project_id, scene, action, take=take, change=words, references=references)


def change_asset(pipeline, project_id, kind, asset_id, take, words, image=None, references=()):
    references = [TakeInput(output=output, take=number) for output, number in references]
    action = pipeline.asset_change_action(project_id, kind, asset_id, take, image=image, references=references)
    pipeline.change_take(project_id, None, action, take=take, change=words, references=references)


def scene_with_hero(pipeline, project_id, kit) -> int:
    """A scene whose script is the default one, with the hero and the town already in the bible."""
    script = script_dict(new_characters=[], new_locations=[])
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene, marked=True)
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
    pipeline.upload_asset(project_id, "character", "hero", kit_png("another hero"))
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
    pipeline.upload_asset(project_id, "character", "hero", kit_png("side"), image="side_view")
    kit.calls.clear()

    change_asset(pipeline, project_id, "character", "hero", 1, "Give him a hat")
    change_asset(pipeline, project_id, "character", "hero", 1, "Give him a hat", image="side_view")

    main, side = kit.calls_of(ModelType.IMAGE)
    assert main.aspect_ratio == side.aspect_ratio == "1:1"
    assert side.reference_images == (kit_png("side"),)
    main_slot = pipeline.asset_slot(project_id, "character", "hero")
    assert main_slot.takes[-1].inputs == [TakeInput(output="reference_image/character/hero", take=1)]
    side_slot = pipeline.asset_slot(project_id, "character", "hero", image="side_view")
    assert [take.source for take in side_slot.takes] == ["uploaded", "changed"]
    assert side_slot.takes[-1].inputs == [TakeInput(output="reference_image/character/hero/side_view", take=1)]
    assert pipeline.asset_status(project_id, "character", "hero", image="side_view").state == "done"


def test_a_must_match_props_image_can_be_changed(pipeline, project_id, kit):
    pipeline.add_prop(project_id, "Bottle", "A green glass bottle", must_match=True)
    pipeline.upload_asset(project_id, "prop", "bottle", kit_png("bottle"))

    change_asset(pipeline, project_id, "prop", "bottle", 1, "Remove the reflection")

    assert [take.source for take in pipeline.asset_slot(project_id, "prop", "bottle").takes] == ["uploaded", "changed"]
    assert pipeline.asset_status(project_id, "prop", "bottle").state == "done"


def test_only_images_and_videos_are_changed(pipeline, project_id, produced):
    with pytest.raises(ValueError, match="Only images and videos can be changed by describing the change, not a voice"):
        pipeline.change_action(project_id, produced, "voice", 1, shot="shot_02")


def test_a_take_the_output_doesnt_have_cant_be_changed(pipeline, project_id, produced):
    with pytest.raises(LookupError, match="keyframe for scene 1, Shot 2 has no take 7"):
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

    with pytest.raises(StepFailedError) as failed:
        change(pipeline, project_id, produced, "keyframe", 1, "Remove the water", shot="shot_02")

    # The error says the output and why apart too, for a job's failure in parts.
    reason = "The model's provider is busy or can't be reached right now. Try again in a few minutes."
    assert str(failed.value) == f"Changing take 1 of the keyframe for scene 1, Shot 2 failed: {reason}"
    assert (failed.value.output, failed.value.reason) == (
        Action("keyframe", Target.for_shot(produced, "shot_02")), reason,
    )
    slot = pipeline.slot(project_id, produced, "keyframe", shot="shot_02")
    assert (len(slot.takes), slot.selected, slot.error) == (1, 1, None)
    assert states(pipeline, project_id, produced)[("keyframe", "shot_02")] == "done"


# References sent with a change


def test_references_are_sent_after_the_take_named_in_the_words_and_recorded(pipeline, project_id, kit, produced):
    hero = pipeline.asset_take_path(project_id, "character", "hero").read_bytes()
    first_keyframe = pipeline.read_take(project_id, produced, "keyframe", shot="shot_01")
    kit.calls.clear()

    change(pipeline, project_id, produced, "keyframe", 1, "Give him the hat", shot="shot_02",
           references=[("reference_image/character/hero", 1), ("keyframe/shot_01", 1)])

    [request] = kit.calls_of(ModelType.IMAGE)
    assert request.prompt == (
        "Give him the hat\n\nThe first image is the one to change. The others are references for the change: "
        "image 2 is Hero, image 3 is the keyframe of shot 1.\n\nKeep everything else in the image as it is."
    )
    source = pipeline.read_take(project_id, produced, "keyframe", shot="shot_02", take=1)
    assert request.reference_images == (source, hero, first_keyframe)
    assert pipeline.slot(project_id, produced, "keyframe", shot="shot_02").takes[-1].inputs == [
        TakeInput(output="keyframe/shot_02", take=1),
        TakeInput(output="reference_image/character/hero", take=1),
        TakeInput(output="keyframe/shot_01", take=1),
    ]


def test_an_extra_reference_image_is_named_by_its_label(pipeline, project_id, kit):
    pipeline.add_character(project_id, "Hero", "A tired traveller")
    pipeline.add_extra_image(project_id, "character", "hero", "Side view")
    pipeline.upload_asset(project_id, "character", "hero", kit_png("main"))
    pipeline.upload_asset(project_id, "character", "hero", kit_png("side"), image="side_view")
    kit.calls.clear()

    change_asset(pipeline, project_id, "character", "hero", 1, "Turn him to the side",
                 references=[("reference_image/character/hero/side_view", 1)])

    [request] = kit.calls_of(ModelType.IMAGE)
    assert "image 2 is Hero, Side view." in request.prompt
    assert request.reference_images == (kit_png("main"), kit_png("side"))


@pytest.mark.parametrize(("references", "message"), [
    ([("voice/shot_02", 1)], "Only images can be sent as references"),
    ([("reference_image/character/nobody", 1)], "No character 'nobody' in the bible"),
    ([("keyframe/shot_09", 1)], "No keyframe 'keyframe/shot_09' in scene 1"),
    ([("keyframe/shot_02", 1)], "The take being changed is sent already"),
    ([("keyframe/shot_01", 1), ("keyframe/shot_01", 1)], "Take 1 of keyframe/shot_01 is chosen twice"),
    ([("reference_image/character/hero", 1), ("reference_image/location/town", 1), ("keyframe/shot_01", 1),
      ("keyframe/shot_01", 2)], "kit/kit-image takes at most 3 reference images with a change"),
])
def test_references_a_change_cant_send_are_refused(pipeline, project_id, produced, references, message):
    pipeline.redo(project_id, produced, "keyframe", "shot_01")
    with pytest.raises(ValueError, match=message):
        change(pipeline, project_id, produced, "keyframe", 1, "Give him the hat", shot="shot_02",
               references=references)


def test_a_reference_take_the_output_doesnt_have_is_refused(pipeline, project_id, produced):
    with pytest.raises(LookupError, match="The keyframe of shot 1 has no take 5"):
        change(pipeline, project_id, produced, "keyframe", 1, "Give him the hat", shot="shot_02",
               references=[("keyframe/shot_01", 5)])


def test_a_reference_image_is_changed_with_reference_images_only(pipeline, project_id, produced):
    with pytest.raises(ValueError, match="A reference image can be changed with other reference images only"):
        change_asset(pipeline, project_id, "character", "hero", 1, "Give him a hat",
                     references=[("keyframe/shot_01", 1)])


def test_a_change_job_sends_its_references(pipeline, queue, worker, project_id, kit, produced):
    references = [TakeInput(output="reference_image/character/hero", take=1)]
    action = pipeline.change_action(project_id, produced, "keyframe", 1, shot="shot_02", references=references)
    job = queue.enqueue_change(project_id, action, 1, "Give him the hat", references=references)
    assert job.references == references
    kit.calls.clear()

    assert worker.run_once().status == "succeeded"

    [request] = kit.calls_of(ModelType.IMAGE)
    assert len(request.reference_images) == 2
    assert pipeline.slot(project_id, produced, "keyframe", shot="shot_02").takes[-1].inputs[1:] == references


# What a change can send


def test_a_change_is_offered_what_the_take_was_made_from_first_and_the_projects_other_images(
    pipeline, project_id, produced
):
    offered = pipeline.change_references(project_id, produced, "keyframe", shot="shot_02")

    # The second shot's keyframe was drawn from the hero and the town.
    assert offered.max == 3
    assert offered.suggested == {1: [
        TakeInput(output="reference_image/character/hero", take=1),
        TakeInput(output="reference_image/location/town", take=1),
    ]}
    # The scene's other keyframe, then the bible's images; not the output's own.
    assert [(each.output, each.take) for each in offered.available] == [
        ("keyframe/shot_01", 1), ("reference_image/character/hero", 1), ("reference_image/location/town", 1),
    ]


def test_a_changed_takes_suggestions_follow_it_back_to_the_take_it_came_from(pipeline, project_id, produced):
    change(pipeline, project_id, produced, "keyframe", 1, "Give him the hat", shot="shot_02",
           references=[("keyframe/shot_01", 1)])
    change(pipeline, project_id, produced, "keyframe", 2, "Make it dusk", shot="shot_02")

    suggested = pipeline.change_references(project_id, produced, "keyframe", shot="shot_02").suggested

    made_from = [TakeInput(output="reference_image/character/hero", take=1),
                 TakeInput(output="reference_image/location/town", take=1)]
    assert suggested[2] == [TakeInput(output="keyframe/shot_01", take=1), *made_from]
    assert suggested[3] == suggested[2]


def test_a_reference_images_change_is_offered_the_bibles_other_images(pipeline, project_id, produced):
    offered = pipeline.asset_change_references(project_id, "character", "hero")

    assert (offered.max, offered.suggested) == (3, {1: []})
    assert [each.output for each in offered.available] == ["reference_image/location/town"]


# Changing a video


def test_a_video_take_is_changed_from_its_clip_with_references(pipeline, project_id, kit, produced):
    clip = pipeline.read_take(project_id, produced, "video", shot="shot_02")
    keyframe = pipeline.read_take(project_id, produced, "keyframe", shot="shot_02")
    kit.calls.clear()

    change(pipeline, project_id, produced, "video", 1, "Make him turn toward the window", shot="shot_02",
           references=[("keyframe/shot_02", 1)])

    [request] = kit.calls_of(ModelType.VIDEO)
    assert request.prompt == (
        "Make him turn toward the window\n\nThe images are references for the change: image 1 is the keyframe of "
        "shot 2.\n\nKeep everything else in the video as it is."
    )
    assert (request.video, request.reference_images, request.first_frame) == (clip, (keyframe,), None)
    length = video_length(clip)
    assert length is not None
    assert (request.duration_seconds, request.aspect_ratio, request.sound) == (round(length[0]), "16:9", None)
    new = pipeline.slot(project_id, produced, "video", shot="shot_02").takes[-1]
    assert (new.source, new.inputs) == ("changed", [
        TakeInput(output="video/shot_02", take=1), TakeInput(output="keyframe/shot_02", take=1),
    ])
    # The video model takes as many reference images with a change as without.
    assert pipeline.change_references(project_id, produced, "video", shot="shot_02").max == 2


def test_a_video_change_puts_its_lip_sync_subtitles_and_scene_out_of_date(pipeline, project_id, produced):
    dependents = pipeline.dependents(project_id, produced, "video", shot="shot_02")

    assert [(action.step, action.target.shot) for action in dependents] == [
        ("lipsync", "shot_02"), ("subtitles", None), ("assembly", None),
    ]


def test_a_model_that_cant_change_a_video_is_refused(pipeline, project_id, produced):
    pipeline.set_model(project_id, "video", KIT_PLATFORM, "kit-video-basic")

    with pytest.raises(ValueError, match="kit/kit-video-basic can't change a video"):
        pipeline.change_action(project_id, produced, "video", 1, shot="shot_02")


def test_a_clip_longer_than_the_model_changes_is_refused(pipeline, project_id, store, produced):
    store.add_model(Model(KIT_PLATFORM, "kit-video-short", ModelType.VIDEO, clip_seconds=(4, 8),
                          max_change_seconds=3, aspect_ratios=("16:9",)))
    pipeline.set_model(project_id, "video", KIT_PLATFORM, "kit-video-short")

    with pytest.raises(ValueError, match=r"Take 1 runs 4\.0 s, and kit/kit-video-short changes videos of up to 3 s"):
        pipeline.change_action(project_id, produced, "video", 1, shot="shot_01")


# What another take puts out of date


def test_a_reference_images_dependents_are_in_every_scene_that_uses_it(pipeline, project_id, kit):
    pipeline.add_character(project_id, "Hero", "A tired traveller")
    pipeline.add_location(project_id, "Town", "A dusty town square")
    first, second = scene_with_hero(pipeline, project_id, kit), scene_with_hero(pipeline, project_id, kit)

    dependents = pipeline.asset_dependents(project_id, "character", "hero")

    # Only the second shot shows the hero; its lip sync is marked on the keyframe, the subtitles are timed by the clips,
    # and the scene is made from all.
    per_scene = [
        ("keyframe", "shot_02"), ("video", "shot_02"), ("lipsync", "shot_02"), ("subtitles", None), ("assembly", None),
    ]
    assert [(action.target.scene, action.step, action.target.shot) for action in dependents] == [
        (scene, step, shot) for scene in (first, second) for step, shot in per_scene
    ]


def test_a_keyframes_dependents_include_lip_sync_marked_on_it(pipeline, project_id, produced):
    dependents = pipeline.dependents(project_id, produced, "keyframe", shot="shot_02")

    assert [(action.step, action.target.shot) for action in dependents] == [
        ("video", "shot_02"), ("lipsync", "shot_02"), ("subtitles", None), ("assembly", None),
    ]


def test_dependents_say_what_they_ask_of_the_user_again(pipeline, project_id, produced):
    marked_again = "The speaker's face has to be marked again on the new keyframe."
    # The speaker is marked on the keyframe: a new keyframe, or a new reference image of anyone it shows, asks for it.
    asks = {(each.step, each.target.shot): each.asks
            for each in pipeline.dependents(project_id, produced, "keyframe", shot="shot_02")}
    assert asks == {("video", "shot_02"): None, ("lipsync", "shot_02"): marked_again, ("subtitles", None): None,
                    ("assembly", None): None}
    assert {each.asks for each in pipeline.asset_dependents(project_id, "character", "hero")
            if each.step == "lipsync"} == {marked_again}
    # A new video doesn't: the mark is on the keyframe.
    assert all(each.asks is None for each in pipeline.dependents(project_id, produced, "video", shot="shot_02"))
    # Found by their reference image, the speaker is found again on the new keyframe.
    pipeline.set_settings(project_id, produced, "lipsync", {"speaker": None}, shot="shot_02")
    assert all(each.asks is None for each in pipeline.dependents(project_id, produced, "keyframe", shot="shot_02"))


def test_dependents_without_a_take_are_left_out(pipeline, project_id):
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    pipeline.run(project_id, scene, "reference_image")
    pipeline.run(project_id, scene, "voice")
    pipeline.run(project_id, scene, "keyframe")

    assert pipeline.dependents(project_id, scene, "keyframe", shot="shot_02") == []
    assert [(action.step, action.target.shot) for action in pipeline.asset_dependents(project_id, "character", "hero")
            ] == [("keyframe", "shot_02")]


def said_kept(dependents, take) -> dict:
    """Whether each dependent is said to be kept by a take of the output asked about, by (scene, step, shot)."""
    return {(each.target.scene, each.step, each.target.shot): take in each.kept_by for each in dependents}


def really_kept(pipeline, project_id, *scenes) -> dict:
    """Whether each of the scenes' outputs is done with nothing behind it still to make, by (scene, step, shot): what
    the take just chosen kept, as the scene's status says it."""
    return {(scene, status.step, status.target.shot): status.state == "done" and not status.remade_after
            for scene in scenes for status in pipeline.status(project_id, scene)}


def kept_as_said(said: dict, real: dict) -> bool:
    """Whether what a take was said to keep is what's kept now that it's chosen, for every dependent."""
    return said == {key: real[key] for key in said}


def test_the_take_dependents_were_made_from_keeps_them(pipeline, project_id, kit, found_speakers, produced):
    # A second keyframe, in use: the video is still the one made from take 1.
    pipeline.upload(project_id, produced, "keyframe", kit_png("another keyframe"), shot="shot_02")
    kit.calls.clear()
    found_speakers.calls.clear()

    dependents = pipeline.dependents(project_id, produced, "keyframe", shot="shot_02")

    made = [("video", "shot_02"), ("lipsync", "shot_02"), ("subtitles", None), ("assembly", None)]
    assert [(each.step, each.target.shot, each.kept_by) for each in dependents] == [(*each, (1,)) for each in made]
    # Asking calls no model, looks for no face, and leaves the take in use as it was.
    assert (kit.calls, found_speakers.calls) == ([], [])
    assert pipeline.slot(project_id, produced, "keyframe", shot="shot_02").selected == 2
    # Take 1, chosen, keeps them as said.
    said = said_kept(dependents, 1)
    pipeline.select_take(project_id, produced, "keyframe", 1, shot="shot_02")
    assert kept_as_said(said, really_kept(pipeline, project_id, produced))
    assert set(states(pipeline, project_id, produced).values()) <= {"done", "skipped"}

    # Nothing was made from take 2, which is the other take now.
    dependents = pipeline.dependents(project_id, produced, "keyframe", shot="shot_02")
    assert [(each.step, each.target.shot, each.kept_by) for each in dependents] == [(*each, ()) for each in made]
    said = said_kept(dependents, 2)
    pipeline.select_take(project_id, produced, "keyframe", 2, shot="shot_02")
    assert kept_as_said(said, really_kept(pipeline, project_id, produced))
    assert states(pipeline, project_id, produced, "video")[("video", "shot_02")] == "stale"


def test_a_take_keeps_a_shot_whose_lip_sync_isnt_needed(pipeline, project_id, produced):
    # The first shot's line is narration, so its lip sync isn't made: no reason to say its scene goes out of date.
    pipeline.upload(project_id, produced, "keyframe", kit_png("another keyframe"), shot="shot_01")

    dependents = pipeline.dependents(project_id, produced, "keyframe", shot="shot_01")

    assert [(each.step, each.target.shot, each.kept_by) for each in dependents] == [
        ("video", "shot_01", (1,)), ("subtitles", None, (1,)), ("assembly", None, (1,)),
    ]
    said = said_kept(dependents, 1)
    pipeline.select_take(project_id, produced, "keyframe", 1, shot="shot_01")
    assert kept_as_said(said, really_kept(pipeline, project_id, produced))


def another_clip(request):
    """A clip of another colour than the kit's, so a second video take isn't the first one again."""
    width, height = frame_size(request.aspect_ratio)
    return mp4(width, height, (200, 40, 40), panning(width, height, request.duration_seconds))


@pytest.mark.parametrize(("step", "model_type", "another", "kept_by_both"), [
    ("video", ModelType.VIDEO, another_clip, set()),
    # A reading as long as the first keeps the clip, which is made as long as the line and not from its sound.
    ("voice", ModelType.SPEECH, lambda request: AudioOutput(kit_mp3("another reading", 3.0), 3.0),
     {("video", "shot_02")}),
])
def test_another_take_of_a_video_or_a_line_keeps_only_what_it_was_made_into(
    pipeline, project_id, kit, produced, step, model_type, another, kept_by_both
):
    # Made again to compare with the first, as takes are: what's made from the first is still there.
    kit.handlers[model_type] = another
    pipeline.redo(project_id, produced, step, shot="shot_02")

    dependents = pipeline.dependents(project_id, produced, step, shot="shot_02")

    assert dependents and all(each.kept_by == (1,) for each in dependents)
    said = said_kept(dependents, 1)
    pipeline.select_take(project_id, produced, step, 1, shot="shot_02")
    assert kept_as_said(said, really_kept(pipeline, project_id, produced))
    assert set(states(pipeline, project_id, produced).values()) <= {"done", "skipped"}

    # The second, which nothing was made from, keeps only what would be made the same from it.
    dependents = pipeline.dependents(project_id, produced, step, shot="shot_02")
    assert {(each.step, each.target.shot) for each in dependents if each.kept_by == (2,)} == kept_by_both
    said = said_kept(dependents, 2)
    pipeline.select_take(project_id, produced, step, 2, shot="shot_02")
    assert kept_as_said(said, really_kept(pipeline, project_id, produced))


def test_a_reference_images_takes_keep_the_scenes_made_from_them(pipeline, project_id, kit):
    pipeline.add_character(project_id, "Hero", "A tired traveller")
    pipeline.add_location(project_id, "Town", "A dusty town square")
    first, second = scene_with_hero(pipeline, project_id, kit), scene_with_hero(pipeline, project_id, kit)
    # Another image of the hero, and the second scene made again from it: the first is still made from take 1.
    pipeline.upload_asset(project_id, "character", "hero", kit_png("another hero"))
    produce(pipeline, project_id, second, marked=True)
    assert set(states(pipeline, project_id, second).values()) <= {"done", "skipped"}
    kit.calls.clear()

    dependents = pipeline.asset_dependents(project_id, "character", "hero")

    made = [("keyframe", "shot_02"), ("video", "shot_02"), ("lipsync", "shot_02"), ("subtitles", None),
            ("assembly", None)]
    assert [(each.target.scene, each.step, each.target.shot, each.kept_by) for each in dependents] == [
        (scene, *each, kept) for scene, kept in ((first, (1,)), (second, ())) for each in made
    ]
    # Asking calls no model and leaves the take in use as it was, though every scene was asked with the other one.
    assert kit.calls == []
    assert pipeline.asset_slot(project_id, "character", "hero").selected == 2
    said = said_kept(dependents, 1)
    pipeline.select_asset_take(project_id, "character", "hero", 1)
    assert kept_as_said(said, really_kept(pipeline, project_id, first, second))

    # The other way round with take 1 in use: take 2 keeps the second scene and not the first.
    dependents = pipeline.asset_dependents(project_id, "character", "hero")
    assert [(each.target.scene, each.kept_by) for each in dependents] == [
        (scene, kept) for scene, kept in ((first, ()), (second, (2,))) for _ in made
    ]
    said = said_kept(dependents, 2)
    pipeline.select_asset_take(project_id, "character", "hero", 2)
    assert kept_as_said(said, really_kept(pipeline, project_id, first, second))


def test_a_scripts_dependents_are_kept_by_the_take_they_were_made_from(pipeline, project_id, produced):
    made = pipeline.dependents(project_id, produced, "script")
    listed = [(each.step, each.target.shot) for each in made]
    assert {("voice", "shot_02"), ("keyframe", "shot_02"), ("assembly", None)} <= set(listed)
    # One shot's picture, described otherwise by hand: a second script, in use.
    script = pipeline.script(project_id, produced)
    script.shots[1].visual = "The hero looks down"
    pipeline.edit_script(project_id, produced, script)

    dependents = pipeline.dependents(project_id, produced, "script")

    # Everything was made from the first script.
    assert [(each.step, each.target.shot, each.kept_by) for each in dependents] == [(*each, (1,)) for each in listed]
    assert pipeline.slot(project_id, produced, "script").selected == 2
    said = said_kept(dependents, 1)
    pipeline.select_take(project_id, produced, "script", 1)
    assert kept_as_said(said, really_kept(pipeline, project_id, produced))
    assert set(states(pipeline, project_id, produced).values()) <= {"done", "skipped"}

    # The edited script keeps what it didn't rewrite: the other shot, and the lines.
    dependents = pipeline.dependents(project_id, produced, "script")
    kept = {(each.step, each.target.shot) for each in dependents if each.kept_by == (2,)}
    assert {("keyframe", "shot_01"), ("video", "shot_01"), ("voice", "shot_02")} <= kept
    assert not {("keyframe", "shot_02"), ("video", "shot_02"), ("assembly", None)} & kept
    said = said_kept(dependents, 2)
    pipeline.select_take(project_id, produced, "script", 2)
    assert kept_as_said(said, really_kept(pipeline, project_id, produced))


def test_another_script_that_moves_a_line_puts_its_lip_sync_out_of_date(pipeline, project_id, produced):
    # The line starts later in its shot: the reading and the clip stay, but the mouth is matched to it again.
    script = pipeline.script(project_id, produced)
    script.shots[1].line_start_seconds = 0.5
    pipeline.edit_script(project_id, produced, script)
    produce(pipeline, project_id, produced)
    assert set(states(pipeline, project_id, produced).values()) <= {"done", "skipped"}

    dependents = pipeline.dependents(project_id, produced, "script")

    kept = {(each.step, each.target.shot): each.kept_by for each in dependents}
    assert (kept["lipsync", "shot_02"], kept["voice", "shot_02"], kept["video", "shot_02"]) == ((), (1,), (1,))
    said = said_kept(dependents, 1)
    pipeline.select_take(project_id, produced, "script", 1)
    assert kept_as_said(said, really_kept(pipeline, project_id, produced))


def test_music_another_script_is_without_isnt_made_again_for_it(pipeline, project_id, kit, produced):
    # Music added by hand, and made: with the script without it in use, it leaves the scene, which calls no model.
    script = pipeline.script(project_id, produced)
    script.music = MusicCue(needed=True, description="A slow waltz")
    pipeline.edit_script(project_id, produced, script)
    produce(pipeline, project_id, produced)
    assert states(pipeline, project_id, produced, "music") == {("music", None): "done"}
    kit.calls.clear()

    dependents = pipeline.dependents(project_id, produced, "script")

    kept = {each.step: each.kept_by for each in dependents if each.target.shot is None}
    assert (kept["music"], kept["assembly"]) == ((1,), ())
    pipeline.select_take(project_id, produced, "script", 1)
    pipeline.run_all(project_id, produced)
    assert kit.calls == []
    assert states(pipeline, project_id, produced, "music") == {("music", None): "skipped"}


def test_a_shot_another_script_hasnt_isnt_made_again_for_it(pipeline, project_id, kit, produced):
    # A silent shot more, made: going back to the script without it leaves its outputs behind, and only the scene is
    # put together again.
    script = pipeline.script(project_id, produced)
    script.shots.append(script.shots[0].model_copy(update={"id": None, "line": ""}))
    pipeline.edit_script(project_id, produced, script)
    produce(pipeline, project_id, produced)
    kit.calls.clear()

    dependents = pipeline.dependents(project_id, produced, "script")

    assert ("video", "shot_03") in {(each.step, each.target.shot) for each in dependents}
    assert [(each.step, each.target.shot) for each in dependents if each.kept_by == ()] == [("assembly", None)]
    pipeline.select_take(project_id, produced, "script", 1)
    pipeline.run_all(project_id, produced)
    assert kit.calls == []
    assert set(states(pipeline, project_id, produced).values()) <= {"done", "skipped"}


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
    pipeline.upload_asset(project_id, "character", "hero", kit_png("side"), image="side_view")
    action = pipeline.asset_change_action(project_id, "character", "hero", 1, image="side_view")
    job = queue.enqueue_change(project_id, action, 1, "Give him a hat")
    assert (job.scene, job.asset_kind, job.asset_id, job.asset_image) == (None, "character", "hero", "side_view")

    assert worker.run_once().status == "succeeded"
    assert pipeline.asset_slot(project_id, "character", "hero", image="side_view").selected == 2


def test_a_change_job_fails_when_its_take_is_gone(pipeline, queue, worker, project_id):
    pipeline.add_character(project_id, "Hero", "A tired traveller")
    pipeline.add_extra_image(project_id, "character", "hero", "Side view")
    pipeline.upload_asset(project_id, "character", "hero", kit_png("side"), image="side_view")
    action = pipeline.asset_change_action(project_id, "character", "hero", 1, image="side_view")
    queue.enqueue_change(project_id, action, 1, "Give him a hat")
    pipeline.delete_extra_image(project_id, "character", "hero", "side_view")

    finished = worker.run_once()

    assert (finished.status, finished.error) == ("failed", "Hero has no image 'side_view'")
