"""What outputs, shots, scenes and projects are expected to cost (server/costs/estimates.py), as the pipeline serves
it."""

import json
import math
from decimal import Decimal

import pytest
from conftest import KIT_MODELS, KIT_PLATFORM, KitVideoClient, kit_project, produce, script_dict, shot
from sqlalchemy import delete
from test_staging import staged_project

from server.clients.logged_client import Call
from server.clients.mock_client.mock_mp4 import mp4, panning
from server.constants.ai_platforms import Model, ModelType
from server.costs.ledger import Spent
from server.costs.prices import Prices
from server.db.tables import ChargeRow
from server.production.models import Cut
from server.production.pipeline import Pipeline
from server.production.suggestions import SuggestionRequest
from server.production.target import Action, Target

MODELS = {model.id: model for model in KIT_MODELS}
# Each shot of the default script without history: a voice at a tenth of a cent a character, a keyframe at 4 cents, a
# 4 s video at 10 cents a second, and lip sync at 5 cents a second for the one with dialogue.
SHOT_1 = Decimal("0.025") + Decimal("0.04") + Decimal("0.4")
SHOT_2 = Decimal("0.009") + Decimal("0.04") + Decimal("0.4") + Decimal("0.2")


@pytest.fixture
def user(users):
    return users.create_user("maker", "a-long-password").id


@pytest.fixture
def pid(priced, kit, kit_catalog):
    return kit_project(priced, "Costly")


def script_take_cost(kit) -> Decimal:
    prompt = kit.calls_of(ModelType.TEXT)[0]
    return math.ceil(len(prompt) / 4) * Decimal("0.001")


def outputs(costs):
    return {(each.step, each.target.shot or each.target.asset_id): each for each in costs.outputs}


def test_without_history_each_output_is_expected_to_take_one_take(priced, pid, kit, user):
    scene = priced.new_scene(pid)
    priced.run(pid, scene, "script")

    costs = priced.scene_costs(pid, scene, user_id=user)

    assert {shot: each.expected for shot, each in costs.shots.items()} == {"shot_01": SHOT_1, "shot_02": SHOT_2}
    by_output = outputs(costs)
    assert by_output[("video", "shot_01")].per_take == Decimal("0.4")
    assert by_output[("lipsync", "shot_01")].per_take == 0
    assert by_output[("lipsync", "shot_02")].per_take == Decimal("0.2")
    assert by_output[("music", None)].per_take == 0
    # The scene lists the reference images its shots wait for, but they're the project's.
    assert by_output[("reference_image", "hero")].per_take == Decimal("0.04")
    # The script is made, so the scene expects what it cost.
    assert costs.scene.expected == script_take_cost(kit)
    assert costs.total.expected == SHOT_1 + SHOT_2 + script_take_cost(kit)
    # Voice, keyframe and video for both shots, and the dialogue shot's lip sync; subtitles and assembly cost nothing.
    assert (costs.total.to_make, costs.total.finished) == (7, False)
    assert costs.takes_per_output == {}


def test_a_text_models_reply_is_left_out_until_one_has_been_made(priced, pid, kit, user):
    scene = priced.new_scene(pid)

    script = outputs(priced.scene_costs(pid, scene, user_id=user))[("script", None)]

    without_reply = script.per_take
    assert without_reply is not None and without_reply > 0
    assert script.gap is not None
    assert "leaves out its output tokens until a take has been made with kit/kit-text" in script.gap

    priced.ledger.record([Call(MODELS["kit-text"], {"input_tokens": 100, "output_tokens": 2000}, True)],
                         user_id=user, project_id=pid, kind="take", step="script")
    script = outputs(priced.scene_costs(pid, scene, user_id=user))[("script", None)]

    assert script.gap is None
    assert script.per_take == without_reply + 2000 * Decimal("0.002")


