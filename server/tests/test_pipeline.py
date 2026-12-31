import json

import pytest
from conftest import DEFAULT_OUTPUTS, kit_mp3, make_references, script_dict, shot, states

from server.catalog import ModelNotFoundError, PlatformNotFoundError
from server.clients.base_client import ClientNotFoundError
from server.clients.errors import ProviderError
from server.constants.ai_platforms import Model, ModelType
from server.production import pipeline as pipeline_module
from server.production.models import Cut, ModelChoice, Script
from server.production.pipeline import (
    SceneNumbering,
    ShotNumbering,
    StepFailedError,
    StepNotReadyError,
)
from server.production.store import ConcurrentEditError, ProjectNotFoundError
from server.production.target import Action, Target


def run_script(pipeline, project_id, scene=None, direction=None):
    scene = scene or pipeline.new_scene(project_id, direction)
    pipeline.run(project_id, scene, "script")
    return scene


# Projects


def test_create_project_defaults_every_step_to_mock(pipeline):
    project = pipeline.create_project("My Movie", "A premise")
    assert project.id == "my-movie"
    assert {choice.platform for choice in project.model_choices.values()} == {"mock"}
    every_step = pipeline_module.STEPS_BY_NAME.values()
    assert set(project.model_choices) == {step.NAME for step in every_step if step.MODEL_TYPE}
    assert "subtitles" not in project.model_choices


def test_create_project_with_chosen_models_for_every_step_of_their_type(pipeline, kit_catalog):
    models = {ModelType.IMAGE: ModelChoice(platform="kit", model_id="kit-image"),
              ModelType.SOUND: ModelChoice(platform="kit", model_id="kit-sound")}

    project = pipeline.create_project("My Movie", "A premise", models=models)

    chosen = {step: choice.platform for step, choice in project.model_choices.items()}
    assert {step for step, platform in chosen.items() if platform == "kit"} == {
        "reference_image", "plate", "keyframe", "end_frame", "sound_effect", "ambience",
    }
    assert project.model_choices["keyframe"].model_id == "kit-image"
    assert pipeline.load_project(project.id).model_choices == project.model_choices


def test_create_project_refuses_models_steps_cant_use(pipeline, store, kit_catalog):
    store.add_model(Model("no-client", "some-text", ModelType.TEXT))
    with pytest.raises(ValueError, match="The video model needs a video model, not text"):
        pipeline.create_project("My Movie", "A premise", models={ModelType.VIDEO: ModelChoice(platform="kit",
                                                                                            model_id="kit-text")})
    with pytest.raises(ClientNotFoundError):
        pipeline.create_project("My Movie", "A premise", models={ModelType.TEXT: ModelChoice(platform="no-client",
                                                                                           model_id="some-text")})
    with pytest.raises(ModelNotFoundError):
        pipeline.create_project("My Movie", "A premise", models={ModelType.TEXT: ModelChoice(platform="kit",
                                                                                           model_id="nope")})
    assert not pipeline.store.project_exists("my-movie")


def test_duplicate_project_fails(pipeline):
    pipeline.create_project("My Movie", "A premise")
    with pytest.raises(ValueError):
        pipeline.create_project("My Movie", "Another premise")


def test_a_renamed_projects_old_title_can_be_used_again(pipeline):
    first = pipeline.create_project("My Movie", "A premise")
    renamed = pipeline.update_project(first.id, title="Better Title")

    assert pipeline.create_project("My Movie", "Another premise").id == "my-movie-2"

    assert pipeline.load_project("my-movie") == renamed
    with pytest.raises(ValueError, match="Project 'My Movie' already exists"):
        pipeline.create_project("my movie", "A third premise")


@pytest.fixture
def create_at_once(pipeline, monkeypatch):
    """create_at_once(title, rival) creates a project whose ID, once chosen, is taken by one titled rival before it's
    saved, as when two are created at once."""
    save_project = pipeline.store.save_project

    def create(title, rival, **options):
        def save_after_the_rival(*args, **kwargs):
            monkeypatch.setattr(pipeline.store, "save_project", save_project)
            pipeline.create_project(rival, "The rival's premise")
            save_project(*args, **kwargs)

        monkeypatch.setattr(pipeline.store, "save_project", save_after_the_rival)
        return pipeline.create_project(title, "A premise", **options)

    return create


