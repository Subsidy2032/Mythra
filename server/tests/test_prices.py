from decimal import Decimal

import pytest
from conftest import KIT_MODELS

from server.clients.base_client import BaseClient
from server.clients.usage import Subscription
from server.costs.prices import (
    FAILED_SUBSCRIPTION_SECONDS,
    SUBSCRIPTION_SECONDS,
    Priced,
    Prices,
    PricesConfigError,
    load_prices,
)

MODELS = {model.id: model for model in KIT_MODELS}
SAMPLE = {
    "platforms": {"kit": {"billing": "per_use"}},
    "models": {"kit/kit-video": {"seconds": 0.1}, "kit/kit-text": {"input_tokens": 0.000004, "output_tokens": 0.00002}},
}


def allowance(**platform):
    return {"platforms": {"kit": {"billing": "allowance", **platform}}, "models": {"kit/kit-speech": {"credits": 1}}}


def test_a_per_use_call_costs_its_meters_at_their_rates():
    prices = Prices.parse(SAMPLE)

    assert prices.cost(MODELS["kit-video"], {"seconds": 5}) == Priced(Decimal("0.5"))
    assert prices.cost(MODELS["kit-text"], {"input_tokens": 1000, "output_tokens": 500}) == Priced(Decimal("0.014"))


def test_free_and_fake_platforms_cost_nothing_and_only_fake_ones_dont_count():
    prices = Prices.parse({"platforms": {"kit": {"billing": "free"}, "mock": {"billing": "fake"}}})

    assert prices.cost(MODELS["kit-video"], {"seconds": 5}) == Priced(Decimal(0))
    assert prices.counts(MODELS["kit-video"])
    assert not prices.counts("mock/mock-video")
    assert prices.fake_platforms() == {"mock"}


@pytest.mark.parametrize(
    "data, model, usage, reason",
    [
        ({}, "kit-video", {"seconds": 1}, "doesn't say how kit is billed"),
        ({"platforms": {"kit": {"billing": "per_use"}}}, "kit-video", {"seconds": 1}, "no prices for kit/kit-video"),
        (SAMPLE, "kit-video", {"frames": 24}, "has no price for kit/kit-video's frames"),
    ],
)
def test_a_cost_that_cant_be_worked_out_says_why(data, model, usage, reason):
    priced = Prices.parse(data).cost(MODELS[model], usage)

    assert priced.cost is None
    assert reason in (priced.reason or "")


def test_an_unpriced_meter_that_wasnt_used_doesnt_matter():
    assert Prices.parse(SAMPLE).cost(MODELS["kit-video"], {"seconds": 2, "frames": 0}) == Priced(Decimal("0.2"))


def test_an_allowance_unit_is_the_reported_plans_price_over_its_allowance():
    asked = []

    def subscription_of(model):
        asked.append(model)
        return Subscription("creator", 100_000)

    prices = Prices.parse(allowance(plan_prices={"creator": 22, "pro": 99}), subscription_of=subscription_of)

    assert prices.cost(MODELS["kit-speech"], {"credits": 1000}) == Priced(Decimal("0.22"))
    assert asked == [MODELS["kit-speech"]]


def test_a_plan_that_isnt_priced_says_so():
    prices = Prices.parse(allowance(plan_prices={"creator": 22}), subscription_of=lambda model: Subscription("pro", 5))

    assert "on the pro plan, which model_prices.toml doesn't price" in (
        prices.cost(MODELS["kit-speech"], {"credits": 10}).reason or ""
    )


def test_without_a_reported_plan_the_files_plan_is_used():
    def unreadable(model):
        raise RuntimeError("no key")

    prices = Prices.parse(allowance(plan_price=700, allowance=5000), subscription_of=unreadable)
    assert prices.cost(MODELS["kit-speech"], {"credits": 10}) == Priced(Decimal("1.4"))

    missing = Prices.parse(allowance(plan_price=700), subscription_of=lambda model: None)
    assert "give its plan_price and allowance" in (missing.cost(MODELS["kit-speech"], {"credits": 10}).reason or "")


