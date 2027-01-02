"""Workflows: their files and what they're checked for, and projects that run steps other than a film's."""

import json
import shutil
import textwrap

import pytest
from conftest import kit_project, produce, script_dict, shot, states

from server.constants.ai_platforms import ModelType
from server.paths import WORKFLOWS_DIR
from server.production import workflow as workflow_module
from server.production.pipeline import StepFailedError
from server.production.workflow import WorkflowError, load_workflows, workflow_files

# A film's scene steps; film.toml then makes the whole film (WHOLE_FILM_STEPS), which test workflows leave out.
FILM_STEPS = [
    "script", "reference_image", "voice", "keyframe", "end_frame", "video", "lipsync", "sound_effect", "ambience",
    "music", "subtitles", "assembly",
]
WHOLE_FILM_STEPS = ["film_subtitles", "film"]


def toml(steps=FILM_STEPS, sounds=None, script="", choices="", head=""):
    """A workflow file: a film's steps and sounds, unless given others."""
    sounds = {"line": "voice", "effect": "sound_effect", "ambience": "ambience", "music": "music", **(sounds or {})}
    return "\n".join([
        'name = "Test"',
        head,
        f"steps = {json.dumps(steps)}",
        "[sounds]",
        *(f'{kind} = "{maker}"' for kind, maker in sounds.items()),
        "[script]",
        textwrap.dedent(script),
        textwrap.dedent(choices),
    ])


@pytest.fixture
def workflows(tmp_path, monkeypatch):
    """A workflows directory with the film's file, which tests add workflows to with add(id, text)."""
    directory = tmp_path / "workflows"
    directory.mkdir()
    shutil.copy(WORKFLOWS_DIR / "film.toml", directory)
    monkeypatch.setattr(workflow_module, "WORKFLOWS_DIR", directory)

    def add(workflow_id, text):
        (directory / f"{workflow_id}.toml").write_text(text)
        load_workflows.cache_clear()

    yield add
    load_workflows.cache_clear()


def problems(workflows, text):
    workflows("test", text)
    with pytest.raises(WorkflowError) as error:
        workflow_files()
    return str(error.value)


# The shipped files


def test_every_shipped_workflow_and_option_is_valid():
    load_workflows.cache_clear()
    files = load_workflows(WORKFLOWS_DIR)
    assert next(iter(files)) == "film"
    for file in files.values():
        assert all(file.resolve(combination) for combination in file.combinations())


def test_only_a_film_puts_its_scenes_together_as_one():
    # A commercial's spots and a series' clips are separate, so only a film's scenes make a whole film.
    offered = {
        workflow_id: [step.NAME for step in file.resolve().steps if step.SCOPE == "project"]
        for workflow_id, file in workflow_files().items()
    }
    assert offered == {"film": WHOLE_FILM_STEPS, "commercial": [], "clip": []}


def test_a_film_runs_every_step_in_order_and_makes_each_sound_on_its_own():
    film = workflow_files()["film"].resolve()
    assert [step.NAME for step in film.steps] == [*FILM_STEPS, *WHOLE_FILM_STEPS]
    assert {kind: maker and maker.NAME for kind, maker in film.makers.items()} == {
        "line": "voice", "effect": "sound_effect", "ambience": "ambience", "music": "music",
    }
    speaking = film.speaking_step
    assert (film.picture.NAME, film.picture_sounds(), speaking and speaking.NAME) == ("video", [], "voice")


# Checking files


