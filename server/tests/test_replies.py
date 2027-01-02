"""A text model's reply that can't be used: what the person is told and what the log gets (invalid_reply and json_reply
in server/production/steps/base_step.py)."""

import json
import logging

import pydantic
import pytest
from conftest import script_dict, shot

from server.constants.ai_platforms import ModelType
from server.logs import ROOT_LOGGER, JsonFormatter, TextFormatter
from server.production.failures import Failure, failure_of
from server.production.models import Script, Shot
from server.production.pipeline import StepFailedError
from server.production.staging import Set, Staging
from server.production.steps.base_step import NAME_CHARACTERS, StepError, invalid_reply

INVALID = "The model's script isn't valid: "
# What only the library's own account of a reply has: what was written, the kind of problem and where to read of it.
THE_LIBRARYS = ("[type=", "input_value", "errors.pydantic.dev", "validation error")

HERO = {"id": "hero", "name": "Hero", "description": "A tired traveller"}
THE_HERO = HERO | {"id": "The Hero"}
BOX = {"name": "bar", "size": [1, 1, 1], "center": [0, 0, 0], "colour": "#806040"}
ROOM = {"room": {"width": 4.0, "depth": 5.0, "height": 3.0}}
NEON = {"name": "Neon", "wall": "back", "at": [0, 1, 0], "size": [1, 1], "crop": [0.1, 0, 0.8, 1]}
CAMERA = {"position": [0, 1, 0], "look_at": [1, 1, 1]}
ENTRIES = {"shots": "Shot", "sounds": "effect", "new_characters": "new character", "new_props": "new prop"}


@pytest.fixture
def logged(caplog):
    caplog.set_level(logging.INFO, logger=ROOT_LOGGER)
    return caplog


def records(caplog, message):
    return [record for record in caplog.records if record.getMessage() == message]


def write_script(pipeline, project_id, kit, reply: str) -> tuple[int, StepFailedError]:
    """Scene 1 once its script was asked for and the text model answered reply, which can't be used; and the run's
    failure."""
    scene = pipeline.new_scene(project_id)
    kit.handlers[ModelType.TEXT] = lambda prompt: reply
    with pytest.raises(StepFailedError) as failed:
        pipeline.run(project_id, scene, "script")
    return scene, failed.value


def problems_of(model: type[pydantic.BaseModel], data) -> pydantic.ValidationError:
    with pytest.raises(pydantic.ValidationError) as refused:
        model.model_validate(data)
    return refused.value


@pytest.mark.parametrize(("reply", "told", "logged_words"), [
    pytest.param(script_dict(shots=[{"camera": "Wide"}]), "Shot 1's visual is missing",
                 "shots.0.visual: Field required", id="a-field-left-out"),
    pytest.param(script_dict(shots=[shot(), shot(seconds="five")]), "Shot 2's seconds isn't a number",
                 "shots.1.seconds: Input should be a valid number, unable to parse string as a number",
                 id="a-wrong-type"),
    pytest.param(script_dict(shots=[shot(seconds=float("inf"))]), "Shot 1's seconds isn't a number",
                 "shots.0.seconds: Input should be a finite number", id="a-number-that-isnt-finite"),
    pytest.param(script_dict(shots=[shot(mood="tense")]), "Shot 1 has a field it doesn't take, 'mood'",
                 "shots.0.mood: Extra inputs are not permitted", id="an-extra-field"),
    pytest.param(script_dict(new_characters=[THE_HERO]), "new character 1's id isn't written as it has to be",
                 "new_characters.0.id: String should match pattern '^[a-z0-9][a-z0-9_-]*$'",
                 id="an-id-that-cant-be-one"),
    pytest.param(script_dict(shots=[shot(seconds=0)]), "Shot 1's seconds has to be more than 0",
                 "shots.0.seconds: Input should be greater than 0", id="past-a-limit"),
    pytest.param({"shots": [{"camera": "Wide", "seconds": "five", "mood": "tense"}], "new_characters": [THE_HERO]},
                 "summary is missing; Shot 1's visual is missing; and 3 more problems",
                 "summary: Field required; shots.0.visual: Field required; shots.0.seconds: Input should be a valid "
                 "number, unable to parse string as a number; shots.0.mood: Extra inputs are not permitted; "
                 "new_characters.0.id: String should match pattern '^[a-z0-9][a-z0-9_-]*$'", id="several"),
])
def test_a_script_that_isnt_valid_says_where_and_whats_wrong_and_the_log_has_the_librarys_words(
    pipeline, project_id, kit, logged, reply, told, logged_words
):
    scene, failed = write_script(pipeline, project_id, kit, json.dumps(reply))

    assert str(failed) == f"Script failed for scene 1: {INVALID}{told}"
    slot = pipeline.slot(project_id, scene, "script")
    assert (slot.takes, slot.error) == ([], INVALID + told)
    [status] = [s for s in pipeline.status(project_id, scene) if s.step == "script"]
    assert (status.state, status.ready, status.message) == ("failed", True, INVALID + told)
    # A problem with the project, as the person's is: a warning, with nothing to look up.
    [step] = records(logged, "step failed")
    assert (step.levelno, step.fields["error"]) == (logging.WARNING, INVALID + logged_words)
    assert not step.exc_info and "ref" not in step.fields
    for said in (slot.error, step.fields["error"]):
        assert not [words for words in THE_LIBRARYS if words in said]


