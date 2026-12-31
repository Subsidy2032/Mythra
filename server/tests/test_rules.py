"""A project's rules, which every script keeps to (Project.rules), and changing a script's shots by describing the
change, or to keep them to the rules (Pipeline.change_take for the script)."""

import json
import logging

import pytest
from conftest import produce, script_dict, shot, states
from test_replies import logged, records  # noqa: F401 (a fixture)

from server.constants.ai_platforms import ModelType
from server.production.models import MAX_RULE_CHARS, MAX_RULES, Script, TakeInput
from server.production.pipeline import StepFailedError
from server.production.target import Action, Target

SEATING = "At the table, Mara sits at the head and the hero on her left."


@pytest.fixture
def produced(pipeline, project_id):
    """Scene 1, made whole with the default script: the town, then the hero saying a line."""
    scene = pipeline.new_scene(project_id)
    produce(pipeline, project_id, scene, marked=True)
    return scene


def change_script(pipeline, project_id, scene, take, words="", *, shots=None, keep_as_rule=False):
    """Change a take of the scene's script, as a change job does."""
    action = pipeline.change_action(
        project_id, scene, "script", take, change=words, shots=shots, keep_as_rule=keep_as_rule
    )
    pipeline.change_take(project_id, scene, action, take=take, change=words, shots=shots, keep_as_rule=keep_as_rule)


def replies(kit, reply: dict) -> None:
    """The text model replies with reply, as JSON."""
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(reply)


def script(pipeline, project_id, scene, take=None) -> dict:
    slot = pipeline.slot(project_id, scene, "script")
    return slot.take(take or slot.selected).content


HERO_AT_THE_TABLE = shot(
    "The hero sits on Mara's left and looks up", characters=["hero"], location="town", line="I'm home.",
    speaker="hero", line_kind="dialogue", first_frame="The hero at the table, on Mara's left",
)


# The rules


def test_rules_are_kept_trimmed_and_in_order(pipeline, project_id):
    assert pipeline.set_rules(project_id, ["  Mara never smiles. ", SEATING]) == ["Mara never smiles.", SEATING]
    assert pipeline.load_project(project_id).rules == ["Mara never smiles.", SEATING]


@pytest.mark.parametrize(("rules", "message"), [
    (["  "], "A rule can't be empty"),
    ([SEATING, f" {SEATING}"], "is given twice"),
    (["x" * (MAX_RULE_CHARS + 1)], f"Rule 1 is longer than {MAX_RULE_CHARS} characters"),
    ([str(n) for n in range(MAX_RULES + 1)], f"at most {MAX_RULES} rules"),
])
def test_rules_that_cant_be_kept_are_refused(pipeline, project_id, rules, message):
    pipeline.set_rules(project_id, ["Mara never smiles."])
    with pytest.raises(ValueError, match=message):
        pipeline.set_rules(project_id, rules)
    assert pipeline.load_project(project_id).rules == ["Mara never smiles."]


def test_the_script_keeps_to_the_rules_and_records_them(pipeline, project_id, kit):
    pipeline.set_rules(project_id, ["Mara never smiles.", SEATING])
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")

    [prompt] = kit.calls_of(ModelType.TEXT)
    assert f"Rules every shot must keep to:\n1. Mara never smiles.\n2. {SEATING}\n" in prompt
    assert "The pictures are drawn from each shot's visual, first_frame and last_frame alone" in prompt
    assert script(pipeline, project_id, scene)["rules"] == ["Mara never smiles.", SEATING]


def test_a_project_without_rules_asks_for_none(pipeline, project_id, kit):
    pipeline.run(project_id, pipeline.new_scene(project_id), "script")

    [prompt] = kit.calls_of(ModelType.TEXT)
    assert "Rules every shot" not in prompt and "keeps to each of the project's rules" not in prompt


def test_new_rules_leave_scripts_written_before_as_they_are(pipeline, project_id, produced):
    pipeline.set_rules(project_id, [SEATING])

    assert "stale" not in states(pipeline, project_id, produced).values()
    assert script(pipeline, project_id, produced)["rules"] == []


def test_an_edit_by_hand_keeps_the_rules_of_the_take_in_use(pipeline, project_id, kit):
    pipeline.set_rules(project_id, [SEATING])
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    pipeline.set_rules(project_id, [SEATING, "Mara never smiles."])

    edited = {**script(pipeline, project_id, scene), "summary": "Edited", "rules": ["Mara never smiles."]}
    pipeline.edit_script(project_id, scene, Script.model_validate(edited))

    assert script(pipeline, project_id, scene)["rules"] == [SEATING]


# Changing the script's shots


