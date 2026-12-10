import re

import pytest
from conftest import KIT_MODELS

from server.clients.base_client import BaseClient
from server.production.limits import Limit, Limits, LimitsConfigError, load_limits

MODELS = {model.id: model for model in KIT_MODELS}
SAMPLE = {
    "groups": {"gpu": {"at_once": 1, "models": ["kit/kit-image", "kit/kit-video"]}},
    "models": {"kit/kit-speech": 3, "kit/kit-text": {"at_once": 2, "per_minute": 50, "per_day": 1000}},
}


def test_models_in_a_group_share_its_limit():
    limits = Limits.parse(SAMPLE)
    assert limits.limit_for(MODELS["kit-image"]) == limits.limit_for(MODELS["kit-video"]) == Limit("gpu", at_once=1)


def test_a_listed_number_is_how_many_run_at_once():
    assert Limits.parse(SAMPLE).limit_for(MODELS["kit-speech"]) == Limit("kit/kit-speech", at_once=3)


def test_a_model_can_be_limited_per_minute_and_per_day():
    assert Limits.parse(SAMPLE).limit_for(MODELS["kit-text"]) == Limit(
        "kit/kit-text", at_once=2, per_minute=50, per_day=1000
    )


def test_a_group_can_be_limited_per_minute_and_runs_one_at_a_time_unless_it_says():
    limits = Limits.parse({"groups": {"api": {"per_minute": 5, "models": ["kit/kit-image"]}}})
    assert limits.limit_for(MODELS["kit-image"]) == Limit("api", at_once=1, per_minute=5)


def test_a_model_that_isnt_listed_runs_one_request_at_a_time_without_limits_per_minute_or_day():
    assert Limits.parse(SAMPLE).limit_for(MODELS["kit-music"]) == Limit("kit/kit-music", at_once=1)
    assert Limits.parse({}).limit_for(MODELS["kit-image"]) == Limit("kit/kit-image")


def test_own_limits_set_what_they_give_and_keep_the_rest():
    limits = Limits.parse(SAMPLE, {
        "gpu": {"at_once": 2},
        "kit/kit-speech": {"per_minute": 10},
        "kit/kit-text": {"per_day": 5000},
        "kit/kit-music": {"at_once": 4},
    })
    assert limits.limit_for(MODELS["kit-video"]) == Limit("gpu", at_once=2)
    assert limits.limit_for(MODELS["kit-speech"]) == Limit("kit/kit-speech", at_once=3, per_minute=10)
    assert limits.limit_for(MODELS["kit-text"]) == Limit("kit/kit-text", at_once=2, per_minute=50, per_day=5000)
    assert limits.limit_for(MODELS["kit-music"]) == Limit("kit/kit-music", at_once=4)


@pytest.mark.parametrize(
    "data, message",
    [
        ({"groups": {"gpu": {"at_once": 0, "models": []}}}, r"groups\.gpu\.at_once: Input should be greater"),
        ({"groups": {"gpu": {"at_once": True, "models": []}}}, "valid integer"),
        ({"groups": {"gpu": {"per_minute": 0, "models": []}}}, "groups.gpu.per_minute"),
        ({"models": {"kit/kit-image": 0}}, "greater than or equal to 1"),
        ({"models": {"kit/kit-image": {"per_hour": 2}}}, "Extra inputs"),
        ({"models": {"kit-image": 2}}, "should match pattern"),
        ({"groups": {"gpu": {"at_once": 1, "models": ["kit/kit-image"], "size": 2}}}, "Extra inputs"),
        ({"limits": {}}, "Extra inputs"),
        (
            {"groups": {"a": {"models": ["kit/kit-image"]}, "b": {"at_once": 2, "models": ["kit/kit-image"]}}},
            "kit/kit-image is listed twice",
        ),
        ({**SAMPLE, "models": {"kit/kit-image": 2}}, "kit/kit-image is listed twice"),
    ],
)
def test_invalid_limits_are_refused(data, message):
    with pytest.raises(LimitsConfigError, match=message):
        Limits.parse(data)


def test_null_clears_a_field():
    limits = Limits.parse(SAMPLE, {"kit/kit-text": {"per_minute": None, "at_once": None}})
    assert limits.limit_for(MODELS["kit-text"]) == Limit("kit/kit-text", at_once=1, per_day=1000)


@pytest.mark.parametrize(
    "own, message",
    [
        ({"kit/kit-image": {"at_once": 2}}, "shares the gpu group's limit; set the group's instead"),
        ({"cpu": {"at_once": 2}}, "No group 'cpu'"),
        ({"gpu": {"at_once": 0}}, "gpu.at_once: Input should be greater than or equal to 1"),
        ({"gpu": {"per_minute": 0}}, "gpu.per_minute"),
        ({"gpu": {"per_hour": 5}}, "gpu.per_hour: Extra inputs"),
    ],
)
def test_own_limits_that_cant_be_used_are_left_out_and_say_why(own, message):
    limits = Limits.parse(SAMPLE, own)

    [(name, reason)] = limits.unused.items()
    assert name == next(iter(own))
    assert re.search(message, reason)
    assert limits.limit_for(MODELS["kit-image"]) == Limit("gpu", at_once=1)


def test_limits_are_loaded_from_a_file(tmp_path):
    path = tmp_path / "limits.toml"
    path.write_text(
        '[groups.gpu]\nat_once = 1\nmodels = ["kit/kit-image"]\n\n'
        '[models]\n"kit/kit-speech" = 2\n"kit/kit-text" = { per_minute = 5 }\n'
    )

    limits = load_limits(path)

    assert limits.limit_for(MODELS["kit-image"]) == Limit("gpu", at_once=1)
    assert limits.limit_for(MODELS["kit-speech"]) == Limit("kit/kit-speech", at_once=2)
    assert limits.limit_for(MODELS["kit-text"]) == Limit("kit/kit-text", per_minute=5)


@pytest.mark.parametrize(
    "text, message",
    [("[models\n", "limits.toml: "), ('[models]\n"kit/kit-image" = -1\n', "limits.toml: .*greater than or equal")],
)
def test_a_broken_file_is_named(tmp_path, text, message):
    path = tmp_path / "limits.toml"
    path.write_text(text)
    with pytest.raises(LimitsConfigError, match=message):
        load_limits(path)


def test_the_limits_file_loads_and_names_only_models_clients_declare():
    named = load_limits().models()

    assert named
    assert named <= {str(model) for model in BaseClient.declared_models()}