@pytest.mark.parametrize(("text", "problem"), [
    (toml(steps=["script", "reference_image", "video", "assembly", "dance"]),
     "steps: 'dance' isn't a step"),
    (toml(steps=[*FILM_STEPS, "music"]), "steps: 'music' is listed twice"),
    (toml(sounds={"music": "sound_effect"}), "sounds.music: sound_effect can't make it; music, video can"),
    (toml(sounds={"effect": "foley"}), "sounds.effect: 'foley' isn't a step, or 'none'"),
    (toml(steps=[name for name in FILM_STEPS if name != "keyframe"]), "steps: lipsync needs keyframe"),
    (toml(steps=["reference_image", "script", *FILM_STEPS[2:]]), "steps: script has to come before reference_image"),
    (toml(steps=["script", "reference_image", "voice", "keyframe", "subtitles",
                 *(name for name in FILM_STEPS[4:] if name != "subtitles")]),
     "steps: video has to come before subtitles"),
    (toml(sounds={"ambience": "none"}), "steps: ambience makes ambience, which another step makes or the workflow "
                                        "doesn't have; leave it out"),
    (toml(steps=[name for name in FILM_STEPS if name != "voice"], sounds={"line": "none"}),
     "steps: lipsync: it matches mouths to lines made on their own, and this workflow has none"),
    (toml(steps=[name for name in FILM_STEPS if name != "voice"]), "sounds.line: voice makes it, but isn't one of"),
    (toml(steps=["script", "reference_image", "assembly"]), "steps: one step has to make the picture, and none does"),
    (toml(script="narration = false\ndialogue = false"),
     "script: a line is narration or dialogue, and both are turned off"),
    (toml(script="dialogue = false"),
     "steps: lipsync: it matches mouths to dialogue, and this workflow's lines are all"),
    (toml(choices="""
        [choices.speed]
        label = "Speed"
        default = "fast"
        [choices.speed.options.slow]
        label = "Slow"
     """), "choices.speed.default: 'fast' isn't one of its options"),
    (toml(choices="""
        [choices.sound]
        label = "Sound"
        default = "quiet"
        [choices.sound.options.quiet]
        label = "Quiet"
        leave_out = ["foley"]
     """), "choices.sound.options.quiet.leave_out: 'foley' isn't in steps"),
    (toml(head='id = "other"'), "id: a workflow's ID is its file's name"),
    (toml(head='colour = "red"'), "test.toml: colour: Extra inputs are not permitted"),
    ("name = [", "test.toml:"),
])
def test_a_file_that_cant_run_says_why(workflows, text, problem):
    message = problems(workflows, text)
    assert message.startswith("test.toml")
    assert problem in message


def test_each_combination_of_options_is_checked(workflows):
    # Leaving out the voice for lines in the video would be fine; leaving it out alone leaves lip sync without lines.
    message = problems(workflows, toml(choices="""
        [choices.voice]
        label = "Voice"
        default = "kept"
        [choices.voice.options.kept]
        label = "Kept"
        [choices.voice.options.dropped]
        label = "Dropped"
        sounds.line = "none"
        leave_out = ["voice"]
    """))
    assert "lipsync: it matches mouths to lines made on their own, and this workflow has none (with voice = dropped)" \
        in message


def test_options_change_what_they_set(workflows):
    workflows("test", toml(choices="""
        [choices.talk]
        label = "Talk"
        default = "lines"
        [choices.talk.options.lines]
        label = "Lines"
        [choices.talk.options.silent]
        label = "Silent"
        sounds.line = "none"
        script.max_shots = 1
        leave_out = ["voice", "lipsync"]
    """))
    file = workflow_files()["test"]
    silent = file.resolve({"talk": "silent"})
    assert not silent.uses("voice") and not silent.uses("lipsync")
    assert (silent.maker("line"), silent.script.max_shots) == (None, 1)
    # An option the file doesn't offer (any more) is its choice's default.
    assert file.resolve({"talk": "whisper"}).choices == {"talk": "lines"}
    assert file.resolve({}).uses("voice")


def test_a_directory_without_the_default_workflow_is_refused(tmp_path):
    (tmp_path / "spot.toml").write_text(toml())
    with pytest.raises(WorkflowError, match=r"no film\.toml"):
        load_workflows(tmp_path)


# Projects


