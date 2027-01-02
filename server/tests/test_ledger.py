"""The ledger of model calls (server/costs/ledger.py): what each call cost, who it was for and what it made, and what's
read back from it."""

import math
from decimal import Decimal

import pytest
from conftest import KIT_PRICES, kit_project, produce
from sqlalchemy import delete, select

from server.clients.errors import ProviderError, RateLimit
from server.constants.ai_platforms import ModelType
from server.costs.ledger import Spent, TakesPerOutput
from server.costs.prices import Prices
from server.db.tables import ChargeRow
from server.production.pipeline import Pipeline, StepFailedError
from server.production.suggestions import SuggestionRequest
from server.production.target import Action, Target

SCRIPT = Target.for_scene(1)


@pytest.fixture
def user(users):
    return users.create_user("maker", "a-long-password").id


@pytest.fixture
def pid(priced, kit, kit_catalog):
    return kit_project(priced, "Costly")


def charges(db_sessions) -> list[ChargeRow]:
    with db_sessions() as session:
        return list(session.scalars(select(ChargeRow).order_by(ChargeRow.id)))


def script_cost(kit) -> Decimal:
    [prompt] = kit.calls_of(ModelType.TEXT)
    return math.ceil(len(prompt) / 4) * Decimal("0.001")


def test_a_run_records_its_call_with_the_take_it_made_and_its_cost(priced, pid, kit, user, db_sessions):
    scene = priced.new_scene(pid)
    priced.run_target(pid, scene, priced.next_actions(pid, scene)[0], user_id=user)

    [row] = charges(db_sessions)
    assert (row.user_id, row.project_id, row.step, row.take, row.kind, row.model, row.succeeded) == (
        user, pid, "script", 1, "take", "kit/kit-text", True,
    )
    assert row.slot_id is not None
    assert row.cost == script_cost(kit)
    assert priced.ledger.take_costs(pid, "script", SCRIPT) == {1: script_cost(kit)}


def test_a_failed_call_is_recorded_without_a_take_and_free_when_nothing_is_reported(priced, pid, kit, db_sessions):
    def refuse(prompt):
        raise RuntimeError("refused")

    kit.handlers[ModelType.TEXT] = refuse
    scene = priced.new_scene(pid)
    with pytest.raises(StepFailedError):
        priced.run(pid, scene, "script")

    [row] = charges(db_sessions)
    assert (row.take, row.succeeded, row.usage, row.cost) == (None, False, {}, Decimal(0))
    assert priced.ledger.take_costs(pid, "script", SCRIPT) == {}


def test_a_model_without_a_price_records_its_usage_with_no_cost(pipeline, project_id, db_sessions):
    scene = pipeline.new_scene(project_id)
    pipeline.run(project_id, scene, "script")

    [row] = charges(db_sessions)
    assert row.cost is None and row.usage["input_tokens"] > 0
    assert pipeline.ledger.take_costs(project_id, "script", SCRIPT) == {1: None}
    assert pipeline.ledger.project_spending(project_id).total == Spent(Decimal(0), unpriced=1)


@pytest.mark.parametrize(("nothing_made", "cost", "unpriced"), [(True, Decimal(0), 0), (False, None, 1)],
                         ids=["submitting", "asking about a task"])
def test_only_a_call_refused_before_anything_was_made_costs_nothing_without_a_price(
    pipeline, project_id, kit, db_sessions, nothing_made, cost, unpriced
):
    def refuse(prompt):
        raise ProviderError("busy", "HTTP 429", rate_limit=RateLimit(nothing_made=nothing_made))

    kit.handlers[ModelType.TEXT] = refuse
    scene = pipeline.new_scene(project_id)
    with pytest.raises(StepFailedError):
        pipeline.run(project_id, scene, "script")

    [row] = charges(db_sessions)
    assert (row.succeeded, row.usage, row.cost) == (False, {}, cost)
    # A task given up on may have been paid for, so without a price, its cost isn't known.
    assert pipeline.ledger.project_spending(project_id).total == Spent(Decimal(0), unpriced=unpriced)


def test_a_change_is_recorded_as_one(priced, pid, kit, user, db_sessions):
    scene = priced.new_scene(pid)
    produce(priced, pid, scene, marked=True)
    action = priced.change_action(pid, scene, "keyframe", 1, shot="shot_01")
    priced.change_take(pid, scene, action, take=1, change="Brighter", user_id=user)

    row = charges(db_sessions)[-1]
    assert (row.kind, row.step, row.take, row.user_id, row.cost) == ("change", "keyframe", 2, user, Decimal("0.04"))
    assert priced.ledger.take_costs(pid, "keyframe", Target.for_shot(scene, "shot_01")) == {
        1: Decimal("0.04"), 2: Decimal("0.04"),
    }