def test_a_change_rewrites_only_the_chosen_shots_and_keeps_their_ids(pipeline, project_id, kit, produced):
    before = script(pipeline, project_id, produced)
    replies(kit, {"shots": [{"number": 2, **HERO_AT_THE_TABLE}]})
    kit.calls.clear()

    change_script(pipeline, project_id, produced, 1, " Seat the hero on Mara's left ", shots=["shot_02"])

    [prompt] = kit.calls_of(ModelType.TEXT)
    assert "The change to make: Seat the hero on Mara's left\nRewrite only shot 2 to make it" in prompt
    # The model sees the script as it writes one, without IDs.
    assert '"visual": "The town at dawn"' in prompt and '"shot_01"' not in prompt
    slot = pipeline.slot(project_id, produced, "script")
    new = slot.takes[-1]
    assert (slot.selected, new.source, new.prompt, new.seed, new.model) == (
        2, "changed", prompt, None, "kit/kit-text",
    )
    assert new.inputs == [TakeInput(output="script", take=1)]
    after = new.content
    assert after["shots"][0] == before["shots"][0]
    assert [each["id"] for each in after["shots"]] == ["shot_01", "shot_02"]
    assert after["shots"][1]["visual"] == HERO_AT_THE_TABLE["visual"]
    assert after["summary"] == before["summary"]
    # Only what's made from the rewritten shot's words goes stale; its line is as it was.
    stale = {key for key, state in states(pipeline, project_id, produced).items() if state == "stale"}
    assert {("keyframe", "shot_02"), ("video", "shot_02")} <= stale
    assert not {key for key in stale if key[1] == "shot_01"} and ("voice", "shot_02") not in stale
    assert states(pipeline, project_id, produced, "script") == {("script", None): "done"}


def test_a_shot_keeps_its_sound_effects_ids_by_their_place(pipeline, project_id, kit):
    sounds = [{"description": "A door slams", "start_seconds": 0.5, "duration_seconds": 1.0}]
    replies(kit, script_dict([shot("A door", location="town", sounds=sounds)]))
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")
    rewritten = [
        {"description": "A door creaks", "start_seconds": 0.5, "duration_seconds": 1.0},
        {"description": "A dog barks", "start_seconds": 1.0, "duration_seconds": 1.0},
    ]
    replies(kit, {"shots": [{"number": 1, **shot("A door", location="town", sounds=rewritten)}]})

    change_script(pipeline, project_id, scene, 1, "A creak, and a dog")

    assert [each["id"] for each in script(pipeline, project_id, scene)["shots"][0]["sounds"]] == ["sfx_01", "sfx_02"]


def test_a_rewritten_shot_matches_an_earlier_one_by_its_number(pipeline, project_id, kit, produced):
    replies(kit, {"shots": [{"number": 2, **HERO_AT_THE_TABLE, "match_shot": 1}]})

    change_script(pipeline, project_id, produced, 1, "Match the first shot", shots=["shot_02"])

    assert script(pipeline, project_id, produced)["shots"][1]["match_shot"] == "shot_01"


def test_a_change_without_words_keeps_the_shots_to_the_rules(pipeline, project_id, kit, produced):
    pipeline.set_rules(project_id, [SEATING])
    replies(kit, {"shots": [{"number": 2, **HERO_AT_THE_TABLE}]})
    kit.calls.clear()

    change_script(pipeline, project_id, produced, 1)

    [prompt] = kit.calls_of(ModelType.TEXT)
    assert f"1. {SEATING}" in prompt
    assert "Make the shots keep to the project's rules.\nRewrite every shot to make it, and keep them" in prompt
    # Every shot was checked against the rules, so the script keeps to them now.
    assert script(pipeline, project_id, produced)["rules"] == [SEATING]


def test_a_change_needs_words_without_rules(pipeline, project_id, produced):
    with pytest.raises(ValueError, match="Describe the change to make"):
        pipeline.change_action(project_id, produced, "script", 1, change="  ")


def test_a_change_kept_as_a_rule_is_added_to_the_rules_first(pipeline, project_id, kit, produced):
    pipeline.set_rules(project_id, ["Mara never smiles."])
    replies(kit, {"shots": [{"number": 2, **HERO_AT_THE_TABLE}]})
    kit.calls.clear()

    change_script(pipeline, project_id, produced, 1, SEATING, shots=["shot_02"], keep_as_rule=True)

    [prompt] = kit.calls_of(ModelType.TEXT)
    assert f"1. Mara never smiles.\n2. {SEATING}\n" in prompt
    assert pipeline.load_project(project_id).rules == ["Mara never smiles.", SEATING]
    # Shot 1 wasn't checked against the rules, so the script keeps to those it was written with.
    assert script(pipeline, project_id, produced)["rules"] == []