def test_projects_run_the_film_unless_they_choose_another(pipeline, workflows, kit, kit_catalog):
    workflows("test", toml(choices="""
        [choices.narration]
        label = "Narration"
        default = "yes"
        [choices.narration.options.yes]
        label = "Yes"
        [choices.narration.options.no]
        label = "No"
        script.narration = false
    """))
    film = pipeline.load_project(kit_project(pipeline, "Film"))
    assert (film.workflow, film.workflow_choices) == (
        "film",
        {"lines": "voice", "effects": "separate", "ambience": "separate", "narration": "yes", "keyframes": "always",
         "staging": "script"},
    )
    other = pipeline.load_project(kit_project(pipeline, "Other", workflow="test", workflow_choices={"narration": "no"}))
    assert (other.workflow, other.workflow_choices) == ("test", {"narration": "no"})

    with pytest.raises(ValueError, match="No workflow 'missing'"):
        kit_project(pipeline, "Missing", workflow="missing")
    with pytest.raises(ValueError, match="has no choice 'music'"):
        kit_project(pipeline, "Bad", workflow="test", workflow_choices={"music": "no"})
    with pytest.raises(ValueError, match="Narration has no option 'maybe'; its options are yes, no"):
        kit_project(pipeline, "Bad", workflow="test", workflow_choices={"narration": "maybe"})


NO_LIP_SYNC = toml(steps=[name for name in FILM_STEPS if name != "lipsync"])


def test_a_workflow_without_lip_sync_plays_the_videos(pipeline, workflows, kit, kit_catalog):
    workflows("test", NO_LIP_SYNC)
    project_id = kit_project(pipeline, "Plain", workflow="test")
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene)
    # The scene has no sound effects to make, and no shot ends on an end frame.
    assert {step for step, _ in states(pipeline, project_id, scene)} == (
        set(FILM_STEPS) - {"lipsync", "sound_effect", "end_frame"}
    )
    assert set(states(pipeline, project_id, scene).values()) <= {"done", "skipped"}
    assert [shot.picture_step for shot in pipeline.timeline(project_id, scene).shots] == ["video", "video"]
    with pytest.raises(ValueError, match="Lip sync isn't part of this project's workflow \\(Test\\)"):
        pipeline.run(project_id, scene, "lipsync")


def test_without_keyframes_the_video_starts_from_its_description(pipeline, workflows, kit, kit_catalog):
    workflows("test", toml(steps=[name for name in FILM_STEPS if name not in ("keyframe", "end_frame", "lipsync")]))
    project_id = kit_project(pipeline, "No keyframes", workflow="test")
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene)
    assert [request.first_frame for request in kit.calls_of(ModelType.VIDEO)] == [None, None]
    assert "first_frame" not in kit.calls_of(ModelType.TEXT)[0]
    assert set(states(pipeline, project_id, scene).values()) <= {"done", "skipped"}


def test_a_workflow_without_lines_or_sound_only_pictures_the_scene(pipeline, workflows, kit, kit_catalog):
    workflows("test", toml(
        steps=["script", "reference_image", "keyframe", "video", "subtitles", "assembly"],
        sounds={"line": "none", "effect": "none", "ambience": "none", "music": "none"},
    ))
    project_id = kit_project(pipeline, "Silent", workflow="test")
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(
        shots=[shot("The town at dawn", location="town"), shot("The hero walks", characters=["hero"])],
    ))
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene)
    [prompt] = kit.calls_of(ModelType.TEXT)
    for field in ('"line"', '"sounds"', '"music"', '"ambience"', "The project's own audio"):
        assert field not in prompt
    assert "with no spoken lines" in prompt
    assert states(pipeline, project_id, scene)[("assembly", None)] == "done"
    # The clips are as long as the script plans, with nothing said to fit.
    assert pipeline.scene_length(project_id, scene).shots == {"shot_01": 4, "shot_02": 4}


ONE_SHOT = toml(script="max_shots = 1")


def test_a_one_shot_workflow_asks_for_one_shot_and_refuses_more(pipeline, workflows, kit, kit_catalog):
    workflows("test", ONE_SHOT)
    project_id = kit_project(pipeline, "Clip", workflow="test")
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(
        shots=[shot("The hero looks up", characters=["hero"], location="town", line="I'm home.", speaker="hero",
                    line_kind="dialogue")],
    ))
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene, marked=True)

    [prompt] = kit.calls_of(ModelType.TEXT)
    assert "Tell the scene in a single shot, a continuous clip without cuts, with at most one spoken line." in prompt
    assert states(pipeline, project_id, scene)[("assembly", None)] == "done"

    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict())
    with pytest.raises(StepFailedError, match="The script has 2 shots, and this workflow's scenes have at most one"):
        pipeline.redo(project_id, scene, "script")