def test_a_suggestion_is_recorded_for_its_project_and_says_what_it_cost(priced, pid, kit, user, db_sessions):
    kit.handlers[ModelType.TEXT] = lambda prompt: "A tired keeper"
    request = SuggestionRequest.model_validate({
        "field": "premise", "project_id": pid,
        "draft": {"title": "Costly", "premise": "", "style": "", "aspect_ratio": "16:9"},
    })

    suggestion = priced.suggest(request, user_id=user)

    [row] = charges(db_sessions)
    assert (row.kind, row.project_id, row.slot_id, row.step, row.user_id) == ("suggestion", pid, None, None, user)
    assert row.cost is not None and row.cost > 0
    assert suggestion.cost == row.cost
    assert priced.ledger.project_spending(pid).total.cost == row.cost


def test_takes_per_output_counts_takes_made_over_outputs_by_step(priced, pid, kit, user):
    scene = priced.new_scene(pid)
    produce(priced, pid, scene, marked=True)
    for shot in ("shot_01", "shot_02"):
        priced.run_target(pid, scene, Action("keyframe", Target.for_shot(scene, shot)), redo=True, user_id=user)
    priced.run_target(pid, scene, Action("keyframe", Target.for_shot(scene, "shot_01")), redo=True, user_id=user)

    per_output = priced.ledger.takes_per_output(user)
    assert per_output == {"keyframe": TakesPerOutput(takes=3, outputs=2)}
    assert per_output["keyframe"].average == 1.5
    # The scene was made with no user: those takes are no one's habits.
    assert priced.ledger.takes_per_output(None)["video"] == TakesPerOutput(takes=2, outputs=2)


def test_fake_models_dont_count_toward_takes_per_output(store, kit, kit_catalog, user):
    fake = Pipeline(store, prices=Prices.parse({"platforms": {"kit": {"billing": "fake"}}}))
    pid = kit_project(fake, "Pretend")
    scene = fake.new_scene(pid)
    fake.run_target(pid, scene, fake.next_actions(pid, scene)[0], user_id=user)

    assert fake.ledger.takes_per_output(user) == {}


def test_spending_outlives_a_deleted_scene_and_a_new_scene_starts_clean(priced, pid, kit, user):
    scene = priced.new_scene(pid)
    priced.run_target(pid, scene, priced.next_actions(pid, scene)[0], user_id=user)
    priced.delete_scene(pid, scene)
    priced.delete_scene_for_good(pid, scene)
    again = priced.new_scene(pid)

    assert again == scene + 1
    for number in (scene, again):
        assert priced.ledger.take_costs(pid, "script", Target.for_scene(number)) == {}
    spending = priced.ledger.project_spending(pid)
    assert spending.by_output == {}
    assert spending.total.cost == script_cost(kit)
    assert priced.ledger.takes_per_output(user)["script"] == TakesPerOutput(1, 1)


def test_a_deleted_projects_calls_lose_it_but_still_count(priced, pid, kit, user, db_sessions):
    scene = priced.new_scene(pid)
    priced.run_target(pid, scene, priced.next_actions(pid, scene)[0], user_id=user)
    priced.delete_project(pid)
    # In the trash, what it cost is still its own.
    [row] = charges(db_sessions)
    assert row.project_id == pid
    priced.delete_project_for_good(pid)

    [row] = charges(db_sessions)
    assert row.project_id is None
    assert priced.ledger.takes_per_output(user)["script"] == TakesPerOutput(1, 1)


def test_takes_made_before_costs_were_recorded_are_counted_as_unrecorded(priced, pid, kit, db_sessions):
    scene = priced.new_scene(pid)
    priced.run(pid, scene, "script")
    with db_sessions.begin() as session:
        session.execute(delete(ChargeRow))

    spending = priced.ledger.project_spending(pid)
    assert spending.total == Spent(Decimal(0), unpriced=0, unrecorded=1)
    assert spending.by_output == {(scene, "script"): Spent(Decimal(0), 0, 1)}


def test_typical_usage_averages_each_meter_by_step_and_model(priced, pid, kit, user):
    scene = priced.new_scene(pid)
    produce(priced, pid, scene, marked=True)
    shot = Target.for_shot(scene, "shot_02")
    priced.run_target(pid, scene, Action("keyframe", shot), redo=True, user_id=user)
    priced.run_target(pid, scene, Action("voice", shot), redo=True, user_id=user)

    line = priced.script(pid, scene).shots[1].line
    assert priced.ledger.typical_usage(user) == {
        ("keyframe", "kit/kit-image"): {"images": 1.0},
        ("voice", "kit/kit-speech"): {"characters": float(len(line))},
    }


def test_a_ledger_that_fails_leaves_the_take_made(priced, pid, kit, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("database gone")

    monkeypatch.setattr(priced.ledger, "record", broken)
    scene = priced.new_scene(pid)
    priced.run(pid, scene, "script")

    assert priced.slot(pid, scene, "script").selected == 1


def test_the_kit_prices_price_every_kit_model():
    prices = Prices.parse(KIT_PRICES)
    assert prices.billing("kit") == "per_use"


def test_a_job_queued_through_the_api_is_the_logged_in_users(client, pipeline, project_id):
    scene = pipeline.new_scene(project_id)
    me = client.get("/auth/me").json()

    job = client.post(f"/projects/{project_id}/scenes/{scene}/jobs", json={"action": "run_all"}).json()

    assert job["user_id"] == me["id"]