@pytest.mark.parametrize(("reply", "stopped"), [
    pytest.param('Here is the script:\n{"summary": "S", "shots": []}', "Expecting value: line 1 column 1 (char 0)",
                 id="words-before-it"),
    pytest.param('{"summary": "S", "shots": [{"visual": "V"', "Expecting ',' delimiter: line 1 column 42 (char 41)",
                 id="cut-off"),
])
def test_a_script_that_isnt_json_says_only_that_and_the_log_says_where_the_reading_stopped(
    pipeline, project_id, kit, logged, reply, stopped
):
    scene, failed = write_script(pipeline, project_id, kit, reply)

    assert str(failed) == "Script failed for scene 1: The model's script isn't JSON"
    slot = pipeline.slot(project_id, scene, "script")
    assert (slot.takes, slot.error) == ([], "The model's script isn't JSON")
    [step] = records(logged, "step failed")
    assert (step.levelno, step.fields["error"]) == (logging.WARNING, f"The model's script isn't JSON: {stopped}")
    assert not step.exc_info and "ref" not in step.fields


def test_what_the_model_wrote_isnt_repeated_and_a_name_it_gave_is_cut_short(pipeline, project_id, kit, logged):
    # A field's name the model made up, with a terminal's escape in it, and a value as long as a reply can be.
    name = "mood\x1b[2J" + "x" * 500
    reply = script_dict(shots=[shot(seconds="five" * 1000, **{name: "tense\x07" * 800})])

    scene, _ = write_script(pipeline, project_id, kit, json.dumps(reply))

    kept = name[:NAME_CHARACTERS] + "[468 more]"
    error = pipeline.slot(project_id, scene, "script").error
    assert error == f"{INVALID}Shot 1's seconds isn't a number; Shot 1 has a field it doesn't take, {kept!r}"
    assert "\x1b" not in error and "'mood\\x1b[2Jxxx" in error
    [step] = records(logged, "step failed")
    assert step.fields["error"] == (
        f"{INVALID}shots.0.seconds: Input should be a valid number, unable to parse string as a number; "
        f"shots.0.{kept}: Extra inputs are not permitted"
    )
    # Whatever writes the line writes the name's escape out, as it does any field's.
    for line in (TextFormatter().format(step), JsonFormatter().format(step)):
        assert "\x1b" not in line and "fivefive" not in line and "tense" not in line and len(line) < 600


def test_a_reply_with_many_problems_tells_the_first_and_counts_the_rest():
    error = problems_of(Script, {"summary": "S", "shots": [{"camera": "Wide"} for _ in range(30)]})

    failure = invalid_reply("script", error, {"shots": "Shot"})

    assert str(failure) == INVALID + "Shot 1's visual is missing; Shot 2's visual is missing; and 28 more problems"
    places = "; ".join(f"shots.{place}.visual: Field required" for place in range(10))
    assert failure.detail == f"{INVALID}{places}; and 20 more"


def test_one_problem_more_than_is_told_is_counted_as_one():
    error = problems_of(Script, {"shots": [{"camera": "Wide"}], "music": []})

    assert str(invalid_reply("script", error, ENTRIES)) == (
        INVALID + "summary is missing; music isn't a JSON object; and 1 more problem"
    )