def test_choosing_other_options_puts_scripts_written_for_others_out_of_date(pipeline, workflows, kit, kit_catalog):
    project_id = kit_project(pipeline, "Narrated")
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    assert states(pipeline, project_id, scene, "script") == {("script", None): "done"}

    pipeline.set_workflow(project_id, "film", {"narration": "no"})
    assert states(pipeline, project_id, scene, "script") == {("script", None): "stale"}
    pipeline.set_workflow(project_id, "film", {"narration": "yes"})
    assert states(pipeline, project_id, scene, "script") == {("script", None): "done"}

    pipeline.set_workflow(project_id, "film", {"narration": "no"})
    # The default script has a narrated shot.
    with pytest.raises(StepFailedError, match=r"Shot 1's line is narration, and this workflow has none"):
        pipeline.redo(project_id, scene, "script")
    assert "There's no narrator" in kit.calls_of(ModelType.TEXT)[-1]


def test_takes_of_steps_left_out_come_back_with_them(pipeline, workflows, kit, kit_catalog):
    workflows("test", NO_LIP_SYNC)
    project_id = kit_project(pipeline, "Switch")
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene, marked=True)
    lip_synced = states(pipeline, project_id, scene, "lipsync")

    pipeline.set_workflow(project_id, "test")
    assert states(pipeline, project_id, scene, "lipsync") == {}
    # The scene now plays the videos, so it's put together again.
    assert states(pipeline, project_id, scene)[("assembly", None)] == "stale"

    pipeline.set_workflow(project_id, "film")
    assert states(pipeline, project_id, scene, "lipsync") == lip_synced
    assert states(pipeline, project_id, scene)[("assembly", None)] == "done"


def test_messages_say_what_the_workflow_calls_a_scene(pipeline, kit, kit_catalog):
    from server.production.pipeline import StepNotReadyError
    from server.production.steps.base_step import StepError

    project_id = kit_project(pipeline, "Bumpers", workflow="clip")
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots=[shot("The town at dawn")]))
    scene = pipeline.new_scene(project_id)
    with pytest.raises(StepError, match=r"^Clip 1 has no script yet$"):
        pipeline.timeline(project_id, scene)

    pipeline.run(project_id, scene, "script")
    with pytest.raises(StepNotReadyError, match="clip 1, Shot 1 waits on"):
        pipeline.run(project_id, scene, "video")
    [prompt] = kit.calls_of(ModelType.TEXT)
    assert prompt.startswith("You are writing the next clip of a series.")


def test_a_voice_over_campaign_writes_and_voices_lines_over_the_picture(pipeline, kit, kit_catalog):
    project_id = kit_project(pipeline, "Fizz", workflow="commercial", workflow_choices={"speech": "voice_over"})
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict(shots=[
        shot("The can on ice", location="town", line="Fizz. Cold as it gets."),
        shot("The hero drinks", characters=["hero"], location="town", line="Ahh.", speaker="hero"),
    ]))
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene)
    [prompt] = kit.calls_of(ModelType.TEXT)
    assert prompt.startswith("You are writing the next spot of a campaign.")
    assert "Every line is a voice-over" in prompt
    # No lip sync: nothing is said on screen. The hero's line is still in his voice.
    assert "lipsync" not in {step for step, _ in states(pipeline, project_id, scene)}
    assert set(states(pipeline, project_id, scene).values()) <= {"done", "skipped"}
    assert len(kit.calls_of(ModelType.SPEECH)) == 2

    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script_dict())
    with pytest.raises(StepFailedError, match="line is dialogue, and this workflow has only voice-over"):
        pipeline.redo(project_id, scene, "script")