def test_what_still_needs_work_is_expected_to_take_as_many_takes_as_the_user_usually_makes(priced, pid, kit, user):
    first = priced.new_scene(pid)
    produce(priced, pid, first, marked=True)
    for _ in range(2):
        priced.run_target(pid, first, Action("keyframe", Target.for_shot(first, "shot_01")), redo=True, user_id=user)
    second = priced.new_scene(pid)
    priced.run(pid, second, "script")

    costs = priced.scene_costs(pid, second, user_id=user)

    keyframe = outputs(costs)[("keyframe", "shot_02")]
    assert (keyframe.takes_per_output, keyframe.expected, keyframe.needs_work) == (2.0, Decimal("0.08"), True)
    assert costs.shots["shot_02"].expected == SHOT_2 + Decimal("0.04")
    assert costs.takes_per_output == {"keyframe": 2.0}
    # A made output expects nothing more, however many takes the user usually makes.
    done = outputs(priced.scene_costs(pid, first, user_id=user))[("keyframe", "shot_02")]
    assert (done.needs_work, done.expected) == (False, Decimal("0.04"))


def test_an_out_of_date_output_expects_what_it_cost_and_another_round(priced, pid, kit, user):
    scene = priced.new_scene(pid)
    produce(priced, pid, scene, marked=True)
    # Another keyframe, which puts the shot's video out of date.
    kit.handlers[ModelType.IMAGE] = lambda request: b"another keyframe"
    priced.run_target(pid, scene, Action("keyframe", Target.for_shot(scene, "shot_01")), redo=True)

    video = outputs(priced.scene_costs(pid, scene, user_id=user))[("video", "shot_01")]

    assert (video.needs_work, video.spent.cost, video.expected) == (True, Decimal("0.4"), Decimal("0.8"))


def test_spent_is_shown_next_to_expected_for_the_scene_and_its_shots(priced, pid, kit):
    scene = priced.new_scene(pid)
    produce(priced, pid, scene, marked=True)

    costs = priced.scene_costs(pid, scene)

    # Made once each, so each shot cost what it was expected to.
    assert costs.shots["shot_01"].spent == Spent(SHOT_1)
    assert costs.shots["shot_02"].spent == Spent(SHOT_2)
    assert costs.scene.spent == Spent(script_take_cost(kit))
    assert costs.total.spent.cost == SHOT_1 + SHOT_2 + script_take_cost(kit)
    # Captions out of date cost nothing to make again, so they don't keep it from being finished.
    priced.set_cut(pid, scene, "shot_02", Cut(kind="dissolve", seconds=0.5))
    costs = priced.scene_costs(pid, scene)
    assert outputs(costs)[("subtitles", None)].needs_work
    # Finished, so it's expected to cost what it did, and nothing more.
    assert costs.total.finished and costs.shots["shot_01"].finished
    assert costs.total.expected == costs.total.spent.cost
    assert costs.shots["shot_02"].expected == SHOT_2


def test_takes_made_before_costs_were_recorded_count_at_what_a_take_costs_now(priced, pid, kit, db_sessions):
    scene = priced.new_scene(pid)
    produce(priced, pid, scene, marked=True)
    with db_sessions.begin() as session:
        session.execute(delete(ChargeRow))

    costs = priced.scene_costs(pid, scene)

    assert costs.shots["shot_01"].spent == Spent(Decimal(0), unrecorded=3)
    assert costs.shots["shot_01"].expected == SHOT_1
    assert costs.shots["shot_01"].finished


def test_before_the_script_only_the_script_is_estimated(priced, pid, kit, user):
    scene = priced.new_scene(pid)

    costs = priced.scene_costs(pid, scene, user_id=user)

    assert costs.shots == {}
    assert "The shots are estimated once the script is written" in costs.total.gaps
    assert not costs.total.complete


def test_a_planned_length_sets_the_videos_cost(priced, pid, kit, user):
    script = script_dict([shot("A long look", location="town", seconds=8)], new_characters=[])
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps(script)
    scene = priced.new_scene(pid)
    priced.run(pid, scene, "script")

    assert outputs(priced.scene_costs(pid, scene, user_id=user))[("video", "shot_01")].per_take == Decimal("0.8")


