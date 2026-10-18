import random

import pytest

from server.clients.base_client import BaseClient
from server.constants import ai_platforms

MODEL_TYPES = list(ai_platforms.ModelType)


@pytest.fixture
def mock_models(store):
    """Mock's models as seeded in the test database, by type."""
    return {model.type: model for model in store.load_catalog().models("mock")}


@pytest.mark.parametrize("model_type", MODEL_TYPES, ids=lambda t: t.value)
def test_catalog_has_a_mock_model_for_type(mock_models, model_type):
    assert model_type in mock_models


@pytest.mark.parametrize("model_type", MODEL_TYPES, ids=lambda t: t.value)
class TestMockClientForEveryType:
    @pytest.fixture
    def client(self, mock_models, model_type):
        model = mock_models[model_type]
        return BaseClient.get_client_class(model.platform, model_type)(model)

    def test_has_outputs(self, client):
        assert client.OUTPUTS

    def test_output_is_one_of_its_outputs(self, client):
        assert client.generate("any prompt") in client.OUTPUTS

    def test_picks_randomly_from_all_its_outputs(self, client, monkeypatch):
        choices = []

        def fake_choice(options):
            choices.append(options)
            return options[-1]

        monkeypatch.setattr(random, "choice", fake_choice)

        assert client.generate("any prompt") == client.OUTPUTS[-1]
        assert choices == [client.OUTPUTS]


def test_mock_speech_offers_its_default_voice(store, mock_models):
    model = mock_models[ai_platforms.ModelType.SPEECH]
    voices = BaseClient.get_client_class("mock", model.type)(model).voices()

    assert store.load_catalog().platform("mock").default_voice in {voice.id for voice in voices}