def test_two_titles_with_one_id_created_at_once_both_get_a_project(pipeline, create_at_once):
    assert create_at_once("Zoe", rival="Zoë").id == "zoe-2"
    assert [(each.title, each.premise) for each in map(pipeline.load_project, ("zoe", "zoe-2"))] == [
        ("Zoë", "The rival's premise"), ("Zoe", "A premise"),
    ]


def test_one_title_created_twice_at_once_is_refused_once(pipeline, create_at_once):
    with pytest.raises(ValueError, match="Project 'Zoe' already exists"):
        create_at_once("zoe", rival="Zoe")
    assert pipeline.store.project_ids() == ["zoe"]
    assert pipeline.load_project("zoe").premise == "The rival's premise"


def test_a_guests_id_taken_at_once_gets_another_suffix(pipeline, create_at_once):
    # Not a number, or a refusal that quotes the other's title: either would tell the guest of it.
    suffixes = iter(["abc123", "def456"])
    created = create_at_once("Zoe", rival="Zoe abc123", new_id_suffix=lambda: next(suffixes))
    assert created.id == "zoe-def456"
    assert pipeline.load_project("zoe-abc123").title == "Zoe abc123"


def test_a_given_id_taken_at_once_isnt_changed(pipeline, create_at_once):
    with pytest.raises(ConcurrentEditError):
        create_at_once("Another", rival="Zoe", project_id="zoe")
    assert pipeline.store.project_ids() == ["zoe"]
    assert pipeline.load_project("zoe").title == "Zoe"


def test_update_project_changes_only_the_given_fields(pipeline):
    project = pipeline.create_project("My Movie", "A premise", style="Noir")

    updated = pipeline.update_project(project.id, title="Better Title", aspect_ratio="1:1")

    assert pipeline.load_project(project.id) == updated
    assert (updated.title, updated.premise, updated.style, updated.aspect_ratio) == (
        "Better Title", "A premise", "Noir", "1:1"
    )


def test_update_project_validates(pipeline):
    project = pipeline.create_project("My Movie", "A premise")

    with pytest.raises(ValueError, match="aspect_ratio"):
        pipeline.update_project(project.id, aspect_ratio="wide")
    assert pipeline.load_project(project.id).aspect_ratio == "16:9"


def test_set_model_validates(pipeline, project_id):
    with pytest.raises(ValueError, match="needs a text model"):
        pipeline.set_model(project_id, "script", "kit", "kit-video")
    with pytest.raises(PlatformNotFoundError):
        pipeline.set_model(project_id, "script", "no-such-platform", "x")
    with pytest.raises(ModelNotFoundError):
        pipeline.set_model(project_id, "script", "kit", "no-such-model")
    with pytest.raises(ValueError, match="Unknown step"):
        pipeline.set_model(project_id, "no-such-step", "kit", "kit-text")


def test_set_model_rejects_retired_models(pipeline, project_id, store):
    store.add_model(Model("kit", "kit-text-old", ModelType.TEXT))
    store.retire_model("kit", "kit-text-old")
    with pytest.raises(ValueError, match="retired"):
        pipeline.set_model(project_id, "script", "kit", "kit-text-old")


def test_set_model_rejects_models_without_a_client(pipeline, project_id, store):
    store.add_model(Model("no-client", "some-text", ModelType.TEXT))
    with pytest.raises(ClientNotFoundError):
        pipeline.set_model(project_id, "script", "no-client", "some-text")


def test_available_models_are_runnable_and_current(pipeline, store, kit_catalog):
    store.add_model(Model("no-client", "some-text", ModelType.TEXT))
    store.add_model(Model("kit", "kit-text-old", ModelType.TEXT))
    store.retire_model("kit", "kit-text-old")

    available = {str(model) for model in pipeline.available_models(ModelType.TEXT)}
    missing = {str(model) for model in pipeline.models_without_clients()}

    assert {"kit/kit-text", "mock/mock-text"} <= available
    assert not available & {"no-client/some-text", "kit/kit-text-old"}
    assert "no-client/some-text" in missing
    assert all(model.type is ModelType.TEXT for model in pipeline.available_models(ModelType.TEXT))