def test_a_model_without_a_price_leaves_a_gap(pipeline, project_id, kit, user):
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")

    costs = pipeline.scene_costs(project_id, scene, user_id=user)

    video = outputs(costs)[("video", "shot_01")]
    assert video.per_take is None and video.expected is None and video.needs_work
    assert "No billing is set for kit" in (video.gap or "")
    assert not costs.total.complete
    # Said once, though every output of the scene has it.
    assert costs.total.gaps.count("Video: No billing is set for kit: set it in Settings") == 1


@pytest.mark.parametrize("billing", ["free", "fake"])
def test_a_platform_that_costs_nothing_is_0_though_its_model_isnt_installed(
    store, keys, kit, kit_catalog, user, missing_libraries, monkeypatch, billing
):
    pipeline = Pipeline(store, prices=Prices.parse({"platforms": {"kit": {"billing": billing}}}), keys=keys)
    project = kit_project(pipeline, "Free")
    scene = pipeline.new_scene(project)
    pipeline.run(project, scene, "script")
    monkeypatch.setattr(KitVideoClient, "LIBRARIES", ("kit_engine",))
    missing_libraries.add("kit_engine")

    costs = pipeline.scene_costs(project, scene, user_id=user)

    video = outputs(costs)[("video", "shot_01")]
    assert (video.per_take, video.expected, video.gap, video.needs_work) == (Decimal(0), Decimal(0), None, True)
    assert costs.total.complete


def test_a_must_match_props_image_costs_nothing(priced, pid, kit, user):
    priced.add_prop(pid, "Mug", "A red mug", must_match=True)

    costs = priced.asset_costs(pid, "prop", "mug", user_id=user)

    assert (costs.output.per_take, costs.output.expected, costs.takes) == (Decimal(0), Decimal(0), {})


def test_an_outputs_costs_list_each_take(priced, pid, kit, user):
    scene = priced.new_scene(pid)
    produce(priced, pid, scene, marked=True)
    priced.run_target(pid, scene, Action("video", Target.for_shot(scene, "shot_01")), redo=True, user_id=user)

    costs = priced.output_costs(pid, scene, "video", "shot_01", user_id=user)

    assert costs.takes == {1: Decimal("0.4"), 2: Decimal("0.4")}
    assert costs.output.spent == Spent(Decimal("0.8"))
    assert costs.output.per_take == Decimal("0.4")


def test_a_scene_expects_what_a_staging_cost_where_its_staged_no_more(priced, pid, kit, user):
    priced.add_location(pid, "Inn", "A low room", location_id="inn")
    scene = staged_project(priced, pid, kit)
    produce(priced, pid, scene)
    script = priced.script(pid, scene)
    shots = [each.model_copy(update={"location": "inn"}) for each in script.shots]
    priced.edit_script(pid, scene, script.model_copy(update={"shots": shots}))

    costs = priced.scene_costs(pid, scene, user_id=user)

    assert costs.scene.spent.cost > 0
    assert costs.scene.expected == costs.scene.spent.cost


def test_an_outputs_costs_say_what_changing_each_of_its_takes_costs(priced, pid, kit, user):
    scene = priced.new_scene(pid)
    produce(priced, pid, scene, marked=True)
    # A clip of another length, in use.
    priced.upload(pid, scene, "video", mp4(640, 360, (40, 40, 40), panning(640, 360, 7.0)), shot="shot_01")

    def told(step, shot_id):
        return priced.output_costs(pid, scene, step, shot_id, user_id=user).changes

    for step, take in (("keyframe", 1), ("video", 1), ("video", 2)):
        before = told(step, "shot_01")
        action = priced.change_action(pid, scene, step, take, shot="shot_01", change="Warmer")
        priced.change_take(pid, scene, action, take=take, change="Warmer", user_id=user)
        costs = priced.output_costs(pid, scene, step, "shot_01", user_id=user)
        assert before[take] == (costs.takes[max(costs.takes)], None)
    assert told("video", "shot_01")[1][0] < told("video", "shot_01")[2][0]


