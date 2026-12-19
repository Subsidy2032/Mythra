import random

import pytest

from server.clients.base_client import BaseClient
from server.clients.mock_client.mock_speech_client import MockSpeechClient
from server.clients.payloads import ImageInput, MusicInput, SoundInput, TextInput
from server.constants import ai_platforms
from server.production.audio import read_audio

MODEL_TYPES = list(ai_platforms.ModelType)
# These make what they're asked for (silence as long as asked for, a video of the shape and length asked for) rather
# than pick one of their outputs; test_mock_mp4.py tests the videos.
MADE_TO_ORDER = [
    ai_platforms.ModelType.MUSIC,
    ai_platforms.ModelType.SOUND,
    ai_platforms.ModelType.VIDEO,
    ai_platforms.ModelType.LIPSYNC,
]
PICKING_TYPES = [model_type for model_type in MODEL_TYPES if model_type not in MADE_TO_ORDER]


@pytest.fixture
def mock_models(store):
    """Mock's models as seeded in the test database, by type."""
    return {model.type: model for model in store.load_catalog().models("mock")}


@pytest.mark.parametrize("model_type", MODEL_TYPES, ids=lambda t: t.value)
def test_catalog_has_a_mock_model_for_type(mock_models, model_type):
    assert model_type in mock_models


@pytest.mark.parametrize("model_type", PICKING_TYPES, ids=lambda t: t.value)
class TestMockClientForEveryType:
    @pytest.fixture
    def client(self, mock_models, model_type):
        model = mock_models[model_type]
        return BaseClient.get_client_class(model.platform, model_type)(model)

    @pytest.fixture
    def any_input(self, model_type):
        """An input the client takes; those that pick an output ignore what's in it, but for the prompt."""
        typed = {
            ai_platforms.ModelType.TEXT: TextInput("any prompt"),
            ai_platforms.ModelType.IMAGE: ImageInput("any prompt"),
        }
        return typed.get(model_type, "any prompt")

    def test_has_outputs(self, client):
        assert client.OUTPUTS

    def test_output_is_one_of_its_outputs(self, client, any_input):
        assert client.generate(any_input) in client.OUTPUTS

    def test_picks_randomly_from_all_its_outputs(self, client, any_input, monkeypatch):
        choices = []

        def fake_choice(options):
            choices.append(options)
            return options[-1]

        monkeypatch.setattr(random, "choice", fake_choice)

        assert client.generate(any_input) == client.OUTPUTS[-1]
        assert choices == [client.OUTPUTS]


def test_mock_speech_offers_its_default_voice(store, mock_models):
    model = mock_models[ai_platforms.ModelType.SPEECH]
    voices = MockSpeechClient(model).voices()

    assert store.load_catalog().platform("mock").default_voice in {voice.id for voice in voices}


@pytest.mark.parametrize(("model_type", "request_"), [
    (ai_platforms.ModelType.MUSIC, MusicInput("A slow waltz", duration_seconds=12)),
    (ai_platforms.ModelType.SOUND, SoundInput("A door creaks", duration_seconds=2, loop=True)),
], ids=["music", "sound"])
def test_mock_audio_is_playable_and_as_long_as_asked_for(mock_models, model_type, request_):
    model = mock_models[model_type]
    audio = BaseClient.get_client_class("mock", model_type)(model).generate(request_)

    extension, seconds = read_audio(audio)
    assert extension == ".mp3"
    # Within a few MP3 frames (26 ms each).
    assert seconds == pytest.approx(request_.duration_seconds, abs=0.1)