def test_new_scenes_are_numbered_in_order(pipeline, project_id):
    assert [pipeline.new_scene(project_id) for _ in range(3)] == [1, 2, 3]
    assert pipeline.scenes(project_id) == [1, 2, 3]


# Script


def test_new_scene_offers_only_the_script(pipeline, project_id):
    scene = pipeline.new_scene(project_id)
    assert states(pipeline, project_id, scene) == {
        ("script", None): "pending",
        ("ambience", None): "pending",
        ("music", None): "pending",
        ("subtitles", None): "pending",
        ("assembly", None): "pending",
    }
    assert [action.step for action in pipeline.next_actions(project_id, scene)] == ["script"]


def test_script_assigns_shot_ids_and_extends_the_bible(pipeline, project_id, kit):
    scene = run_script(pipeline, project_id)

    script = pipeline.script(project_id, scene)
    assert [s.id for s in script.shots] == ["shot_01", "shot_02"]
    project = pipeline.load_project(project_id)
    assert project.character("hero") is not None
    assert project.location("town") is not None
    assert states(pipeline, project_id, scene, "script") == {("script", None): "done"}


def test_script_prompt_includes_direction_and_previous_scenes(pipeline, project_id, kit):
    run_script(pipeline, project_id)
    run_script(pipeline, project_id, direction="The hero leaves at night")

    second_prompt = kit.calls_of(ModelType.TEXT)[1]
    assert "Scene 1: The hero arrives in town." in second_prompt
    assert "The hero leaves at night" in second_prompt
    assert "hero: Hero" in second_prompt


def test_script_in_a_code_fence_is_accepted(pipeline, project_id, kit):
    kit.handlers[ModelType.TEXT] = lambda prompt: "```json\n" + json.dumps(script_dict()) + "\n```"
    scene = run_script(pipeline, project_id)
    assert len(pipeline.script(project_id, scene).shots) == 2


@pytest.mark.parametrize("line_kind", ["", "none", None])
def test_a_shot_without_a_line_is_narration_whatever_its_line_kind(pipeline, project_id, kit, line_kind):
    script = script_dict(shots=[shot("A quiet street", line_kind=line_kind), shot(line="Hi", line_kind="narration")])
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    scene = run_script(pipeline, project_id)
    assert [each.line_kind for each in pipeline.script(project_id, scene).shots] == ["narration", "narration"]


def test_empty_fields_a_shot_doesnt_have_are_left_out_and_others_refused(pipeline, project_id, kit):
    # GPT-6.3 Astra once gave a shot a sound effect's "track": null.
    sounds = [{"description": "A door", "start_seconds": 0, "duration_seconds": 1, "speaker": None}]
    script = script_dict(shots=[shot("A quiet street", track=None, notes="", sounds=sounds)])
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    scene = run_script(pipeline, project_id)
    [made] = pipeline.script(project_id, scene).shots
    assert made.visual == "A quiet street" and made.sounds[0].description == "A door"

    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots=[shot(track="theme")]))
    with pytest.raises(StepFailedError, match="track"):
        pipeline.redo(project_id, scene, "script")