def test_changing_a_script_is_priced_by_all_thats_sent_and_then_by_the_replies_there_were(priced, pid, kit, user):
    scene = priced.new_scene(pid)
    priced.run(pid, scene, "script")
    [(cost, gap)] = priced.output_costs(pid, scene, "script", user_id=user).changes.values()
    assert gap is not None and "output tokens" in gap
    kit.calls.clear()
    kit.handlers[ModelType.TEXT] = lambda prompt: json.dumps({"shots": []})
    action = priced.change_action(pid, scene, "script", 1, shots=["shot_01"], change="Warmer")
    priced.change_take(pid, scene, action, take=1, change="Warmer", shots=["shot_01"], user_id=user)
    [prompt] = kit.calls_of(ModelType.TEXT)
    # But for the words of the change, and which shots it's of.
    assert cost == pytest.approx(math.ceil(len(prompt) / 4) * Decimal("0.001"), abs=Decimal("0.03"))


def test_costs_say_nothing_of_a_change_that_cant_be_made(priced, pid, kit, user, store):
    scene = priced.new_scene(pid)
    produce(priced, pid, scene, marked=True)
    assert priced.output_costs(pid, scene, "assembly", user_id=user).changes == {}
    store.add_model(Model(KIT_PLATFORM, "kit-image-plain", ModelType.IMAGE, aspect_ratios=("16:9", "1:1")))
    priced.set_model(pid, "keyframe", KIT_PLATFORM, "kit-image-plain")
    assert priced.output_costs(pid, scene, "keyframe", "shot_01", user_id=user).changes == {}


def test_an_outputs_costs_are_told_though_its_file_is_gone(priced, pid, kit, user, store):
    scene = priced.new_scene(pid)
    produce(priced, pid, scene, marked=True)
    for step in ("keyframe", "video"):
        take = priced.slot(pid, scene, step, shot="shot_01").takes[0]
        store.media.path(take.media_key).unlink()
    assert list(priced.output_costs(pid, scene, "keyframe", "shot_01", user_id=user).changes) == [1]
    assert priced.output_costs(pid, scene, "video", "shot_01", user_id=user).changes == {}


def test_a_made_scripts_next_take_still_says_what_it_leaves_out(priced, pid, kit, user):
    scene = priced.new_scene(pid)
    # Made by nobody, so there's no reply of this user's to go by.
    priced.run(pid, scene, "script")
    script = outputs(priced.scene_costs(pid, scene, user_id=user))[("script", None)]
    assert script.gap is None and script.take_gap is not None and "output tokens" in script.take_gap


def test_a_projects_costs_add_up_its_scenes_references_and_the_rest(priced, pid, kit, user):
    scene = priced.new_scene(pid)
    produce(priced, pid, scene, marked=True)
    kit.handlers[ModelType.TEXT] = lambda prompt: "A premise"
    suggestion = priced.suggest(SuggestionRequest.model_validate({
        "field": "premise", "project_id": pid,
        "draft": {"title": "Costly", "premise": "", "style": "", "aspect_ratio": "16:9"},
    }), user_id=user)

    costs = priced.project_costs(pid, user_id=user)
    scene_costs = priced.scene_costs(pid, scene, user_id=user)

    assert costs.scenes[scene].expected == scene_costs.total.expected
    assert costs.references.spent == Spent(Decimal("0.08"))
    assert costs.references.expected == Decimal("0.08")
    assert costs.other == Spent(suggestion.cost or Decimal(0))
    assert costs.total.spent.cost == scene_costs.total.spent.cost + Decimal("0.08") + (suggestion.cost or 0)
    # All made, so the project is expected to cost what it did, suggestion included.
    assert costs.total.finished
    assert costs.total.expected == costs.total.spent.cost


def test_lip_sync_turned_off_costs_nothing(priced, pid, kit, user):
    scene = priced.new_scene(pid)
    priced.run(pid, scene, "script")
    priced.set_settings(pid, scene, "lipsync", {"needed": False}, shot="shot_02")

    costs = priced.scene_costs(pid, scene, user_id=user)

    assert outputs(costs)[("lipsync", "shot_02")].per_take == 0
    assert costs.shots["shot_02"].expected == SHOT_2 - Decimal("0.2")
