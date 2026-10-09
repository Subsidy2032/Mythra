import random

import pytest

from server.clients.base_client import BaseClient
from server.constants import ai_platforms

MODEL_TYPES = list(ai_platforms.ModelType)


@pytest.mark.parametrize("model_type", MODEL_TYPES, ids=lambda t: t.value)
def test_mock_platform_has_a_model_for_type(model_type):
    assert ai_platforms.Mock.models(model_type)


@pytest.mark.parametrize("model_type", MODEL_TYPES, ids=lambda t: t.value)
class TestMockClientForEveryType:
    @pytest.fixture
    def client(self, model_type):
        client_class = BaseClient.get_client_class(ai_platforms.Mock, model_type)
        model = next(iter(ai_platforms.Mock.models(model_type).values()))
        return client_class(model)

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