@pytest.mark.parametrize(
    "reply",
    [
        "not json",
        json.dumps(script_dict(shots=[shot(characters=["stranger"])])),
        json.dumps(script_dict(shots=[shot(location="nowhere")])),
        json.dumps(script_dict(shots=[shot(line="Hi", line_kind="dialogue")])),
        # Spoken or not can't be told, so only a shot without a line gets narration.
        json.dumps(script_dict(shots=[shot(line="Hi", line_kind="none")])),
        "[]",
    ],
    ids=[
        "not-json", "unknown-character", "unknown-location", "dialogue-without-speaker", "line-of-no-kind",
        "not-a-script",
    ],
)
def test_bad_script_fails_and_can_be_retried(pipeline, project_id, kit, reply):
    scene = pipeline.new_scene(project_id)
    kit.handlers[ModelType.TEXT] = lambda prompt: reply

    with pytest.raises(StepFailedError):
        pipeline.run(project_id, scene, "script")
    [status] = [s for s in pipeline.status(project_id, scene) if s.step == "script"]
    assert (status.state, status.ready) == ("failed", True)
    assert status.message

    kit.handlers.clear()
    pipeline.run(project_id, scene, "script")
    assert states(pipeline, project_id, scene, "script") == {("script", None): "done"}
    # The failed script used up no IDs.
    assert [s.id for s in pipeline.script(project_id, scene).shots] == ["shot_01", "shot_02"]


def test_a_bad_script_names_its_shot_by_its_place(pipeline, project_id, kit):
    scene = pipeline.new_scene(project_id)
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots=[shot(), shot(characters=["ghost"])]))
    with pytest.raises(StepFailedError, match="Shot 2 refers to unknown characters: ghost"):
        pipeline.run(project_id, scene, "script")


def test_a_script_with_a_number_that_isnt_one_isnt_valid(pipeline, project_id, kit):
    scene = pipeline.new_scene(project_id)
    # Python writes and reads Infinity as a number in JSON, so a model's reply can have one.
    reply = json.dumps(script_dict(shots=[shot(seconds=float("inf"))]))
    assert '"seconds": Infinity' in reply
    kit.handlers[ModelType.TEXT] = lambda prompt: reply

    with pytest.raises(StepFailedError, match="The model's script isn't valid") as failed:
        pipeline.run(project_id, scene, "script")

    assert "shots.0.seconds" in str(failed.value) and "finite number" in str(failed.value)
    slot = pipeline.slot(project_id, scene, "script")
    assert (slot.takes, slot.error) == ([], str(failed.value).removeprefix("Script failed for scene 1: "))
    [status] = [s for s in pipeline.status(project_id, scene) if s.step == "script"]
    assert (status.state, status.ready) == ("failed", True)


def test_the_prompt_numbers_earlier_scenes_by_their_place(pipeline, project_id, kit):
    first = run_script(pipeline, project_id)
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(summary="The hero rests."))
    run_script(pipeline, project_id)
    pipeline.delete_scene(project_id, first)
    run_script(pipeline, project_id)

    prompt = kit.calls_of(ModelType.TEXT)[-1]
    assert "Scene 1: The hero rests." in prompt
    assert "Scene 2" not in prompt


def test_numbering_follows_the_order_of_scenes_and_scripts(pipeline, project_id, kit):
    sound = {"description": "Thunder", "start_seconds": 0.5, "duration_seconds": 1.0}
    shots = [shot("Rain", sounds=[sound, sound]), shot("Sun"), shot("Wind", sounds=[sound])]
    first = run_script(pipeline, project_id)
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots=shots, new_locations=[]))
    second = run_script(pipeline, project_id)
    # A script written again gets new IDs, which carry on from the first's.
    pipeline.redo(project_id, second, "script")
    third = pipeline.new_scene(project_id)
    pipeline.delete_scene(project_id, first)

    assert pipeline.numbering(project_id) == [
        SceneNumbering(second, [
            ShotNumbering("shot_04", ["sfx_04", "sfx_05"]), ShotNumbering("shot_05", []),
            ShotNumbering("shot_06", ["sfx_06"]),
        ]),
        SceneNumbering(third, []),
    ]
    with pytest.raises(ProjectNotFoundError):
        pipeline.numbering("nope")


def test_messages_name_scenes_and_shots_by_their_places(pipeline, project_id, kit):
    first = run_script(pipeline, project_id)
    second = run_script(pipeline, project_id)
    # Written again, its shots are shot_03 and shot_04; with the first scene gone, it's scene 1.
    pipeline.redo(project_id, second, "script")
    pipeline.delete_scene(project_id, first)

    with pytest.raises(ValueError, match="Shot 1 is the scene's first shot"):
        pipeline.set_cut(project_id, second, "shot_03", Cut(kind="dissolve"))
    with pytest.raises(StepNotReadyError, match=r"Video can't run yet: scene 1, Shot 2 waits on voice for scene 1, "
                                                r"Shot 2 \(not made yet\)"):
        pipeline.run(project_id, second, "video", "shot_04")
    with pytest.raises(ValueError, match="That shot isn't in scene 1's script any more"):
        pipeline.run(project_id, second, "video", "shot_01")


