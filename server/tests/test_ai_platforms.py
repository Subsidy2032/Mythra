import dataclasses

import pytest

from server.constants import ai_platforms

PLATFORMS = ai_platforms.AIPlatform.__subclasses__()


@pytest.fixture
def fake_platform():
    """A platform with known contents, so behavior can be checked without relying on real model data."""
    return type(
        "FakePlatform",
        (ai_platforms.AIPlatform,),
        {
            "NAME": "fake",
            "TEXT_MODEL": ai_platforms.Model("fake-text", ai_platforms.ModelType.TEXT),
            "VIDEO_MODEL": ai_platforms.Model("fake-video", ai_platforms.ModelType.VIDEO),
            "NOT_A_MODEL": "plain string",
        },
    )


def test_platforms_are_defined():
    assert PLATFORMS


def test_platform_names_are_unique():
    names = [platform.NAME for platform in PLATFORMS]
    assert len(names) == len(set(names))


@pytest.mark.parametrize("platform", PLATFORMS, ids=lambda p: p.__name__)
class TestEveryPlatform:
    def test_has_name(self, platform):
        assert platform.NAME

    def test_has_models(self, platform):
        assert platform.models()

    def test_models_are_valid(self, platform):
        for model in platform.models().values():
            assert isinstance(model, ai_platforms.Model)
            assert model.id
            assert isinstance(model.type, ai_platforms.ModelType)

    def test_model_ids_are_unique(self, platform):
        ids = [model.id for model in platform.models().values()]
        assert len(ids) == len(set(ids))

    def test_models_returns_every_model_attribute(self, platform):
        expected = {attr for attr, value in vars(platform).items() if isinstance(value, ai_platforms.Model)}
        assert set(platform.models()) == expected

    @pytest.mark.parametrize("model_type", ai_platforms.ModelType)
    def test_filter_by_type_returns_exactly_that_type(self, platform, model_type):
        expected = {attr: model for attr, model in platform.models().items() if model.type == model_type}
        assert platform.models(model_type) == expected


def test_models_returns_only_model_attributes(fake_platform):
    assert fake_platform.models() == {
        "TEXT_MODEL": fake_platform.TEXT_MODEL,
        "VIDEO_MODEL": fake_platform.VIDEO_MODEL,
    }


def test_filter_by_type(fake_platform):
    assert fake_platform.models(ai_platforms.ModelType.VIDEO) == {"VIDEO_MODEL": fake_platform.VIDEO_MODEL}


def test_filter_by_type_without_matches_is_empty(fake_platform):
    assert fake_platform.models(ai_platforms.ModelType.AUDIO) == {}


def test_model_str_is_its_id():
    assert str(ai_platforms.Model("some-id", ai_platforms.ModelType.TEXT)) == "some-id"


def test_model_is_immutable():
    model = ai_platforms.Model("some-id", ai_platforms.ModelType.TEXT)
    with pytest.raises(dataclasses.FrozenInstanceError):
        model.id = "something-else"


def test_models_with_same_values_are_equal():
    text_model = ai_platforms.Model("x", ai_platforms.ModelType.TEXT)
    assert text_model == ai_platforms.Model("x", ai_platforms.ModelType.TEXT)
    assert text_model != ai_platforms.Model("x", ai_platforms.ModelType.VIDEO)