def test_a_rule_already_kept_isnt_added_twice(pipeline, project_id, kit, produced):
    pipeline.set_rules(project_id, [SEATING])
    replies(kit, {"shots": []})

    change_script(pipeline, project_id, produced, 1, SEATING, keep_as_rule=True)

    assert pipeline.load_project(project_id).rules == [SEATING]


@pytest.mark.parametrize(("arguments", "error", "message"), [
    ({"shots": ["shot_09"]}, ValueError, "The script has no shot 'shot_09'"),
    ({"shots": []}, ValueError, "Choose the shots to change"),
    ({"take": 7}, LookupError, "The script of scene 1 has no take 7"),
    ({"keep_as_rule": True, "change": " "}, ValueError, "Describe the rule to keep"),
    ({"keep_as_rule": True, "change": "x" * (MAX_RULE_CHARS + 1)}, ValueError, "shorten it to keep it as one"),
    ({"references": [TakeInput(output="keyframe/shot_01", take=1)]}, ValueError, "words alone"),
])
def test_script_changes_that_cant_be_made_are_refused(pipeline, project_id, produced, arguments, error, message):
    arguments = {"take": 1, "change": "Brighter", **arguments}
    with pytest.raises(error, match=message):
        pipeline.change_action(project_id, produced, "script", arguments.pop("take"), **arguments)


@pytest.mark.parametrize(("reply", "message"), [
    ({"shots": [{"number": 1, **shot("Somewhere else", location="town")}]}, "rewrites Shot 1, which it wasn't asked"),
    ({"shots": [{"number": 5, **shot("Later", location="town")}]}, "by number 5, which isn't in the script"),
    ({"shots": [{"number": 2, **shot("Who?", characters=["ghost"], location="town")}]}, "unknown characters: ghost"),
    ({"scenes": []}, "isn't a JSON object with shots"),
])
def test_a_reply_that_cant_be_used_leaves_the_script_and_rules_as_they_were(
    pipeline, project_id, kit, produced, reply, message
):
    replies(kit, reply)

    with pytest.raises(StepFailedError, match=message):
        change_script(pipeline, project_id, produced, 1, SEATING, shots=["shot_02"], keep_as_rule=True)

    slot = pipeline.slot(project_id, produced, "script")
    assert (len(slot.takes), slot.selected) == (1, 1)
    assert pipeline.load_project(project_id).rules == []


@pytest.mark.parametrize(("reply", "told", "logged_words"), [
    pytest.param({"shots": [{"number": 2, **shot("Later", location="town", seconds="five")}]},
                 "Shot 2's seconds isn't a number",
                 "shots.1.seconds: Input should be a valid number, unable to parse string as a number",
                 id="a-rewritten-shot"),
    pytest.param({"shots": [], "new_characters": [{"id": "The Ghost", "name": "Ghost", "description": "Pale"}]},
                 "new character 1's id isn't written as it has to be",
                 "new_characters.0.id: String should match pattern '^[a-z0-9][a-z0-9_-]*$'", id="a-new-entry"),
])
def test_a_changed_shot_that_isnt_valid_says_where_and_the_log_has_the_rest(
    pipeline, project_id, kit, produced, logged, reply, told, logged_words  # noqa: F811 (the fixture)
):
    replies(kit, reply)

    with pytest.raises(StepFailedError) as failed:
        change_script(pipeline, project_id, produced, 1, SEATING, shots=["shot_02"], keep_as_rule=True)

    invalid = "The model's change isn't valid: "
    assert str(failed.value) == f"Changing take 1 of the script for scene 1 failed: {invalid}{told}"
    assert (failed.value.output, failed.value.reason) == (Action("script", Target.for_scene(produced)), invalid + told)
    [change] = records(logged, "take change failed")
    assert (change.levelno, change.fields["error"]) == (logging.WARNING, invalid + logged_words)
    assert not change.exc_info and "ref" not in change.fields
    slot = pipeline.slot(project_id, produced, "script")
    assert (len(slot.takes), slot.selected) == (1, 1)
    assert pipeline.load_project(project_id).rules == []


def test_a_rewritten_shot_can_bring_new_entries_to_the_bible(pipeline, project_id, kit, produced):
    ghost = {"id": "ghost", "name": "Ghost", "description": "A pale figure"}
    replies(kit, {"shots": [{"number": 2, **shot("A ghost", characters=["ghost"], location="town")}],
                  "new_characters": [ghost]})

    change_script(pipeline, project_id, produced, 1, "Add a ghost", shots=["shot_02"])

    assert pipeline.load_project(project_id).character("ghost").name == "Ghost"


# The API


def test_api_rules(client, project_id):
    put = client.put(f"/projects/{project_id}/rules", json={"rules": [f" {SEATING}"]})
    assert (put.status_code, put.json()) == (200, [SEATING])
    assert client.get(f"/projects/{project_id}").json()["rules"] == [SEATING]
    assert client.put(f"/projects/{project_id}/rules", json={"rules": [""]}).status_code == 400
    rules = client.get("/project-rules").json()
    assert (rules["max_rules"], rules["max_rule_chars"]) == (MAX_RULES, MAX_RULE_CHARS)