def test_changing_direction_makes_the_script_stale_but_not_its_voices(pipeline, project_id, kit):
    scene = run_script(pipeline, project_id)
    pipeline.run(project_id, scene, "voice")

    pipeline.set_direction(project_id, scene, "Something else happens")

    assert states(pipeline, project_id, scene, "script") == {("script", None): "stale"}
    assert set(states(pipeline, project_id, scene, "voice").values()) == {"done"}




# Voice


def test_voice_per_shot_uses_character_and_narrator_voices(pipeline, project_id, kit):
    scene = run_script(pipeline, project_id)
    pipeline.set_voice(project_id, "hero", "kit", "hero-voice")
    pipeline.set_voice(project_id, None, "kit", "narrator-voice")

    assert pipeline.run(project_id, scene, "voice")

    requests = {request.text: request.voice for request in kit.calls_of(ModelType.SPEECH)}
    assert requests == {"Nobody expected him back.": "narrator-voice", "I'm home.": "hero-voice"}
    assert pipeline.slot(project_id, scene, "voice", shot="shot_02").selected_take().duration_seconds == 3.0
    assert pipeline.take_path(project_id, scene, "voice", shot="shot_02").read_bytes() == kit_mp3(
        "speech: I'm home.", 3.0
    )


def test_platform_default_voice_is_used_when_none_is_set(pipeline, project_id, kit):
    scene = run_script(pipeline, project_id)
    pipeline.run(project_id, scene, "voice")
    assert {request.voice for request in kit.calls_of(ModelType.SPEECH)} == {"kit-voice"}


def test_missing_voice_fails_before_calling_the_provider(pipeline, project_id, kit):
    pipeline.set_model(project_id, "voice", "kit-quiet", "kit-quiet-speech")
    scene = run_script(pipeline, project_id)

    messages = {s.target.shot: s.message for s in pipeline.status(project_id, scene) if s.step == "voice"}
    assert messages["shot_01"] == "Set a voice for the narrator on kit-quiet; it has no default voice"
    assert messages["shot_02"] == "Set a voice for Hero on kit-quiet; it has no default voice"
    with pytest.raises(StepFailedError, match="Set a voice"):
        pipeline.run(project_id, scene, "voice")
    assert kit.calls_of(ModelType.SPEECH) == []

    pipeline.set_voice(project_id, None, "kit-quiet", "narrator-voice")
    pipeline.set_voice(project_id, "hero", "kit-quiet", "hero-voice")
    pipeline.run(project_id, scene, "voice")
    assert set(states(pipeline, project_id, scene, "voice").values()) == {"done"}


def test_voice_is_skipped_for_shots_without_a_line(pipeline, project_id, kit):
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots=[shot(), shot(line="Hello")]))
    scene = run_script(pipeline, project_id)

    pipeline.run(project_id, scene, "voice")

    voice_states = states(pipeline, project_id, scene, "voice")
    assert voice_states == {("voice", "shot_01"): "skipped", ("voice", "shot_02"): "done"}
    assert len(kit.calls_of(ModelType.SPEECH)) == 1


def test_what_isnt_needed_is_skipped_from_the_start_saying_why(pipeline, project_id, kit):
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots=[shot(), shot(line="Hello")]))
    scene = run_script(pipeline, project_id)

    # Before anything but the script has run.
    skipped = {
        (status.step, status.target.shot): status.message
        for status in pipeline.status(project_id, scene)
        if status.state == "skipped"
    }
    assert skipped == {
        ("voice", "shot_01"): "The shot has no spoken line",
        ("lipsync", "shot_01"): "Only dialogue shots need lip sync",
        ("lipsync", "shot_02"): "Only dialogue shots need lip sync",
        ("ambience", None): "The script says this scene has no background ambience",
        ("music", None): "The script says this scene doesn't need music",
    }
    assert ("voice", Target.for_shot(scene, "shot_01")) not in {
        (action.step, action.target) for action in pipeline.next_actions(project_id, scene)
    }


