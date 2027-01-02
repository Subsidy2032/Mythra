"""What a message calls a step and a state: the step's label, as the pages show it, and the state in the words of the
scene page's badges, never the names the code has for them (step_label in server/production/steps/registry.py,
STATE_WORDS in server/production/states.py, made from STATE_LABELS, which GET /project-rules gives for the badges).
Messages are what an output says it waits on, and what a job says in its waiting and its error."""

from typing import get_args

import pytest

from server.production.pipeline import Blockers, NotReady, Refused, StepFailedError
from server.production.states import NEEDS_WORK, STATE_LABELS, STATE_WORDS, SlotState
from server.production.steps.registry import all_steps, step_label
from server.production.target import Action, Target

HERO = Target.for_asset("character", "hero")
SHOT_2 = Target.for_shot(1, "shot_02")
# What people call each target, as StepContext.describe would.
NAMES = {HERO: "character Hero", SHOT_2: "scene 1, Shot 2"}
# The steps a message would say otherwise by their name: those whose label isn't it.
RENAMED = sorted(name for name, step in all_steps().items() if step.LABEL.lower() != name)


def waiting_on(step_name, state) -> Blockers:
    """What holds back an output that waits on the hero's output of a step, in that state."""
    return Blockers({Action(step_name, HERO): state}, name=NAMES.__getitem__)


def test_the_steps_whose_label_isnt_their_name_include_those_of_two_words():
    assert {"reference_image", "sound_effect", "lipsync"} <= set(RENAMED)


def test_every_state_has_its_label_and_its_words():
    assert set(STATE_LABELS) == set(get_args(SlotState))
    assert STATE_WORDS == {
        "pending": "not made yet", "done": "done", "skipped": "not needed", "failed": "failed", "stale": "out of date",
    }


def test_a_step_is_said_by_its_label():
    assert step_label("lipsync") == "lip sync"
    assert step_label("lipsync", start=True) == "Lip sync"
    # A step that's gone since, such as one of a job from before an update, is said as it was named.
    assert (step_label("gone"), step_label("gone", start=True)) == ("gone", "gone")


def test_a_step_is_said_as_the_project_rules_label_it(client):
    steps = client.get("/project-rules").json()["steps"]

    assert {step["name"] for step in steps} == set(all_steps())
    assert [step["label"] for step in steps] == [step_label(step["name"], start=True) for step in steps]


def test_a_state_is_said_as_the_project_rules_label_it(client):
    states = client.get("/project-rules").json()["states"]

    assert [state["name"] for state in states] == list(get_args(SlotState))
    assert {state["name"]: state["label"] for state in states} == STATE_LABELS
    assert {state["name"]: state["label"].lower() for state in states} == STATE_WORDS


@pytest.mark.parametrize("state", NEEDS_WORK)
@pytest.mark.parametrize("name", RENAMED)
def test_what_an_output_waits_on_is_said_by_its_label_and_its_states_words(name, state):
    blockers = waiting_on(name, state)

    told = [blockers.reason, blockers.describe(SHOT_2), str(NotReady.found(Action(name, SHOT_2), blockers).error())]

    label = all_steps()[name].LABEL.lower()
    for message in told:
        assert name not in message
        assert f"{label} for character Hero ({STATE_WORDS[state]})" in message
        # The state's name in the code is only said where the badge says the same.
        assert f"({state})" not in message or STATE_WORDS[state] == state


@pytest.mark.parametrize("name", RENAMED)
def test_what_a_job_left_out_is_said_by_its_steps_label(name):
    """As it is where the sentence starts with it, and in lower case after other words."""
    label = all_steps()[name].LABEL
    not_ready = NotReady.found(Action(name, SHOT_2), waiting_on("voice", "pending"))
    refused = Refused(Action(name, SHOT_2), "scene 1, Shot 2", "It can't be drawn")

    assert [str(not_ready.error()), str(not_ready.error(mid_sentence=True))] == [
        f"{label} can't run yet: scene 1, Shot 2 waits on voice for character Hero (not made yet)",
        f"{label.lower()} can't run yet: scene 1, Shot 2 waits on voice for character Hero (not made yet)",
    ]
    assert [str(refused.error()), str(refused.error(mid_sentence=True))] == [
        f"{label} failed for scene 1, Shot 2: It can't be drawn",
        f"{label.lower()} failed for scene 1, Shot 2: It can't be drawn",
    ]


def test_the_words_a_person_reads_of_an_output_that_waits():
    blockers = waiting_on("reference_image", "stale")
    not_ready = NotReady.found(Action("keyframe", SHOT_2), blockers)

    assert blockers.reason == "Waits on reference images for character Hero (out of date)"
    assert blockers.describe(SHOT_2) == (
        "scene 1, Shot 2 waits on reference images for character Hero (out of date)"
    )
    assert str(not_ready.error()) == (
        "Keyframe can't run yet: scene 1, Shot 2 waits on reference images for character Hero (out of date)"
    )
    assert str(not_ready.error(mid_sentence=True)) == (
        "keyframe can't run yet: scene 1, Shot 2 waits on reference images for character Hero (out of date)"
    )


def test_the_words_a_person_reads_of_an_output_its_step_refuses():
    effect = Action("sound_effect", Target.for_effect(1, "shot_01", "sfx_02"))
    refused = Refused(effect, "scene 1, Shot 1, Effect 2", "It starts after its clip ends")

    assert str(refused.error()) == "Sound effects failed for scene 1, Shot 1, Effect 2: It starts after its clip ends"
    assert str(refused.error(mid_sentence=True)) == (
        "sound effects failed for scene 1, Shot 1, Effect 2: It starts after its clip ends"
    )


def test_what_a_job_left_out_is_told_in_parts_too():
    """The output and why, apart from the sentence that names both, for whoever names the output in their own words (a
    job's failure). The why is the output's own, however the sentence starts."""
    action = Action("keyframe", SHOT_2)
    blockers = waiting_on("reference_image", "pending")
    refused = Refused(action, "scene 1, Shot 2", "It can't be drawn")
    not_ready = NotReady.found(action, blockers)

    for error in (refused.error(), refused.error(mid_sentence=True)):
        assert (error.output, error.reason) == (action, "It can't be drawn")
    for error in (not_ready.error(), not_ready.error(mid_sentence=True)):
        assert (error.output, error.reason) == (action, "Waits on reference images for character Hero (not made yet)")
    # An error that's about no one output has only its sentence.
    bare = StepFailedError("The worker was stopped")
    assert (bare.output, bare.reason) == (None, None)


def test_an_output_says_what_it_lacks_by_that_steps_label(pipeline, project_id):
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")

    keyframes = {status.target.shot: status.message for status in pipeline.status(project_id, scene)
                 if status.step == "keyframe"}

    assert keyframes == {
        "shot_01": "No reference images selected for location Town",
        "shot_02": "No reference images selected for character Hero",
    }