def test_a_reported_plan_is_asked_for_again_only_after_an_hour():
    now = [1000.0]
    asked = []

    def subscription_of(model):
        asked.append(now[0])
        return Subscription("creator", 100)

    prices = Prices.parse(allowance(plan_prices={"creator": 10}), subscription_of=subscription_of, clock=lambda: now[0])
    prices.cost(MODELS["kit-speech"], {"credits": 1})
    now[0] += SUBSCRIPTION_SECONDS - 1
    prices.cost(MODELS["kit-speech"], {"credits": 1})
    now[0] += 1
    prices.cost(MODELS["kit-speech"], {"credits": 1})

    assert asked == [1000.0, 1000.0 + SUBSCRIPTION_SECONDS]


def test_a_plan_that_couldnt_be_read_is_asked_for_again_sooner():
    now = [1000.0]
    asked = []

    def subscription_of(model):
        asked.append(now[0])
        raise RuntimeError("no key yet")

    prices = Prices.parse(allowance(plan_price=700, allowance=5000), subscription_of=subscription_of,
                          clock=lambda: now[0])
    prices.cost(MODELS["kit-speech"], {"credits": 1})
    now[0] += FAILED_SUBSCRIPTION_SECONDS - 1
    prices.cost(MODELS["kit-speech"], {"credits": 1})
    now[0] += 1
    prices.cost(MODELS["kit-speech"], {"credits": 1})

    assert asked == [1000.0, 1000.0 + FAILED_SUBSCRIPTION_SECONDS]


def test_overrides_set_what_they_give_and_keep_the_rest():
    prices = Prices.parse(
        {**allowance(plan_prices={"creator": 22}, allowance=100), "models": {"kit/kit-video": {"seconds": 0.1}}},
        {"kit": {"plan_price": 50}, "kit/kit-video": {"frames": 0.004}, "kit/kit-text": {"input_tokens": 0.001}},
        subscription_of=lambda model: None,
    )

    assert prices.rates("kit/kit-video") == {"seconds": 0.1, "frames": 0.004}
    assert prices.rates("kit/kit-text") == {"input_tokens": 0.001}
    assert prices.billing("kit") == "allowance"
    # The file's plan prices are kept, with the overridden plan_price for a plan the provider doesn't report.
    assert prices.cost(MODELS["kit-video"], {"seconds": 10}) == Priced(Decimal("0.5"))


@pytest.mark.parametrize(
    "data, message",
    [
        ({"platforms": {"kit": {"billing": "monthly"}}}, "platforms.kit.billing"),
        ({"platforms": {"kit": {"billing": "allowance"}}}, "an allowance needs plan_prices or plan_price"),
        ({"platforms": {"kit": {"billing": "per_use", "plan_price": 5}}}, "plans are only for allowance billing"),
        ({"models": {"kit/kit-video": {"seconds": -1}}}, "greater than or equal to 0"),
        ({"models": {"kit-video": {"seconds": 1}}}, "should match pattern"),
        ({"models": {"kit/kit-video": {"Seconds": 1}}}, "should match pattern"),
        ({"prices": {}}, "Extra inputs"),
    ],
)
def test_invalid_prices_are_refused(data, message):
    with pytest.raises(PricesConfigError, match=message):
        Prices.parse(data)


def test_an_invalid_override_is_refused():
    with pytest.raises(PricesConfigError, match=r"kit\.billing"):
        Prices.parse(SAMPLE, {"kit": {"billing": "sometimes"}})


def test_prices_are_loaded_from_a_file_and_a_broken_one_is_named(tmp_path):
    path = tmp_path / "prices.toml"
    path.write_text('[platforms.kit]\nbilling = "per_use"\n\n[models."kit/kit-video"]\nseconds = 0.2\n')
    assert load_prices(path, overrides={}).cost(MODELS["kit-video"], {"seconds": 1}) == Priced(Decimal("0.2"))

    path.write_text("[platforms\n")
    with pytest.raises(PricesConfigError, match=r"prices\.toml: "):
        load_prices(path, overrides={})


def test_the_prices_file_prices_every_declared_model_by_what_its_client_reports():
    prices = load_prices(overrides={})
    declared = [model for model in BaseClient.declared_models() if model.platform != "kit"]

    assert {model.platform for model in declared} <= prices.platforms()
    assert prices.models() <= {str(model) for model in declared}
    for model in declared:
        if prices.billing(model.platform) in ("free", "fake"):
            continue
        meters = BaseClient.get_client_class(model.platform, model.type).meters()
        assert set(meters) <= set(prices.rates(model) or {}), f"{model} needs a price for each of {meters}"