def test_a_take_no_longer_needed_is_stale_until_a_run_clears_it(pipeline, project_id, kit):
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots=[shot(line="Hi"), shot(line="Hello")]))
    scene = run_script(pipeline, project_id)
    pipeline.run(project_id, scene, "voice")
    script = pipeline.script(project_id, scene)
    script.shots[0].line = ""
    pipeline.edit_script(project_id, scene, script)

    statuses = pipeline.status(project_id, scene)
    [status] = [each for each in statuses if each.step == "voice" and each.target.shot == "shot_01"]
    assert (status.state, status.message) == ("stale", "The shot has no spoken line")
    assert [target.shot for target in pipeline.run(project_id, scene, "voice")] == ["shot_01"]
    assert states(pipeline, project_id, scene, "voice")[("voice", "shot_01")] == "skipped"
    assert pipeline.slot(project_id, scene, "voice", shot="shot_01").selected is None
    assert len(kit.calls_of(ModelType.SPEECH)) == 2


def test_unknown_shot_is_rejected(pipeline, project_id):
    scene = pipeline.new_scene(project_id)
    with pytest.raises(ValueError):
        pipeline.run(project_id, scene, "voice", shot="shot_01")


def test_failure_on_one_shot_keeps_the_shots_before_it(pipeline, project_id, kit):
    scene = run_script(pipeline, project_id)

    def fail_on_second_line(request):
        if request.text == "I'm home.":
            raise ProviderError("refused", "HTTP 400: content_policy (code 12)", "the line names a real person")
        return DEFAULT_OUTPUTS[ModelType.SPEECH](request)

    kit.handlers[ModelType.SPEECH] = fail_on_second_line
    with pytest.raises(StepFailedError, match="refused to make this: the line names a real person"):
        pipeline.run(project_id, scene, "voice")

    voice_states = states(pipeline, project_id, scene, "voice")
    assert voice_states == {("voice", "shot_01"): "done", ("voice", "shot_02"): "failed"}

    kit.handlers.clear()
    kit.calls.clear()
    assert [target.shot for target in pipeline.run(project_id, scene, "voice")] == ["shot_02"]
    assert set(states(pipeline, project_id, scene, "voice").values()) == {"done"}


def voice_status(pipeline, project_id, scene, shot_id):
    [status] = [each for each in pipeline.status(project_id, scene)
                if each.step == "voice" and each.target.shot == shot_id]
    return status


def fail_voices(kit):
    """Have the speech model's provider fail every call, saying why."""

    def fail(request):
        raise ProviderError("refused", "HTTP 400: content_policy (code 12)", "the line names a real person")

    kit.handlers[ModelType.SPEECH] = fail


def test_a_failed_redo_stays_failed_until_its_take_is_kept(pipeline, project_id, kit):
    scene = run_script(pipeline, project_id)
    pipeline.run(project_id, scene, "voice")
    fail_voices(kit)
    with pytest.raises(StepFailedError, match="names a real person"):
        pipeline.redo(project_id, scene, "voice", shot="shot_01")

    # Take 1 is made from the current inputs and still in use, but another was asked for and couldn't be made: it
    # isn't done, what's made from it waits, and a scene run makes the take asked for.
    status = voice_status(pipeline, project_id, scene, "shot_01")
    assert (status.state, status.takes, status.selected) == ("failed", 1, 1)
    assert "names a real person" in status.message
    [subtitles] = [each for each in pipeline.status(project_id, scene) if each.step == "subtitles"]
    assert not subtitles.ready
    assert Action("voice", Target.for_shot(scene, "shot_01")) in pipeline.next_actions(project_id, scene)

    calls = len(kit.calls)
    pipeline.accept(project_id, scene, "voice", shot="shot_01")
    status = voice_status(pipeline, project_id, scene, "shot_01")
    assert (status.state, status.message, len(kit.calls)) == ("done", None, calls)