@pytest.mark.parametrize(("model", "data", "told"), [
    (Script, script_dict() | {"music": {}}, "music.needed is missing"),
    (Script, [], "it isn't a JSON object"),
    (Script, script_dict() | {"mood": "tense"}, "it has a field it doesn't take, 'mood'"),
    (Script, script_dict(shots=[shot(line_kind="shout")]), "Shot 1's line_kind has to be 'narration' or 'dialogue'"),
    (Script, script_dict(shots=[shot(keyframe="perhaps")]), "Shot 1's keyframe isn't true or false"),
    (Script, script_dict(shots=[shot(props="lamp")]), "Shot 1's props isn't a list"),
    (Script, script_dict(shots=[shot(characters=["hero", 7])]), "Shot 1's characters 2 isn't text"),
    (Script, script_dict() | {"new_props": [HERO | {"id": "p" * 70}]}, "new prop 1's id is longer than 64 characters"),
    (Script, script_dict(new_characters=[HERO | {"seed": 1.5}]), "new character 1's seed isn't a whole number"),
    (Script, script_dict(shots=[shot(sounds=[{"description": "A bang", "start_seconds": -1, "duration_seconds": 1}])]),
     "Shot 1's effect 1's start_seconds has to be at least 0"),
    # A name the model gave, where the script takes any: quoted, as it isn't one of the script's own.
    (Script, script_dict(shots=[shot(images={"The Hero": ["Side View"]})]),
     "Shot 1's images.'The Hero' 1 isn't written as it has to be"),
    (Script, script_dict(shots=[shot(images={"hero": "side"})]), "Shot 1's images.hero isn't a list"),
    (Set, ROOM | {"shapes": [BOX | {"name": ""}]}, "shape 1's name is too short"),
    (Set, ROOM | {"shapes": [BOX | {"size": [1, 1]}]}, "shape 1's size 3 is missing"),
    (Set, ROOM | {"shapes": [BOX | {"size": [1, 1, 1, 1]}]}, "shape 1's size has more than 3 entries"),
    (Set, ROOM | {"shapes": [BOX | {"size": [1, 1, 0]}]}, "shape 1's size 3 has to be more than 0"),
    (Set, ROOM | {"signs": [NEON] * 41}, "signs has more than 40 entries"),
    # A kind of problem without words of its own.
    (Script, script_dict(new_characters=[HERO | {"voice_sample": {
        "media_key": "k", "content_hash": "h", "duration_seconds": 1, "consent_by": "me", "consent_at": "yesterday",
    }}]), "new character 1's voice_sample.consent_at can't be used"),
    # A record's own rule says what's wrong in its own words.
    (Set, ROOM | {"signs": [NEON | {"crop": [0.9, 0, 0.8, 1]}]},
     "sign 1: The sign 'Neon' is cut from outside its image"),
    (Set, ROOM | {"signs": [NEON, NEON]}, "Two signs are named 'Neon'"),
    (Staging, {"location": "town", "shots": {"shot_02": {"camera": CAMERA | {"look_at": [0, 1, 0]}}}},
     "shots.shot_02.camera: A camera has to look at a point away from it"),
    # A mapping's key that can't be one is told by the key, without the library's mark for it.
    (Staging, {"location": "town", "shots": {"Shot 2": {"camera": CAMERA}}},
     "shots.'Shot 2' isn't written as it has to be"),
    (Staging, {"location": "town", "shots": {"shot_02": {"camera": CAMERA, "doing": {"The Hero": "waits"}}}},
     "shots.shot_02.doing.'The Hero' isn't written as it has to be"),
])
def test_each_kind_of_problem_in_its_place(model, data, told):
    entries = ENTRIES | {"shapes": "shape", "signs": "sign"}

    failure = invalid_reply("reply", problems_of(model, data), entries)

    assert str(failure) == f"The model's reply isn't valid: {told}"
    assert failure.detail and not [words for words in THE_LIBRARYS if words in str(failure) + failure.detail]


def choices(schema) -> list[list]:
    """Every place in a JSON schema that takes one of several kinds of value, as the kinds that aren't null."""
    if isinstance(schema, list):
        return [found for inner in schema for found in choices(inner)]
    if not isinstance(schema, dict):
        return []
    here = [[kind for kind in schema[key] if kind != {"type": "null"}] for key in ("anyOf", "oneOf") if key in schema]
    return here + choices(list(schema.values()))


@pytest.mark.parametrize("model", [Script, Set, Staging])
def test_a_problems_place_has_only_the_replys_own_names(model):
    # Where a field takes one of several kinds of value, pydantic puts its own name for each kind it tried into the
    # problem's place ("list[str]", a class's name), which invalid_reply would tell as a name the model gave. No
    # record a reply is read as has such a field; one that gets one needs those names left out of the place first.
    assert [kinds for kinds in choices(model.model_json_schema()) if len(kinds) > 1] == []


def test_a_part_of_a_reply_is_told_by_where_it_sits_in_the_reply():
    error = problems_of(Shot, shot(seconds="five"))

    failure = invalid_reply("change", error, ENTRIES, within=("shots", 1))

    assert str(failure) == "The model's change isn't valid: Shot 2's seconds isn't a number"
    assert failure.detail == (
        "The model's change isn't valid: shots.1.seconds: Input should be a valid number, unable to parse string as a "
        "number"
    )


def test_a_steps_words_for_the_log_go_to_the_log():
    assert failure_of(StepError("Told", detail="Logged")) == Failure("Told", "Logged", None, True)
    assert failure_of(StepError("Told")) == Failure("Told", "Told", None, True)
    assert str(StepError("Told", detail="Logged")) == "Told"
