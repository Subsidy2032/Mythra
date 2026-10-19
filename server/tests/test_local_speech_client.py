import pytest

from server.clients.base_client import BaseClient
from server.clients.local_client import kokoro_speech
from server.clients.local_client.local_speech_client import LocalSpeechClient
from server.clients.payloads import AudioOutput, SpeechInput, Voice
from server.constants.ai_platforms import ModelType

MP3 = b"ID3 spoken"


@pytest.fixture
def model(store):
    """The local speech model as seeded in the test database."""
    return store.load_catalog().model("local", "kokoro-82m")


@pytest.fixture
def runs(monkeypatch):
    """Replaces running Kokoro with recording its arguments, so no weights are needed."""
    calls = []

    def fake_generate(text, voice):
        calls.append((text, voice))
        return MP3, 2.5

    monkeypatch.setattr(kokoro_speech, "generate", fake_generate)
    return calls


def test_registered_for_local_speech():
    assert BaseClient.get_client_class("local", ModelType.SPEECH) is LocalSpeechClient


def test_offers_the_platforms_default_voice(store, model):
    voices = LocalSpeechClient(model).voices()

    assert store.load_catalog().platform("local").default_voice in {voice.id for voice in voices}


def test_offers_kokoros_english_voices(model):
    voices = LocalSpeechClient(model).voices()

    assert len(voices) == 28
    assert all(voice.id[0] in "ab" and voice.id[1] in "fm" for voice in voices)
    assert Voice("bm_george", "George", "British English, male; quality C") in voices


def test_speaks_the_line_in_the_voice(model, runs):
    output = LocalSpeechClient(model).generate(SpeechInput("Nobody has answered in forty years.", "bm_george"))

    assert output == AudioOutput(MP3, 2.5)
    assert runs == [("Nobody has answered in forty years.", "bm_george")]


def test_refuses_a_voice_kokoro_doesnt_have(model, runs):
    with pytest.raises(ValueError, match="default isn't one of Kokoro's English voices"):
        LocalSpeechClient(model).generate(SpeechInput("Hello", "default"))

    assert runs == []