def test_what_keeps_a_failed_output_from_being_made_is_said_before_why_it_failed(pipeline, project_id, kit):
    scene = run_script(pipeline, project_id)
    fail_voices(kit)
    with pytest.raises(StepFailedError, match="names a real person"):
        pipeline.run(project_id, scene, "voice", shot="shot_01")
    failed = voice_status(pipeline, project_id, scene, "shot_01")

    pipeline.set_model(project_id, "voice", "kit-quiet", "kit-quiet-speech")
    refused = voice_status(pipeline, project_id, scene, "shot_01")
    assert (refused.state, refused.message) == (
        "failed", "Set a voice for the narrator on kit-quiet; it has no default voice"
    )
    with pytest.raises(StepFailedError, match="Set a voice for the narrator"):
        pipeline.run(project_id, scene, "voice", shot="shot_01")
    # The refused run keeps the provider's failure, which is said again once the voice can be made.
    assert pipeline.slot(project_id, scene, "voice", shot="shot_01").error == failed.message
    pipeline.set_model(project_id, "voice", "kit", "kit-speech")
    assert voice_status(pipeline, project_id, scene, "shot_01") == failed


def test_run_skips_done_shots_but_redo_makes_a_new_take(pipeline, project_id, kit):
    scene = run_script(pipeline, project_id)
    pipeline.run(project_id, scene, "voice")

    assert pipeline.run(project_id, scene, "voice") == []

    pipeline.redo(project_id, scene, "voice", shot="shot_01")
    first = pipeline.slot(project_id, scene, "voice", shot="shot_01")
    second = pipeline.slot(project_id, scene, "voice", shot="shot_02")
    assert (len(first.takes), first.selected) == (2, 2)
    assert (len(second.takes), second.selected) == (1, 1)


# Editing and staleness


def test_editing_one_shot_makes_only_that_shot_stale(pipeline, project_id, kit):
    scene = run_script(pipeline, project_id)
    pipeline.run(project_id, scene, "voice")

    script = pipeline.script(project_id, scene)
    script.shots[1].line = "I'm finally home."
    pipeline.edit_script(project_id, scene, script)

    assert states(pipeline, project_id, scene, "voice") == {("voice", "shot_01"): "done", ("voice", "shot_02"): "stale"}
    assert pipeline.slot(project_id, scene, "script").selected_take().source == "edited"

    assert [target.shot for target in pipeline.run(project_id, scene, "voice")] == ["shot_02"]
    assert set(states(pipeline, project_id, scene, "voice").values()) == {"done"}




def test_selecting_an_older_script_take_makes_changed_shots_stale(pipeline, project_id, kit):
    scene = run_script(pipeline, project_id)
    script = pipeline.script(project_id, scene)
    script.shots[0].line = "A different line."
    pipeline.edit_script(project_id, scene, script)
    pipeline.run(project_id, scene, "voice")

    pipeline.select_take(project_id, scene, "script", 1)

    assert states(pipeline, project_id, scene, "voice") == {("voice", "shot_01"): "stale", ("voice", "shot_02"): "done"}


def test_edited_script_keeps_ids_and_never_reuses_them(pipeline, project_id, kit):
    scene = run_script(pipeline, project_id)
    pipeline.run(project_id, scene, "voice")

    script = pipeline.script(project_id, scene)
    script.shots = [script.shots[0], Script.model_validate(script_dict()).shots[0]]
    pipeline.edit_script(project_id, scene, script)

    assert [s.id for s in pipeline.script(project_id, scene).shots] == ["shot_01", "shot_03"]


def test_edited_script_is_validated(pipeline, project_id, kit):
    scene = run_script(pipeline, project_id)
    script = pipeline.script(project_id, scene)
    script.shots[0].characters = ["stranger"]

    with pytest.raises(pipeline_module.StepError):
        pipeline.edit_script(project_id, scene, script)