def test_api_script_change(client, pipeline, project_id, kit, worker, produced):
    replies(kit, {"shots": [{"number": 2, **HERO_AT_THE_TABLE}]})
    url = f"/projects/{project_id}/scenes/{produced}/slots/script/changes"

    job = client.post(url, json={"take": 1, "change": SEATING, "shots": ["shot_02"], "keep_as_rule": True})

    assert job.status_code == 202
    assert {key: job.json()[key] for key in ("kind", "step", "take", "change", "shots", "keep_as_rule")} == {
        "kind": "change_take", "step": "script", "take": 1, "change": SEATING, "shots": ["shot_02"],
        "keep_as_rule": True,
    }
    worker.run_once()
    assert client.get(f"/jobs/{job.json()['id']}").json()["status"] == "succeeded"
    assert pipeline.slot(project_id, produced, "script").selected == 2
    assert pipeline.load_project(project_id).rules == [SEATING]
    # The project has a rule now, so a change without words keeps the shots to it; anything else needs words.
    assert client.post(url, json={"take": 2, "shots": ["shot_02"]}).status_code == 202
    keyframe = f"/projects/{project_id}/scenes/{produced}/slots/keyframe/changes"
    assert client.post(keyframe, params={"shot": "shot_02"}, json={"take": 1}).status_code == 400


def test_api_scenes_say_which_rules_their_scripts_were_written_with(client, pipeline, project_id, produced):
    pipeline.set_rules(project_id, [SEATING])
    later = pipeline.new_scene(project_id)
    pipeline.run(project_id, later, "script")
    pipeline.new_scene(project_id)

    def scripts():
        return [scene["script"] for scene in client.get(f"/projects/{project_id}/scenes").json()]

    assert scripts() == [
        {"take": 1, "state": "done", "rules": []}, {"take": 1, "state": "done", "rules": [SEATING]}, None,
    ]
    pipeline.set_direction(project_id, produced, "At dusk")
    assert scripts()[0] == {"take": 1, "state": "stale", "rules": []}


def test_a_change_that_fails_leaves_the_other_scenes_to_be_changed(
    client, pipeline, project_id, kit, worker, produced
):
    later = pipeline.new_scene(project_id)
    pipeline.run(project_id, later, "script")
    pipeline.set_rules(project_id, [SEATING])
    jobs = [
        client.post(f"/projects/{project_id}/scenes/{scene}/slots/script/changes", json={"take": 1}).json()["id"]
        for scene in (produced, later)
    ]

    replies(kit, {"scenes": []})
    worker.run_once()
    replies(kit, {"shots": [{"number": 2, **HERO_AT_THE_TABLE}]})
    worker.run_once()

    assert [client.get(f"/jobs/{job}").json()["status"] for job in jobs] == ["failed", "succeeded"]
    assert [script(pipeline, project_id, scene)["rules"] for scene in (produced, later)] == [[], [SEATING]]


def edited_by_hand(pipeline, project_id, scene):
    content = script(pipeline, project_id, scene)
    content["summary"] = "The hero leaves town."
    pipeline.edit_script(project_id, scene, Script.model_validate(content))


def directed_anew(pipeline, project_id, scene):
    pipeline.set_direction(project_id, scene, "At dusk")


@pytest.mark.parametrize(("meanwhile", "reason"), [
    (edited_by_hand, "take 2 is in use now"),
    (directed_anew, "it's out of date now, so it has to be written again"),
])
def test_a_change_only_while_current_leaves_a_script_that_moved_on_as_it_is(
    client, pipeline, project_id, kit, worker, produced, meanwhile, reason
):
    pipeline.set_rules(project_id, [SEATING])
    url = f"/projects/{project_id}/scenes/{produced}/slots/script/changes"
    job = client.post(url, json={"take": 1, "if_current": True}).json()
    assert job["if_current"] is True
    # It waits its turn, as behind another scene's, while the script moves on.
    meanwhile(pipeline, project_id, produced)
    before = pipeline.slot(project_id, produced, "script")
    calls = len(kit.calls)

    worker.run_once()

    ended = client.get(f"/jobs/{job['id']}").json()
    assert (ended["status"], ended["failure"]["reason"]) == ("failed", reason)
    assert len(kit.calls) == calls
    assert pipeline.slot(project_id, produced, "script") == before
    # Asked for now, it's refused at once; without the condition, it's the user's to change.
    assert client.post(url, json={"take": 1, "if_current": True}).status_code == 409
    assert client.post(url, json={"take": 1}).status_code == 202