def test_accept_keeps_a_stale_take(pipeline, project_id, kit):
    scene = run_script(pipeline, project_id)
    pipeline.run(project_id, scene, "voice")
    script = pipeline.script(project_id, scene)
    script.shots[0].line = "Nobody expected him back!"
    pipeline.edit_script(project_id, scene, script)

    pipeline.accept(project_id, scene, "voice", shot="shot_01")

    assert set(states(pipeline, project_id, scene, "voice").values()) == {"done"}


def test_an_uploaded_voice_becomes_the_selected_take_with_the_length_given(pipeline, project_id, kit):
    scene = run_script(pipeline, project_id)

    pipeline.upload(project_id, scene, "voice", kit_mp3("my recording", 3.0), shot="shot_01", duration_seconds=2.0)

    take = pipeline.slot(project_id, scene, "voice", shot="shot_01").selected_take()
    assert (take.source, take.duration_seconds) == ("uploaded", 2.0)
    assert states(pipeline, project_id, scene, "voice")[("voice", "shot_01")] == "done"


def test_selecting_a_missing_take_fails(pipeline, project_id, kit):
    scene = run_script(pipeline, project_id)
    with pytest.raises(LookupError):
        pipeline.select_take(project_id, scene, "script", 7)


# Running in order


def test_run_all_finishes_the_scene_and_next_actions_empties(pipeline, project_id, kit):
    scene = pipeline.new_scene(project_id)

    actions = pipeline.run_all(project_id, scene)

    assert actions[0].step == "script"
    # It makes no reference images, so what's made from them waits until they're made by their own runs.
    assert not any(action.target.is_asset for action in actions)
    assert pipeline.next_actions(project_id, scene) == []
    make_references(pipeline, project_id, scene)
    pipeline.run_all(project_id, scene)
    # The dialogue shot's lip sync too, which finds its speaker by their reference image.
    assert pipeline.next_actions(project_id, scene) == []
    assert {key for key, state in states(pipeline, project_id, scene).items() if state == "pending"} == set()
    assert set(states(pipeline, project_id, scene).values()) <= {"done", "skipped"}


def test_run_all_reports_each_action_as_it_finishes(pipeline, project_id, kit):
    scene = pipeline.new_scene(project_id)
    reported = []

    actions = pipeline.run_all(project_id, scene, on_done=reported.append)

    assert reported == actions


def test_run_reports_each_target_and_raising_stops_the_run(pipeline, project_id, kit):
    scene = run_script(pipeline, project_id)
    reported = []

    def stop_after_first(action):
        reported.append(action)
        raise RuntimeError("stop")

    with pytest.raises(RuntimeError, match="stop"):
        pipeline.run(project_id, scene, "voice", on_done=stop_after_first)

    assert reported == [Action("voice", Target.for_shot(scene, "shot_01"))]
    assert states(pipeline, project_id, scene, "voice") == {("voice", "shot_01"): "done",
                                                           ("voice", "shot_02"): "pending"}


def test_redo_reports_each_target(pipeline, project_id, kit):
    scene = run_script(pipeline, project_id)
    reported = []

    pipeline.redo(project_id, scene, "script", on_done=reported.append)

    assert reported == [Action("script", Target.for_scene(scene))]


def test_run_next_goes_one_action_at_a_time(pipeline, project_id, kit):
    scene = pipeline.new_scene(project_id)

    first = pipeline.run_next(project_id, scene)
    second = pipeline.run_next(project_id, scene)

    assert first.step == "script"
    assert second.step != "script"
    assert len(kit.calls) == 2


def test_step_waiting_on_a_stale_dependency_is_not_ready(pipeline, project_id, kit):
    scene = run_script(pipeline, project_id)
    pipeline.set_direction(project_id, scene, "Something else happens")

    with pytest.raises(StepNotReadyError, match="script for scene 1 \\(out of date\\)"):
        pipeline.redo(project_id, scene, "voice", shot="shot_01")
    assert not any(status.ready for status in pipeline.status(project_id, scene) if status.step == "voice")

    pipeline.accept(project_id, scene, "script")
    pipeline.redo(project_id, scene, "voice", shot="shot_01")
